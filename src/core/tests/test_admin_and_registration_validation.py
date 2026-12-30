"""The admin app has no way to the server; and LAN-registration IP validation."""

import ast
import importlib.util
import os
import subprocess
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
    """The app, and every program that it tries to run: asyncio starts one with
    subprocess.Popen too."""
    calls = []

    def started(*args, **kw):
        calls.append(args)
        raise AssertionError(f"a program was started: {args}")

    monkeypatch.setattr(subprocess, "Popen", started)
    monkeypatch.setattr(os, "system", started)
    api = FastAPI()
    api.include_router(admin_mod.router)
    api.dependency_overrides[admin_mod.require_admin] = lambda: {"uid": 2}
    return TestClient(api, raise_server_exceptions=False), calls


# ---------------------------------------------------------------------------
# services: a program on the server does it (#778), so this app has no way to them
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/admin/api/containers"),
        ("POST", "/admin/api/containers/restart/langgraph-server"),
        ("POST", "/admin/api/containers/stop/x';touch%20/tmp/pwned;echo%20'"),
        ("POST", "/admin/api/voice/config"),
    ],
)
def test_this_app_neither_runs_services_nor_changes_settings(
    admin_client, method, path
):
    c, calls = admin_client
    body = {"service_url": "http://asr:9000", "model": "x"}
    r = c.request(method, path, json=body)
    assert r.status_code in (404, 405) and calls == []


def test_no_part_of_this_app_can_run_a_program():
    parts = list((UI_DIR / "app").glob("*.py"))
    assert len(parts) > 4
    for part in parts:
        used = set()
        for node in ast.walk(ast.parse(part.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                used |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                used.add(node.module)
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
        ways = {"subprocess", "pty", "system", "popen", "docker"}
        ways |= {"create_subprocess_exec", "create_subprocess_shell"}
        assert not used & ways, part.name


def test_its_image_has_no_docker():
    code = "\n".join(
        line
        for line in (UI_DIR / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if not line.startswith("#")
    )
    assert "FROM python:" in code and code.count("FROM ") == 1
    assert "/bin/docker" not in code and "docker.sock" not in code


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
