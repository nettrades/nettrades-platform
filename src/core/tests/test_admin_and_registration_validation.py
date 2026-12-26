"""Admin-API shell/.env injection and LAN-registration IP validation."""

import importlib.util
import os
import stat
import sys

import pytest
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
# restore path traversal + injection
# ---------------------------------------------------------------------------
@pytest.fixture()
def backups(tmp_path, monkeypatch):
    d = tmp_path / "backups"
    d.mkdir()
    good = d / "nettrades-backup-2026-12-03.tar.gz"
    good.write_bytes(b"x")
    (tmp_path / "secret.tar.gz").write_bytes(b"x")
    (d / "evil-link.tar.gz").symlink_to(tmp_path / "secret.tar.gz")
    monkeypatch.setenv("BACKUP_DIR", str(d))
    return d, good


@pytest.mark.parametrize(
    "bad",
    [
        "../secret.tar.gz",
        "/etc/passwd",
        "nettrades-backup-x.tar.gz; id",
        "$(id)",
        "evil-link.tar.gz",
        "nettrades-backup-2026-12-03.tar.gz.sh",
        "nettrades-backup-2026-12-03.tar.gz\x00.sh",
        "nonexistent.tar.gz",
        "",
    ],
)
def test_restore_rejects_bad_paths(admin_client, backups, bad):
    c, calls = admin_client
    r = c.post("/admin/api/restore", json={"backup_path": bad})
    assert r.status_code == 400, (bad, r.text)
    assert calls == []


def test_restore_accepts_real_backup_and_passes_resolved_path(admin_client, backups):
    c, calls = admin_client
    d, good = backups
    for given in (good.name, str(good)):
        calls.clear()
        r = c.post("/admin/api/restore", json={"backup_path": given})
        assert r.status_code == 200
        assert calls and calls[0][:2] == ["bash", "/app/scripts/restore.sh"]
        assert calls[0][2] == str(good.resolve()) and calls[0][3] == "--auto"


# ---------------------------------------------------------------------------
# .env writing
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "repo",
    [
        "x'; touch /tmp/pwned_env; #",
        "a\nB=evil",
        "$(id)",
        "`id`",
        "a b",
        "/ok/../../etc",
        "",
        "x" * 600,
        "a\\b",
        'q"q',
    ],
)
def test_backup_config_rejects_values_that_could_inject_into_env(
    admin_client, admin_mod, tmp_path, monkeypatch, repo
):
    c, _ = admin_client
    env = tmp_path / ".env"
    env.write_text("KEEP=1\n")
    monkeypatch.setattr(admin_mod, "ENV_FILE", str(env))
    r = c.post(
        "/admin/api/backup/config", json={"repository": repo, "schedule": "0 2 * * *"}
    )
    assert r.status_code == 400
    assert env.read_text() == "KEEP=1\n"


@pytest.mark.parametrize(
    "sched", ["* * * * *; id", "0 2 * *", "a b c d e", "0 2 * * * *", "$(id) * * * *"]
)
def test_backup_config_rejects_bad_cron(
    admin_client, admin_mod, tmp_path, monkeypatch, sched
):
    c, _ = admin_client
    monkeypatch.setattr(admin_mod, "ENV_FILE", str(tmp_path / ".env"))
    r = c.post(
        "/admin/api/backup/config",
        json={"repository": "/srv/backups", "schedule": sched},
    )
    assert r.status_code == 400


def test_backup_config_good_values_written_owner_only(
    admin_client, admin_mod, tmp_path, monkeypatch
):
    c, _ = admin_client
    env = tmp_path / ".env"
    env.write_text("KEEP=1\nBACKUP_REPOSITORY='old'\n")
    monkeypatch.setattr(admin_mod, "ENV_FILE", str(env))
    r = c.post(
        "/admin/api/backup/config",
        json={
            "repository": "sftp:backup@host.example:/srv/restic",
            "schedule": "0 2 * * *",
        },
    )
    assert r.status_code == 200
    text = env.read_text()
    assert "KEEP=1\n" in text
    assert "BACKUP_REPOSITORY='sftp:backup@host.example:/srv/restic'\n" in text
    assert "BACKUP_SCHEDULE='0 2 * * *'\n" in text
    assert stat.S_IMODE(os.stat(env).st_mode) == 0o600


def test_env_values_that_pass_validation_are_inert_when_sourced(
    admin_client, admin_mod, tmp_path, monkeypatch
):
    """Belt and braces: whatever validation lets through must not execute when
    the scripts `source` the file."""
    import subprocess

    c, _ = admin_client
    env = tmp_path / ".env"
    monkeypatch.setattr(admin_mod, "ENV_FILE", str(env))
    marker = tmp_path / "pwned"
    c.post(
        "/admin/api/backup/config",
        json={"repository": "/srv/restic", "schedule": "0 2 * * *"},
    )
    subprocess.run(["bash", "-c", f"set -a; source {env}; true"], check=True)
    assert not marker.exists()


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
