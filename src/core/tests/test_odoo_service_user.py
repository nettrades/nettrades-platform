"""The Coordinator's own calls to Odoo use the scoped service user (#3).

`scripts/configure-odoo-admin.sh` creates `nettrades-service`, a user with
only the rights the control plane needs, and the installer writes its id
and password to `.env` as NETTRADES_SERVICE_UID / NETTRADES_SERVICE_PASSWORD.
The services' own Odoo calls (the node inventory, cluster state, WireGuard
peers, the odoo-proxy's model fields) must use that user
and nothing else:

- no code falls back to Odoo user 1 (the superuser, which skips record
  rules) or 2 (the administrator) with the password "admin" when the
  service user is not set;
- with no service user, those calls fail with a clear message and Odoo is
  not called;
- the compose file gives langgraph-server and odoo-proxy the service user
  only, and the installer recreates both once it has written it.
"""

import importlib.util
import re
import sys

import httpx
import pytest
import yaml

from conftest import REPO

CORE = REPO / "src" / "core"


@pytest.fixture()
def svc(monkeypatch):
    monkeypatch.delenv("ODOO_USER", raising=False)
    monkeypatch.delenv("ODOO_PASSWORD", raising=False)
    import odoo_service_user

    return odoo_service_user


@pytest.mark.parametrize(
    "uid, pw",
    [
        (None, None),
        ("", "secret"),
        ("7", ""),
        ("x", "secret"),
        ("-3", "secret"),
        ("1", "secret"),  # the superuser: bypasses record rules
        ("2", "secret"),  # the administrator made at install
    ],
)
def test_no_service_user_without_a_scoped_id_and_password(svc, monkeypatch, uid, pw):
    if uid is not None:
        monkeypatch.setenv("ODOO_USER", uid)
    if pw is not None:
        monkeypatch.setenv("ODOO_PASSWORD", pw)
    assert svc.service_credentials() is None
    with pytest.raises(svc.ServiceUserNotConfigured, match="nettrades-service"):
        svc.require_service_credentials()


def test_the_service_user_is_used_when_set(svc, monkeypatch):
    monkeypatch.setenv("ODOO_USER", " 7 ")
    monkeypatch.setenv("ODOO_PASSWORD", "s3cret")
    assert svc.service_credentials() == (7, "s3cret")
    assert svc.require_service_credentials() == (7, "s3cret")


# Any getenv of the Odoo user or password whose default names an account
# or a password. An empty-string default is "not set" and is allowed.
_DEFAULTED = re.compile(
    r"getenv\(\s*[\"']ODOO_(USER|PASSWORD)[\"']\s*,(?!\s*[\"'][\"']\s*\))"
)


def test_no_code_falls_back_to_an_odoo_account():
    users = []
    files = [*CORE.rglob("*.py"), *(REPO / "odoo-modules").rglob("*.py")]
    for p in sorted(files):
        if "tests" in p.parts:
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if _DEFAULTED.search(line):
                users.append(f"{p.relative_to(REPO)}:{n}")
    assert not users, users


def test_wireguard_route_refuses_without_the_service_user(monkeypatch):
    monkeypatch.delenv("ODOO_USER", raising=False)
    monkeypatch.delenv("ODOO_PASSWORD", raising=False)
    from fastapi import HTTPException

    from routes import wireguard

    called = []

    class _NoOdoo:
        def __init__(self, *a, **k):
            called.append(1)

    monkeypatch.setattr(wireguard.httpx, "AsyncClient", _NoOdoo)
    import asyncio

    with pytest.raises(HTTPException) as e:
        asyncio.run(wireguard._odoo_proxy("nettrades.wireguard", "search_read", [[]]))
    assert e.value.status_code == 503
    assert "nettrades-service" in e.value.detail
    assert called == []


def test_rpc_scheduler_makes_no_odoo_call_at_all(monkeypatch):
    """Since #24 the scheduler reads its cluster from nettrades_infra
    (cluster_store): it holds no Odoo account, no Odoo client and no
    proxy address, so there is no Odoo call to make with any user."""
    monkeypatch.delenv("ODOO_USER", raising=False)
    monkeypatch.delenv("ODOO_PASSWORD", raising=False)
    import rpc_scheduler

    for name in ("ODOO_UID", "ODOO_PASSWORD", "PROXY_URL", "PROXY_API_KEY", "ODOO_DB"):
        assert not hasattr(rpc_scheduler, name), name
    for name in ("_odoo_rpc", "_odoo_rpc_sync_search", "_service_user"):
        assert not hasattr(rpc_scheduler.RPCScheduler, name), name
    assert "odoo_service_user" not in (CORE / "rpc_scheduler.py").read_text()


def _load_proxy(monkeypatch, **env):
    for k in ("ODOO_USER", "ODOO_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PROXY_API_KEY", "k" * 32)
    monkeypatch.syspath_prepend(str(CORE / "odoo_proxy"))
    spec = importlib.util.spec_from_file_location(
        "proxy_main_under_test", CORE / "odoo_proxy" / "main.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["proxy_main_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_proxy_has_no_admin_default(monkeypatch):
    proxy = _load_proxy(monkeypatch)
    assert proxy.SERVICE_CREDENTIALS is None


def test_the_proxy_refuses_model_fields_without_the_service_user(monkeypatch):
    proxy = _load_proxy(monkeypatch)
    sent = []

    async def _post(*a, **k):
        sent.append(a)
        raise AssertionError("Odoo was called")

    from fastapi.testclient import TestClient

    with TestClient(proxy.app) as client:
        client.app.state.client.post = _post
        r = client.get("/models/res.partner/fields", headers={"X-API-Key": "k" * 32})
    assert r.status_code == 503, r.text
    assert "nettrades-service" in r.json()["detail"]
    assert sent == []


def test_the_proxy_uses_the_service_user(monkeypatch):
    proxy = _load_proxy(monkeypatch, ODOO_USER="7", ODOO_PASSWORD="s3cret")
    assert proxy.SERVICE_CREDENTIALS == (7, "s3cret")
    for uid in ("1", "2"):
        assert (
            _load_proxy(
                monkeypatch, ODOO_USER=uid, ODOO_PASSWORD="x"
            ).SERVICE_CREDENTIALS
            is None
        )


def _compose_env(service):
    doc = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())
    env = doc["services"][service]["environment"]
    return dict(e.split("=", 1) for e in env if "=" in e)


@pytest.mark.parametrize("service", ["langgraph-server", "odoo-proxy"])
def test_compose_gives_only_the_service_user(service):
    env = _compose_env(service)
    assert env["ODOO_USER"] == "${NETTRADES_SERVICE_UID:-}"
    assert env["ODOO_PASSWORD"] == "${NETTRADES_SERVICE_PASSWORD:-}"


def test_the_installer_recreates_both_services_with_the_service_user():
    text = (REPO / "scripts/phase-deploy.sh").read_text()
    assert re.search(r"up -d --force-recreate langgraph-server odoo-proxy", text)


def test_the_installer_never_copies_the_admin_account_into_odoo_user():
    # ODOO_USER / ODOO_PASSWORD in .env are read by nothing now; the
    # installer blanks them and never writes the admin uid or password there.
    text = (REPO / "scripts/phase-deploy.sh").read_text()
    assert not re.search(
        r'safe_sed_replace "\$ENV_FILE" "ODOO_USER" "\$ADMIN_UID"', text
    )
    assert not re.search(r'safe_sed_replace "\$ENV_FILE" "ODOO_USER" "2"', text)
    assert not re.search(r'"ODOO_PASSWORD" "\$ODOO_ADMIN_PASSWORD"', text)
    assert not re.search(r"export ODOO_(USER|PASSWORD)=", text)
    assert 'safe_sed_replace "$ENV_FILE" "ODOO_PASSWORD" ""' in text


@pytest.mark.parametrize(
    "path", ["deploy/docker/.env.example", "deploy/kubernetes/.env.example"]
)
def test_the_example_env_files_name_no_admin_account(path):
    text = (REPO / path).read_text()
    assert not re.search(r"^ODOO_USER=1\s*$", text, re.M)
    assert not re.search(r"^ODOO_PASSWORD=admin\s*$", text, re.M)
