"""The Coordinator has no Odoo account (#268), and odoo-proxy only the scoped
service user (#3).

`scripts/configure-odoo-admin.sh` creates `nettrades-service`, a user with
only the rights the control plane needs, and the installer writes its id
and password to `.env` as NETTRADES_SERVICE_UID / NETTRADES_SERVICE_PASSWORD.
Only odoo-proxy uses that user:

- the Coordinator (langgraph-server) gets no Odoo address, account or key,
  and no module of it reads one;
- no code falls back to Odoo user 1 (the superuser, which skips record
  rules) or 2 (the administrator) with the password "admin" when the
  service user is not set;
- with no service user, the proxy's calls fail with a clear message and Odoo
  is not called.
"""

import importlib.util
import re
import sys

import httpx
import pytest
import yaml

from conftest import REPO

CORE = REPO / "src" / "core"


def test_no_module_of_the_coordinator_reads_an_odoo_setting():
    """odoo_proxy and self_improving_service.py run in containers of their own,
    which leave with Odoo (#269)."""
    apart = {"tests", "odoo_proxy", "self_improving_service.py"}
    readers = [
        str(p.relative_to(CORE))
        for p in sorted(CORE.rglob("*.py"))
        if not apart & set(p.relative_to(CORE).parts)
        and re.search(r"[\"'](ODOO_|USE_ODOO|PROXY_API_KEY)", p.read_text("utf-8"))
    ]
    assert readers == []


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


def test_wireguard_routes_make_no_odoo_call_at_all(monkeypatch):
    """Since #265 the WireGuard peers are in nettrades_infra
    (wireguard_peers): the routes hold no Odoo account, no Odoo client and
    no proxy address, so there is no Odoo call to make with any user."""
    monkeypatch.delenv("ODOO_USER", raising=False)
    monkeypatch.delenv("ODOO_PASSWORD", raising=False)
    from routes import wireguard

    for name in ("_odoo_proxy", "ODOO_PROXY_URL", "ODOO_API_KEY", "httpx"):
        assert not hasattr(wireguard, name), name
    assert "odoo" not in (REPO / "src/core/routes/wireguard.py").read_text().lower()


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


def test_compose_gives_the_coordinator_no_odoo_account():
    env = _compose_env("langgraph-server")
    assert not [k for k in env if "ODOO" in k]
    assert not [k for k, v in env.items() if "NETTRADES_SERVICE_" in v]


def test_compose_gives_the_proxy_only_the_service_user():
    env = _compose_env("odoo-proxy")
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
