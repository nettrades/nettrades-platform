"""#180: data-centre inference providers registered on the Coordinator.

An organisation registers NVIDIA Dynamo, vLLM or SGLang running in its own
data centre, behind a gateway that requires an API key. The Coordinator
keeps the key in OpenBao (secret/nettrades-providers/<name>), never in the
database or the logs, and uses a provider only for its own models, up to
its data-class ceiling (ADR-037's classes). Registered engines are the
organisation's own computing (ADR-045 decision 8), so they serve in every
mode, including 100% Sovereign AI.

Covered here:
  - migration 0006: the provider and change tables and their checks;
  - inference_providers.py: validation, the endpoint checks at
    registration (an endpoint that answers without a key, or with a wrong
    key, is refused), test, disable/enable, remove, and the routing choice;
  - OpenBaoCredentialStore against a fake KV v2 API;
  - app.py routes under /inference-providers.

The fake servers run through httpx.MockTransport. Database tests use the
pg_database fixture (conftest.py).
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

import egress
import inference_providers as ip
import schema_migrate as sm

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)

KEY = "nt-provider-test-key-7f3a9c"  # the provider's API key in these tests
ENDPOINT = "https://gateway.dc1.example"

SPEC = {
    "name": "dc1",
    "kind": "dynamo",
    "endpoint": ENDPOINT,
    "models": [
        {"name": "llama-3.1-70b", "identity": "meta-llama/Llama-3.1-70B@abc123"}
    ],
    "data_class_ceiling": "network",
    "jurisdiction": "GB",
}


# -----------------------------------------------------------------------------
# Fakes
# -----------------------------------------------------------------------------
class FakeProvider:
    """An OpenAI-compatible server. With require_key it answers only the
    right Bearer key; without, it answers everyone (an open endpoint)."""

    def __init__(
        self,
        *,
        require_key=True,
        models=("llama-3.1-70b",),
        accept_any_key=False,
        completion_status=200,
    ):
        self.require_key = require_key
        self.accept_any_key = accept_any_key
        self.models = list(models)
        self.completion_status = completion_status
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(
            (request.method, request.url.path, request.headers.get("authorization"))
        )
        auth = request.headers.get("authorization", "")
        if self.require_key:
            if not auth.startswith("Bearer "):
                return httpx.Response(401, json={"error": "missing key"})
            if not self.accept_any_key and auth != f"Bearer {KEY}":
                return httpx.Response(403, json={"error": "bad key"})
        if request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": m, "object": "model"} for m in self.models],
                },
            )
        if request.url.path == "/v1/chat/completions":
            if self.completion_status != 200:
                return httpx.Response(self.completion_status, json={"error": "down"})
            body = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "id": "c1",
                    "object": "chat.completion",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "OK"},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )
        return httpx.Response(404)


class FakeKV:
    """OpenBao KV v2 at secret/, for one token, with check-and-set."""

    TOKEN = "bao-provider-token"

    def __init__(self):
        self.data = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-vault-token") != self.TOKEN:
            return httpx.Response(403, json={"errors": ["permission denied"]})
        path = request.url.path
        if path.startswith("/v1/secret/data/nettrades-providers/"):
            name = path.rsplit("/", 1)[1]
            if request.method in ("POST", "PUT"):
                body = json.loads(request.content)
                if body.get("options", {}).get("cas") == 0 and name in self.data:
                    return httpx.Response(
                        400,
                        json={
                            "errors": [
                                "check-and-set parameter did not match the current version"
                            ]
                        },
                    )
                self.data[name] = body["data"]
                return httpx.Response(200, json={"data": {"version": 1}})
            if request.method == "GET":
                if name not in self.data:
                    return httpx.Response(404, json={"errors": []})
                return httpx.Response(200, json={"data": {"data": self.data[name]}})
        if (
            path.startswith("/v1/secret/metadata/nettrades-providers/")
            and request.method == "DELETE"
        ):
            self.data.pop(path.rsplit("/", 1)[1], None)
            return httpx.Response(204)
        return httpx.Response(403, json={"errors": ["permission denied"]})


def make_store(tmp_path, kv):
    token = tmp_path / "openbao_provider_token"
    token.write_text(FakeKV.TOKEN + "\n")
    return ip.OpenBaoCredentialStore(
        "http://openbao:8200", token, transport=httpx.MockTransport(kv)
    )


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def run(dsn, coro_fn):
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=2, open=False)
        await pool.open()
        egress.configure(pool)  # as when the service starts
        try:
            return await coro_fn(pool)
        finally:
            egress.configure(None)
            await pool.close()

    return asyncio.run(main())


def rows(dsn, sql):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql).fetchall()


def everything_in_the_database(dsn):
    """Every provider and change row, as text, to look for the key in."""
    return json.dumps(
        rows(dsn, "SELECT to_jsonb(p) FROM nettrades_inference_provider p")
        + rows(dsn, "SELECT to_jsonb(c) FROM nettrades_inference_provider_change c"),
        default=str,
    )


# -----------------------------------------------------------------------------
# Migration 0006
# -----------------------------------------------------------------------------
def test_0006_creates_the_tables_with_their_checks(infra):
    bad_rows = [
        "('Bad Name', 'dynamo', 'https://x', '[{}]', 'public', 'GB', 'r', 's', 's')",
        "('ok', 'other', 'https://x', '[{}]', 'public', 'GB', 'r', 's', 's')",
        "('ok', 'dynamo', 'http://x', '[{}]', 'public', 'GB', 'r', 's', 's')",
        "('ok', 'dynamo', 'https://x', '[]', 'public', 'GB', 'r', 's', 's')",
        "('ok', 'dynamo', 'https://x', '[{}]', 'restricted', 'GB', 'r', 's', 's')",
        "('ok', 'dynamo', 'https://x', '[{}]', 'public', 'gb', 'r', 's', 's')",
    ]
    for values in bad_rows:
        with pytest.raises(psycopg.errors.CheckViolation):
            with psycopg.connect(infra) as conn:
                conn.execute(
                    "INSERT INTO nettrades_inference_provider (name, kind, endpoint, models,"
                    " data_class_ceiling, jurisdiction, credential_ref,"
                    f" created_by, changed_by) VALUES {values}"
                )
    assert rows(infra, "SELECT count(*) FROM nettrades_inference_provider_change") == [
        (0,)
    ]


# -----------------------------------------------------------------------------
# Validation and routing (no database)
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "change",
    [
        {"name": "Has Spaces"},
        {"kind": "something-else"},
        {"endpoint": "http://gateway.dc1.example"},
        {"endpoint": "https://user:pw@gateway.dc1.example"},
        {"endpoint": "https://gateway.dc1.example/?a=1"},
        {"models": []},
        {"models": [{"name": "m"}]},
        {"models": [{"name": "m", "identity": "a"}, {"name": "m", "identity": "b"}]},
        {"data_class_ceiling": "confidential"},
        {"jurisdiction": "Britain"},
        {"extra": "field"},
    ],
)
def test_bad_specs_are_refused(change):
    with pytest.raises(ip.Invalid):
        ip.validate({**SPEC, **change})


def test_endpoint_is_normalised():
    assert ip.validate({**SPEC, "endpoint": ENDPOINT + "/v1/"})["endpoint"] == ENDPOINT


def provider(
    name,
    *,
    ceiling="network",
    jurisdiction="GB",
    models=("llama-3.1-70b",),
    enabled=True,
    status="ok",
):
    return {
        "name": name,
        "endpoint": f"https://{name}.example",
        "kind": "vllm",
        "models": [{"name": m, "identity": m} for m in models],
        "data_class_ceiling": ceiling,
        "jurisdiction": jurisdiction,
        "enabled": enabled,
        "status": status,
    }


def usable(providers, **request):
    """The names of the providers that may serve a request."""
    request = {
        "model": "llama-3.1-70b",
        "data_class": "network",
        "mode": "sovereign",
    } | request
    may, _excluded = ip.usable(ip.Registry.of(providers), **request)
    return [p["name"] for p in may]


def test_only_a_models_own_providers_are_used():
    ps = [provider("a", models=("other",)), provider("b")]
    assert usable(ps) == ["b"]
    with pytest.raises(ip.NoProvider):
        usable(ps, model="not-registered", data_class="shareable", mode="cloud")


def test_a_request_above_the_ceiling_is_not_routed_there():
    # A provider at another site of the organisation may take `organisation`
    # work and anything less restricted, but never `network` work, in any mode.
    ps = [provider("other-site", ceiling="organisation")]
    for mode in ("sovereign", "hybrid", "cloud"):
        with pytest.raises(ip.NoProvider) as e:
            usable(ps, mode=mode)
        assert "data class" in str(e.value)
        assert list(e.value.excluded) == ["other-site"]
    for data_class in ("organisation", "trusted-provider", "shareable"):
        assert usable(ps, data_class=data_class, mode="cloud") == ["other-site"]


def test_registered_engines_serve_in_100_percent_sovereign_ai():
    # ADR-045 decision 8: the organisation's own data centre is local computing.
    ps = [provider("dc1")]
    for mode in ("sovereign", "hybrid", "cloud"):
        assert usable(ps, mode=mode) == ["dc1"]


def test_registered_hosts_count_as_the_organisations_own(monkeypatch):
    import operational_mode as om

    try:
        assert om.destination_of_url("https://gateway.dc1.example/v1") == om.EXTERNAL
        ip._publish_hosts(
            [provider("dc1") | {"endpoint": "https://Gateway.DC1.example"}]
        )
        assert om.destination_of_url("https://gateway.dc1.example/v1") == om.LOCAL
        assert om.destination_of_url("https://api.other.example/v1") == om.EXTERNAL
    finally:
        om.set_registered_hosts(set())


def test_disabled_failed_and_foreign_providers_are_not_chosen():
    ps = [
        provider("off", enabled=False),
        provider("bad", status="failed"),
        provider("abroad", jurisdiction="US"),
    ]
    request = {
        "data_class": "shareable",
        "mode": "cloud",
        "jurisdictions": {"GB", "DE"},
    }
    with pytest.raises(ip.NoProvider) as e:
        usable(ps, **request)
    # Each one has its own reason; so does each next to a provider that may.
    reasons = {
        "off": "it is disabled",
        "bad": "it failed its last test",
        "abroad": "it is not in an allowed jurisdiction",
    }
    assert e.value.excluded == reasons
    may, excluded = ip.usable(
        ip.Registry.of([*ps, provider("dc1")]), model="llama-3.1-70b", **request
    )
    assert [p["name"] for p in may] == ["dc1"] and excluded == reasons


def test_the_order_is_fixed_and_unknown_inputs_are_refused():
    ps = [provider("zeta"), provider("alpha")]
    request = {"data_class": "shareable", "mode": "cloud"}
    assert usable(ps, **request) == ["alpha", "zeta"]
    assert usable(reversed(ps), **request) == ["alpha", "zeta"]
    with pytest.raises(ip.NoProvider):
        usable(ps, data_class="public", mode="cloud")
    with pytest.raises(ip.NoProvider):
        usable(ps, data_class="shareable", mode="unknown")


def test_a_registry_that_is_unknown_or_old_serves_nothing(monkeypatch):
    request = {
        "model": "llama-3.1-70b",
        "data_class": "network",
        "mode": "sovereign",
    }
    with pytest.raises(ip.NoProvider, match="registry is not available"):
        ip.usable(ip.Registry(), **request)
    registry = ip.Registry.of([provider("dc1")])
    assert ip.usable(registry, **request)
    monkeypatch.setattr(ip, "REGISTRY_SECONDS", -1.0)
    with pytest.raises(ip.NoProvider, match="registry is not available"):
        ip.usable(registry, **request)


def test_the_name_that_asks_for_a_choice_can_not_be_registered():
    spec = {**SPEC, "models": [{"name": "auto", "identity": "x"}]}
    with pytest.raises(ip.Invalid, match="reserved"):
        ip.validate(spec)


# -----------------------------------------------------------------------------
# Registration, test, disable, remove
# -----------------------------------------------------------------------------
def test_an_endpoint_that_answers_without_a_key_is_refused(infra, tmp_path):
    kv = FakeKV()
    store = make_store(tmp_path, kv)
    open_server = httpx.MockTransport(FakeProvider(require_key=False))

    async def go(pool):
        with pytest.raises(ip.Refused) as e:
            await ip.register(
                pool, store, SPEC, KEY, changed_by="t", transport=open_server
            )
        assert "without" in str(e.value)

    run(infra, go)
    assert kv.data == {}
    assert rows(infra, "SELECT count(*) FROM nettrades_inference_provider") == [(0,)]


def test_an_endpoint_that_accepts_any_key_is_refused(infra, tmp_path):
    kv = FakeKV()
    store = make_store(tmp_path, kv)
    lax = httpx.MockTransport(FakeProvider(accept_any_key=True))

    async def go(pool):
        with pytest.raises(ip.Refused):
            await ip.register(pool, store, SPEC, KEY, changed_by="t", transport=lax)

    run(infra, go)
    assert kv.data == {}


def test_an_authenticated_endpoint_is_registered_with_the_key_only_in_openbao(
    infra, tmp_path, caplog
):
    caplog.set_level(logging.DEBUG)
    kv = FakeKV()
    store = make_store(tmp_path, kv)
    server = FakeProvider()

    async def go(pool):
        row = await ip.register(
            pool,
            store,
            SPEC,
            KEY,
            changed_by="admin",
            transport=httpx.MockTransport(server),
        )
        assert row["name"] == "dc1" and row["status"] == "ok" and row["enabled"] is True
        assert row["credential_ref"] == "nettrades-providers/dc1"
        assert "api_key" not in row
        listed = await ip.list_providers(pool)
        assert [p["name"] for p in listed] == ["dc1"]

    run(infra, go)
    assert kv.data == {"dc1": {"api_key": KEY, "endpoint": SPEC["endpoint"]}}
    assert KEY not in everything_in_the_database(infra)
    assert KEY not in caplog.text
    # The checks ran: no key, a wrong key, the right key for the list and one completion.
    paths = [(m, p) for m, p, _ in server.calls]
    assert ("POST", "/v1/chat/completions") in paths
    assert rows(
        infra, "SELECT action, changed_by FROM nettrades_inference_provider_change"
    ) == [("register", "admin")]


def test_a_missing_model_is_refused(infra, tmp_path):
    kv = FakeKV()
    store = make_store(tmp_path, kv)
    server = httpx.MockTransport(FakeProvider(models=("something-else",)))

    async def go(pool):
        with pytest.raises(ip.Refused) as e:
            await ip.register(pool, store, SPEC, KEY, changed_by="t", transport=server)
        assert "llama-3.1-70b" in str(e.value)

    run(infra, go)
    assert kv.data == {}


def test_a_second_provider_with_the_same_name_does_not_touch_the_first(infra, tmp_path):
    kv = FakeKV()
    store = make_store(tmp_path, kv)
    server = httpx.MockTransport(FakeProvider())

    async def go(pool):
        await ip.register(pool, store, SPEC, KEY, changed_by="t", transport=server)
        with pytest.raises(ip.Exists):
            await ip.register(
                pool, store, SPEC, "another-key", changed_by="t", transport=server
            )

    run(infra, go)
    assert kv.data == {"dc1": {"api_key": KEY, "endpoint": SPEC["endpoint"]}}


def test_a_database_failure_removes_the_credential_it_stored(infra, tmp_path):
    kv = FakeKV()
    store = make_store(tmp_path, kv)
    server = httpx.MockTransport(FakeProvider())
    with psycopg.connect(infra) as conn:
        conn.execute("ALTER TABLE nettrades_inference_provider_change RENAME TO broken")

    async def go(pool):
        with pytest.raises(psycopg.Error):
            await ip.register(pool, store, SPEC, KEY, changed_by="t", transport=server)

    run(infra, go)
    assert kv.data == {}
    assert rows(infra, "SELECT count(*) FROM nettrades_inference_provider") == [(0,)]


def test_test_disable_enable_and_remove(infra, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    kv = FakeKV()
    store = make_store(tmp_path, kv)
    server = FakeProvider()
    t = httpx.MockTransport(server)

    ip.configure(store)
    request = {
        "model": "llama-3.1-70b",
        "data_class": "shareable",
        "mode": "sovereign",
    }

    async def go(pool):
        await ip.register(pool, store, SPEC, KEY, changed_by="t", transport=t)

        server.completion_status = 500
        result = await ip.test(pool, store, "dc1", changed_by="t", transport=t)
        assert result["ok"] is False and result["checks"]["completion"] is False
        assert (await ip.get(pool, "dc1"))["status"] == "failed"
        with pytest.raises(ip.NoProvider):
            ip.usable(ip.registry(), **request)

        server.completion_status = 200
        result = await ip.test(pool, store, "dc1", changed_by="t", transport=t)
        assert result == {
            "ok": True,
            "checks": {"auth": True, "models": True, "completion": True},
            "error": "",
        }
        (chosen,), _ = ip.usable(ip.registry(), **request)
        assert chosen["endpoint"] == ENDPOINT
        assert await ip.api_key("dc1", ENDPOINT) == KEY

        await ip.set_enabled(pool, "dc1", False, changed_by="t")
        with pytest.raises(ip.NoProvider):
            ip.usable(ip.registry(), **request)
        await ip.set_enabled(pool, "dc1", True, changed_by="t")

        out = await ip.remove(pool, store, "dc1", changed_by="t")
        assert out == {"removed": True, "credential_removed": True}
        with pytest.raises(ip.NotFound):
            await ip.get(pool, "dc1")
        with pytest.raises(ip.NotFound):
            await ip.remove(pool, store, "dc1", changed_by="t")

    run(infra, go)
    ip.configure(None)
    assert kv.data == {}
    assert KEY not in caplog.text
    assert [
        a
        for (a,) in rows(
            infra, "SELECT action FROM nettrades_inference_provider_change ORDER BY id"
        )
    ] == ["register", "test", "test", "disable", "enable", "remove"]


def test_the_store_refuses_without_its_token(tmp_path):
    kv = FakeKV()
    token = tmp_path / "t"
    token.write_text("wrong-token")
    store = ip.OpenBaoCredentialStore(
        "http://openbao:8200", token, transport=httpx.MockTransport(kv)
    )
    with pytest.raises(ip.CredentialStoreError):
        asyncio.run(store.put_new("dc1", KEY, SPEC["endpoint"]))
    assert kv.data == {}


def test_a_key_is_given_out_only_for_its_own_endpoint(tmp_path):
    """A provider can be removed and registered again elsewhere, under the
    same name, while a request or another replica still has the old address."""
    kv = FakeKV()
    store = make_store(tmp_path, kv)

    async def go():
        await store.put_new("dc1", KEY, SPEC["endpoint"])
        assert await store.get("dc1", SPEC["endpoint"]) == KEY
        with pytest.raises(ip.CredentialStoreError, match="another endpoint"):
            await store.get("dc1", "https://elsewhere.example")
        del kv.data["dc1"]["endpoint"]
        with pytest.raises(ip.CredentialStoreError, match="malformed"):
            await store.get("dc1", SPEC["endpoint"])

    asyncio.run(go())


# -----------------------------------------------------------------------------
# Routes (app.py)
# -----------------------------------------------------------------------------
SERVICE_KEY = "svc-" + "k" * 40
AUTH = {"Authorization": f"Bearer {SERVICE_KEY}"}


def _client(monkeypatch, infra, pg_database):
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", pg_database())
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    import app as app_module

    return TestClient(app_module.app, raise_server_exceptions=False)


def test_routes_need_the_service_key(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        assert c.get("/inference-providers").status_code == 401
        assert c.post("/inference-providers", json={}).status_code == 401
        assert c.delete("/inference-providers/dc1").status_code == 401


def test_routes_without_openbao_are_unavailable(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        ip.configure(None)
        r = c.post("/inference-providers", headers=AUTH, json={**SPEC, "api_key": KEY})
        assert r.status_code == 503


def test_register_list_test_disable_and_remove_over_http(
    monkeypatch, infra, pg_database, tmp_path, caplog
):
    caplog.set_level(logging.DEBUG)
    kv = FakeKV()
    with _client(monkeypatch, infra, pg_database) as c:
        ip.configure(
            make_store(tmp_path, kv),
            transport=httpx.MockTransport(FakeProvider(require_key=False)),
        )
        r = c.post("/inference-providers", headers=AUTH, json={**SPEC, "api_key": KEY})
        assert r.status_code == 422 and "without" in r.json()["detail"]["error"]

        ip.configure(
            make_store(tmp_path, kv), transport=httpx.MockTransport(FakeProvider())
        )
        bad = {**SPEC, "api_key": KEY, "extra": 1}
        assert c.post("/inference-providers", headers=AUTH, json=bad).status_code == 422
        # A body with a field missing is refused without echoing the key back.
        missing = {k: v for k, v in SPEC.items() if k != "jurisdiction"} | {
            "api_key": KEY
        }
        r = c.post("/inference-providers", headers=AUTH, json=missing)
        assert r.status_code == 422 and KEY not in r.text
        r = c.post("/inference-providers", headers=AUTH, json={**SPEC, "api_key": KEY})
        assert r.status_code == 201, r.text
        assert KEY not in r.text
        assert (
            c.post(
                "/inference-providers", headers=AUTH, json={**SPEC, "api_key": KEY}
            ).status_code
            == 409
        )

        listed = c.get("/inference-providers", headers=AUTH).json()
        assert [p["name"] for p in listed["providers"]] == ["dc1"]
        assert KEY not in json.dumps(listed)

        r = c.post("/inference-providers/dc1/test", headers=AUTH)
        assert r.status_code == 200 and r.json()["ok"] is True
        assert (
            c.post("/inference-providers/dc1/disable", headers=AUTH).json()["enabled"]
            is False
        )
        assert (
            c.post("/inference-providers/dc1/enable", headers=AUTH).json()["enabled"]
            is True
        )
        assert c.post("/inference-providers/nope/test", headers=AUTH).status_code == 404

        r = c.delete("/inference-providers/dc1", headers=AUTH)
        assert r.status_code == 200 and r.json() == {
            "removed": True,
            "credential_removed": True,
        }
        assert c.delete("/inference-providers/dc1", headers=AUTH).status_code == 404
        ip.configure(None)
    assert kv.data == {}
    assert KEY not in caplog.text
    assert KEY not in everything_in_the_database(infra)
