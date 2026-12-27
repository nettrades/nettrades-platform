"""Admin-API shell/.env injection and LAN-registration IP validation."""

import importlib.util
import sys

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import REPO

UI_DIR = REPO / "deploy" / "docker" / "nettrades-ui"


# ---------------------------------------------------------------------------
# helpers to import modules by path (hyphenated dirs / Odoo package layout)
# ---------------------------------------------------------------------------
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def admin_mod():
    """Import the UI's admin router under a private package name.

    The UI package is called ``app`` and ``src/core/app.py`` is also ``app``;
    both cannot live in sys.modules, so map the UI directory to ``ui_app``.
    """
    import importlib
    import types

    pkg = types.ModuleType("ui_app")
    pkg.__path__ = [str(UI_DIR / "app")]
    sys.modules["ui_app"] = pkg
    try:
        return importlib.import_module("ui_app.admin")
    except Exception as e:  # pragma: no cover
        pytest.skip(f"UI admin module not importable here: {e}")


@pytest.fixture()
def admin_client(admin_mod, monkeypatch):
    calls = []

    class _Proc:
        returncode = 0

        async def communicate(self):
            return b"nettrades-odoo-1\n", b""

    async def fake_exec(*argv, **kw):
        calls.append(list(argv))
        return _Proc()

    async def fail_shell(*a, **k):  # any shell use is a test failure
        raise AssertionError(f"shell invoked: {a}")

    monkeypatch.setattr(admin_mod.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(
        admin_mod.asyncio, "create_subprocess_shell", fail_shell, raising=False
    )
    api = FastAPI()
    api.include_router(admin_mod.router)
    api.dependency_overrides[admin_mod.require_admin] = lambda: {"uid": 2}
    return TestClient(api, raise_server_exceptions=False), calls


# ---------------------------------------------------------------------------
# container actions
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "evil",
    [
        "x';touch%20/tmp/pwned;echo%20'",
        "a%20b",
        "a;b",
        "$(id)",
        "`id`",
        "A",
        "x" * 70,
        "-rf",
        "a%0Ab",
        "../x",
    ],
)
def test_container_action_rejects_malicious_service(admin_client, evil):
    c, calls = admin_client
    r = c.post(f"/admin/api/containers/restart/{evil}")
    assert r.status_code in (400, 404, 422), r.text
    assert calls == [], "no command may run for an invalid service name"


def test_container_action_uses_argument_lists(admin_client):
    c, calls = admin_client
    r = c.post("/admin/api/containers/restart/langgraph-server")
    assert r.status_code == 200 and r.json()["success"] is True
    assert calls[0] == [
        "docker",
        "ps",
        "-a",
        "--filter",
        "label=com.docker.compose.service=langgraph-server",
        "--format",
        "{{.Names}}",
    ]
    assert calls[1] == ["docker", "restart", "nettrades-odoo-1"]


def test_container_action_rejects_unknown_action(admin_client):
    c, calls = admin_client
    assert c.post("/admin/api/containers/rm/langgraph-server").status_code == 400
    assert calls == []


# ---------------------------------------------------------------------------
# backups: the server makes them (#636), so this app has no way to them
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/admin/api/backups"),
        ("POST", "/admin/api/backup/run"),
        ("POST", "/admin/api/backup/config"),
        ("POST", "/admin/api/restore"),
    ],
)
def test_this_app_neither_makes_nor_restores_backups(admin_client, method, path):
    c, calls = admin_client
    r = c.request(method, path, json={"backup_path": "nettrades-backup-1.tar.gz"})
    assert r.status_code == 404 and calls == []


def test_this_app_has_neither_the_scripts_nor_the_backups():
    compose = yaml.safe_load(
        (REPO / "deploy" / "docker" / "docker-compose.yaml").read_text()
    )
    assert compose["services"]["nettrades-ui"]["volumes"] == ["./secrets/ui:/run/ui:ro"]


# ---------------------------------------------------------------------------
# LAN-mode registration: spoke-supplied IP
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def validation():
    return _load(
        "gpu_validation",
        REPO
        / "odoo-modules"
        / "nettrades_gpu_admin"
        / "controllers"
        / "_validation.py",
    )


@pytest.mark.parametrize("ok", ["192.168.1.20", "10.0.0.5", "172.16.4.9", " 10.1.2.3 "])
def test_lan_ip_accepts_private_ipv4(validation, ok):
    assert validation.validate_lan_ip(ok) == ok.strip()


@pytest.mark.parametrize(
    "bad",
    [
        "8.8.8.8",
        "127.0.0.1",
        "169.254.1.1",
        "224.0.0.1",
        "0.0.0.0",
        "255.255.255.255",
        "evil.example",
        "10.0.0.5:50052",
        "10.0.0.5\nRPC_X=1",
        "10.0.0.5,10.0.0.6",
        "::1",
        "fe80::1",
        "10.0.0",
        "$(id)",
        "",
        None,
        5,
        ["10.0.0.5"],
    ],
)
def test_lan_ip_rejects_everything_else(validation, bad):
    with pytest.raises(ValueError):
        validation.validate_lan_ip(bad)


@pytest.mark.parametrize("ok", ["gpu-node-1", "ws01.lab", "A"])
def test_node_name_ok(validation, ok):
    assert validation.validate_node_name(ok) == ok


@pytest.mark.parametrize("bad", ["", "a b", "../x", "a;b", "x" * 70, "-x", None])
def test_node_name_bad(validation, bad):
    with pytest.raises(ValueError):
        validation.validate_node_name(bad)
