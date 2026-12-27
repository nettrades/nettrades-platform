"""nettrades-ui: no exception text in responses, and no off-site login redirect.

Covers the CodeQL alerts py/stack-trace-exposure and py/url-redirection in
deploy/docker/nettrades-ui/app/admin.py, signin.py and main.py:

- An exception's message (internal host names, paths, library errors) must
  not reach the browser. It is logged on the server instead, and the
  response carries a fixed message.
- ``safe_next`` must not let ``?next=`` send a person who signs in to another
  site. Browsers treat ``\\`` like ``/``, so ``/\\evil.com`` is ``//evil.com``.
"""

import importlib
import json
import logging
import subprocess
import sys
import tempfile
import textwrap
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
SECRET = "db-internal.example:5432 password=hunter2"


@pytest.fixture(scope="module")
def admin_mod():
    # Same private package name as test_admin_and_registration_validation.py:
    # the UI package is "app", which src/core/app.py already is.
    pkg = types.ModuleType("ui_app")
    pkg.__path__ = [str(UI / "app")]
    sys.modules["ui_app"] = pkg
    return importlib.import_module("ui_app.admin")


@pytest.fixture(scope="module")
def signin_mod(admin_mod):
    return importlib.import_module("ui_app.signin")


# ---------------------------------------------------------------------------
# safe_next
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "evil",
    [
        "/\\evil.com",
        "/\\/evil.com",
        "/\\\\evil.com",
        "//evil.com",
        "https://evil.com",
        "javascript:alert(1)",
        "/\t/evil.com",
        "/\n/evil.com",
        "/\x00",
        "",
        None,
        "admin",
    ],
)
def test_safe_next_refuses_offsite_targets(signin_mod, evil):
    assert signin_mod.safe_next(evil) == "/chat"


@pytest.mark.parametrize("ok", ["/admin", "/admin?tab=nodes", "/admin/x#y", "/"])
def test_safe_next_keeps_local_paths(signin_mod, ok):
    assert signin_mod.safe_next(ok) == ok


# ---------------------------------------------------------------------------
# admin API: exception text stays in the log
# ---------------------------------------------------------------------------
class _Boom:
    """httpx.AsyncClient stand-in whose every request raises."""

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, *a, **k):
        raise RuntimeError(SECRET)

    post = request = get


@pytest.fixture()
def failing_admin(admin_mod, monkeypatch, tmp_path):
    async def exec_raises(*a, **k):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(admin_mod.asyncio, "create_subprocess_exec", exec_raises)
    monkeypatch.setattr(admin_mod.httpx, "AsyncClient", _Boom)
    backups = tmp_path / "backups"
    backups.mkdir()
    (backups / "nettrades-backup-1.tar.gz").write_bytes(b"x")
    monkeypatch.setenv("BACKUP_DIR", str(backups))
    api = FastAPI()
    api.include_router(admin_mod.router)
    # As the sign-in makes it.
    admin = {"id": "prn_1", "name": "ada", "roles": ["admin"], "is_admin": True}
    for allowed in (admin_mod.require_admin, admin_mod.require_console):
        api.dependency_overrides[allowed] = lambda: admin
    return TestClient(api, raise_server_exceptions=False)


ADMIN_CALLS = [
    ("get", "/admin/api/containers", None),
    ("post", "/admin/api/containers/restart/odoo", None),
    ("get", "/admin/api/nodes", None),
    ("get", "/admin/api/cluster", None),
    ("post", "/admin/api/cluster/8/start", None),
    ("post", "/admin/api/cluster/8/stop", None),
    ("get", "/admin/api/routing", None),
    ("post", "/admin/api/voice/test", None),
    ("post", "/admin/api/backup/run", None),
    ("post", "/admin/api/restore", {"backup_path": "nettrades-backup-1.tar.gz"}),
]


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_admin_errors_are_logged_not_returned(
    failing_admin, caplog, method, path, body
):
    with caplog.at_level(logging.ERROR):
        r = getattr(failing_admin, method)(path, **({"json": body} if body else {}))
    assert r.status_code == 200
    assert SECRET not in r.text
    assert "RuntimeError" not in r.text
    assert "nettrades-ui log" in r.text  # the admin is told where to look
    assert SECRET in caplog.text  # ...and the details are there


def test_the_voice_test_says_when_the_module_is_off(failing_admin, monkeypatch):
    def message():
        return failing_admin.post("/admin/api/voice/test").json()["message"]

    monkeypatch.setenv("NETTRADES_MODULES", "models,cluster")
    assert "nettrades modules add speech" in message()
    # A speech service of the administrator's own is asked all the same.
    monkeypatch.setenv("ASR_SERVICE_URL", "http://speech.example.org")
    assert "nettrades-ui log" in message()
    monkeypatch.delenv("ASR_SERVICE_URL")
    monkeypatch.setenv("NETTRADES_MODULES", "models,speech")
    assert "nettrades-ui log" in message()


# ---------------------------------------------------------------------------
# main.py (run in a subprocess: its package name "app" clashes with src/core)
# ---------------------------------------------------------------------------
_DRIVER = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, {ui!r})
    from fastapi.testclient import TestClient
    import app.main as m

    SECRET = {secret!r}

    def boom(*a, **k):
        raise RuntimeError(SECRET)

    class Boom:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **k): raise RuntimeError(SECRET)

    m.templates.get_template = boom
    m.httpx.AsyncClient = Boom
    async def away(*a, **k): raise m.httpx.ConnectError(SECRET)
    m.coordinator.client.post = away
    m.app.dependency_overrides[m.require_chat_access] = lambda: None
    c = TestClient(m.app, raise_server_exceptions=False)
    out = {{}}
    r = c.get("/chat")
    out["index"] = [r.status_code, r.text]
    r = c.post("/ui/attachments/extract", files={{"file": ("a.pdf", b"%PDF-1.4 x")}})
    out["pdf"] = [r.status_code, r.text]
    print("RESULT" + json.dumps(out))
""")


@pytest.fixture(scope="module")
def main_results():
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": tempfile.gettempdir(),
        "SESSION_SECRET": "s" * 40,
        "ASR_SERVICE_URL": "",
    }
    r = subprocess.run(
        [sys.executable, "-c", _DRIVER.format(ui=str(UI), secret=SECRET)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(UI),
    )
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT")]
    assert line, r.stdout + r.stderr
    return json.loads(line[0][6:]), r.stderr


@pytest.mark.parametrize("name", ["index", "pdf"])
def test_main_errors_are_logged_not_returned(main_results, name):
    results, log = main_results
    _status, text = results[name]
    assert SECRET not in text
    assert "RuntimeError" not in text
    assert SECRET in log


def test_index_error_page_is_a_server_error(main_results):
    results, _ = main_results
    assert results["index"][0] == 500
