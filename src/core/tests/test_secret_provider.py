"""SecretProvider behaviour verified against the real hvac client (HTTP mocked)."""
import json
import sys
import types

import pytest

hvac = pytest.importorskip("hvac")
requests_mock = pytest.importorskip("requests_mock")

import secret_provider as sp  # noqa: E402

ADDR = "http://bao:8200"


@pytest.fixture()
def bao():
    with requests_mock.Mocker() as m:
        yield m, sp.OpenBaoSecretProvider(addr=ADDR, token="t")


def _paths(m):
    return [(r.method, r.url.replace(ADDR, "")) for r in m.request_history]


def test_reads_the_documented_path_not_a_doubled_one(bao):
    m, p = bao
    m.get(requests_mock.ANY, json={"data": {"data": {"db_pw": "s3cret"}}})
    assert p.get("db_pw", "acme") == "s3cret"
    assert _paths(m) == [("GET", "/v1/secret/data/nettrades/acme")]


def test_set_merges_and_does_not_wipe_other_secrets(bao):
    """The original create_or_update_secret() replaced the whole document, so
    saving one secret deleted all the others for that tenant."""
    m, p = bao
    m.get(requests_mock.ANY, json={"data": {"data": {"a": "1", "b": "2"},
                                            "metadata": {"version": 4}}})
    m.post(requests_mock.ANY, json={"data": {"version": 5}})
    p.set("c", "3", "acme")
    write = [r for r in m.request_history if r.method == "POST"][0]
    assert write.url.endswith("/v1/secret/data/nettrades/acme")
    body = write.json()
    assert body["data"] == {"a": "1", "b": "2", "c": "3"}   # others preserved
    assert body["options"] == {"cas": 4}                     # concurrent-write safe


def test_first_write_creates_the_document(bao):
    m, p = bao
    m.get(requests_mock.ANY, status_code=404, json={"errors": []})
    m.post(requests_mock.ANY, json={"data": {"version": 1}})
    p.set("k", "v", "newtenant")
    write = [r for r in m.request_history if r.method == "POST"][0]
    assert write.url.endswith("/v1/secret/data/nettrades/newtenant")
    assert write.json()["data"] == {"k": "v"}


def test_missing_secret_is_keyerror(bao):
    m, p = bao
    m.get(requests_mock.ANY, status_code=404, json={"errors": []})
    with pytest.raises(KeyError):
        p.get("nope", "acme")
    m.get(requests_mock.ANY, json={"data": {"data": {"other": "1"}}})
    with pytest.raises(KeyError):
        p.get("nope", "acme")


@pytest.mark.parametrize("tenant", ["../global", "a/b", "A", "", "x" * 64, "a..b", "a b", "a\nb"])
def test_bad_tenant_ids_rejected_before_any_request(bao, tenant):
    m, p = bao
    if tenant == "":
        return  # empty -> 'global' (valid by design)
    with pytest.raises(ValueError):
        p.get("k", tenant)
    with pytest.raises(ValueError):
        p.set("k", "v", tenant)
    assert m.request_history == []


@pytest.mark.parametrize("name", ["a b", "../x", "1abc", "", "x" * 200, "k;rm"])
def test_bad_secret_names_rejected(bao, name):
    m, p = bao
    with pytest.raises(ValueError):
        p.set(name, "v")
    assert m.request_history == []


def test_custom_mount_point(monkeypatch):
    monkeypatch.setenv("OPENBAO_KV_MOUNT", "kv")
    with requests_mock.Mocker() as m:
        m.get(requests_mock.ANY, json={"data": {"data": {"a": "b"}}})
        sp.OpenBaoSecretProvider(addr=ADDR, token="t").get("a")
        assert m.request_history[0].url.endswith("/v1/kv/data/nettrades/global")


# ---- keychain tier (fake keyring module) -----------------------------------
def test_keychain_provider_roundtrip_and_validation(monkeypatch):
    store = {}
    fake = types.SimpleNamespace(
        get_password=lambda svc, k: store.get((svc, k)),
        set_password=lambda svc, k, v: store.__setitem__((svc, k), v))
    monkeypatch.setitem(sys.modules, "keyring", fake)
    p = sp.KeychainSecretProvider("nt")
    p.set("api_key", "v1", "acme")
    assert p.get("api_key", "acme") == "v1"
    assert ("nt", "acme:api_key") in store
    with pytest.raises(KeyError):
        p.get("missing")
    with pytest.raises(ValueError):
        p.set("api_key", "v", "../evil")


# ---- token file support (OPENBAO_TOKEN_FILE) and rotation -------------------
def test_token_is_read_from_the_mounted_file(tmp_path, monkeypatch):
    f = tmp_path / "openbao_token"
    f.write_text("tok-from-file\n")
    monkeypatch.setenv("OPENBAO_TOKEN_FILE", str(f))
    monkeypatch.delenv("OPENBAO_TOKEN", raising=False)
    with requests_mock.Mocker() as m:
        m.get(requests_mock.ANY, json={"data": {"data": {"a": "b"}}})
        sp.OpenBaoSecretProvider(addr=ADDR).get("a")
        assert m.request_history[0].headers["X-Vault-Token"] == "tok-from-file"


def test_rotated_token_file_is_picked_up_without_restart(tmp_path, monkeypatch):
    f = tmp_path / "openbao_token"
    f.write_text("old-token")
    monkeypatch.setenv("OPENBAO_TOKEN_FILE", str(f))
    monkeypatch.delenv("OPENBAO_TOKEN", raising=False)
    with requests_mock.Mocker() as m:
        def respond(request, context):
            if request.headers["X-Vault-Token"] == "new-token":
                return {"data": {"data": {"a": "secret"}}}
            context.status_code = 403
            return {"errors": ["permission denied"]}
        m.get(requests_mock.ANY, json=respond)
        p = sp.OpenBaoSecretProvider(addr=ADDR)
        f.write_text("new-token\n")              # operator rotates the mounted token
        assert p.get("a") == "secret"
        assert [r.headers["X-Vault-Token"] for r in m.request_history] == ["old-token", "new-token"]


def test_forbidden_with_unchanged_token_is_not_retried_forever(tmp_path, monkeypatch):
    f = tmp_path / "t"
    f.write_text("same")
    monkeypatch.setenv("OPENBAO_TOKEN_FILE", str(f))
    with requests_mock.Mocker() as m:
        m.get(requests_mock.ANY, status_code=403, json={"errors": ["denied"]})
        with pytest.raises(hvac.exceptions.Forbidden):
            sp.OpenBaoSecretProvider(addr=ADDR).get("a")
        assert len(m.request_history) == 1


def test_explicit_token_wins_and_is_never_reloaded(tmp_path, monkeypatch):
    f = tmp_path / "t"
    f.write_text("file-token")
    monkeypatch.setenv("OPENBAO_TOKEN_FILE", str(f))
    with requests_mock.Mocker() as m:
        m.get(requests_mock.ANY, status_code=403, json={"errors": ["denied"]})
        with pytest.raises(hvac.exceptions.Forbidden):
            sp.OpenBaoSecretProvider(addr=ADDR, token="explicit").get("a")
        assert len(m.request_history) == 1
