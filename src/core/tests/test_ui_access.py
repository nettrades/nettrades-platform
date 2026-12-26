"""UI chat / upload / voice endpoints: authentication, size limits, session hygiene.

main.py is exercised in a subprocess because the UI's package is also called
``app`` (so is src/core/app.py) and the two cannot share sys.modules.
"""

import importlib.util
import json
import logging
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
TESTS = REPO / "src" / "core" / "tests"
STRONG = "s" * 40
ADA = {"id": "prn_ada", "name": "Ada", "roles": ["member"], "is_admin": False}


def _load_guards():
    spec = importlib.util.spec_from_file_location("ui_guards", UI / "app" / "guards.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ui_guards"] = mod
    spec.loader.exec_module(mod)
    return mod


g = _load_guards()

_DRIVER = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, {ui!r})
    sys.path.append({tests!r})
    from fastapi.testclient import TestClient
    import app.main as m
    import ui_session

    spec = json.loads(sys.argv[1])
    c = TestClient(m.app, client=(spec["client"], 5000), raise_server_exceptions=False)
    headers = {{}}
    if spec.get("user"):
        headers["cookie"] = ui_session.cookie(m, spec["user"])
    if spec.get("cookie"):
        headers["cookie"] = m.COOKIE + "=" + spec["cookie"]
    out = {{}}
    for name, (path, kind, size) in spec["requests"].items():
        if kind == "json":
            r = c.post(path, json={{"messages": [{{"role": "user", "content": "hi"}}], "model": "x"}}, headers=headers)
        else:
            r = c.post(path, files={{"file": (kind, b"a" * size)}}, headers=headers)
        out[name] = r.status_code
    print("RESULT" + json.dumps(out))
""")


def run_ui(env, client, requests, user=None, cookie=None):
    spec = {"client": client, "requests": requests, "user": user, "cookie": cookie}
    full_env = {
        "PATH": "/usr/bin:/bin",
        "HOME": tempfile.gettempdir(),
        "SESSION_SECRET": STRONG,
        "ASR_SERVICE_URL": "",
        **env,
    }
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            _DRIVER.format(ui=str(UI), tests=str(TESTS)),
            json.dumps(spec),
        ],
        env=full_env,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(UI),
    )
    line = [l for l in r.stdout.splitlines() if l.startswith("RESULT")]
    assert line, r.stdout + r.stderr
    return json.loads(line[0][6:])


REQS = {
    "chat": ("/ui/chat", "json", 0),
    "extract": ("/ui/attachments/extract", "notes.txt", 100),
    "voice": ("/ui/voice/transcribe", "a.webm", 100),
}


# ---- who may call the endpoints --------------------------------------------
def test_remote_anonymous_is_rejected_by_default():
    out = run_ui({}, "203.0.113.9", REQS)
    assert out == {"chat": 401, "extract": 401, "voice": 401}


def test_local_anonymous_is_allowed_when_auth_is_off():
    out = run_ui({}, "127.0.0.1", REQS)
    assert out["extract"] == 200
    assert 401 not in out.values()


def test_remote_anonymous_allowed_only_with_explicit_opt_in():
    out = run_ui({"ALLOW_ANONYMOUS_UI": "true"}, "203.0.113.9", REQS)
    assert out["extract"] == 200 and 401 not in out.values()


def test_auth_enabled_rejects_anonymous_even_from_localhost():
    out = run_ui({"AUTH_ENABLED": "true"}, "127.0.0.1", REQS)
    assert out == {"chat": 401, "extract": 401, "voice": 401}


def test_the_cookie_is_only_for_https_when_people_come_by_https():
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        'import app.main as m; print("COOKIE", m.COOKIE)'
    )
    for address, name in (
        ("https://192.0.2.5", "__Host-nettrades"),
        ("", "nettrades_session"),
    ):
        r = subprocess.run(
            [sys.executable, "-c", code, str(UI)],
            capture_output=True,
            text=True,
            env={
                "PATH": "/usr/bin:/bin",
                "SESSION_SECRET": STRONG,
                "DOMAIN": "192.0.2.5",
                "NETTRADES_WEB_URL": address,
            },
            cwd=str(UI),
        )
        assert f"COOKIE {name}\n" in r.stdout, r.stderr


def test_logged_in_user_is_allowed_remotely():
    out = run_ui({"AUTH_ENABLED": "true"}, "203.0.113.9", REQS, user=ADA)
    assert out["extract"] == 200 and 401 not in out.values()


@pytest.mark.parametrize("made_up", ["x" * 43, "short", "a" * 5000, '"; x=y'])
def test_a_made_up_cookie_signs_nobody_in(made_up):
    out = run_ui(
        {"AUTH_ENABLED": "true"}, "203.0.113.9", {"chat": REQS["chat"]}, cookie=made_up
    )
    assert out == {"chat": 401}


# ---- size limits -----------------------------------------------------------
def test_oversized_upload_is_rejected_with_413():
    big = {
        "extract": ("/ui/attachments/extract", "big.txt", 400_000),
        "voice": ("/ui/voice/transcribe", "big.webm", 400_000),
        "small": ("/ui/attachments/extract", "ok.txt", 100),
    }
    out = run_ui({"MAX_UPLOAD_BYTES": "100000"}, "127.0.0.1", big)
    assert out == {"extract": 413, "voice": 413, "small": 200}


def test_invalid_pdf_returns_an_error_and_leaves_no_temp_file():
    before = set(Path(tempfile.gettempdir()).iterdir())
    out = run_ui({}, "127.0.0.1", {"pdf": ("/ui/attachments/extract", "x.pdf", 500)})
    assert out["pdf"] == 200  # handler reports the failure in the body, as before
    leaked = [
        p
        for p in set(Path(tempfile.gettempdir()).iterdir()) - before
        if p.suffix == ".pdf"
    ]
    assert leaked == []


def test_this_app_opens_no_document_itself():
    """The document reader does: this app has people's sessions (#281)."""
    for file in (UI / "app").glob("*.py"):
        text = file.read_text()
        assert not re.search("import (pdf|pypdf|docx|openpyxl|zipfile)", text), file
        assert "delete=False" not in text


# ---- pure helpers ----------------------------------------------------------
class _Up:
    def __init__(self, data):
        self._d = data

    async def read(self, n=-1):
        return self._d if n < 0 else self._d[:n]


def test_read_limited_enforces_the_limit():
    import asyncio

    from fastapi import HTTPException

    assert asyncio.run(g.read_limited(_Up(b"x" * 10), 10)) == b"x" * 10
    with pytest.raises(HTTPException) as e:
        asyncio.run(g.read_limited(_Up(b"x" * 11), 10))
    assert e.value.status_code == 413


@pytest.mark.parametrize(
    "weak", [None, "", "changeit", "CHANGEIT", "password", "short", "x" * 31]
)
def test_weak_session_secret_is_replaced_by_a_random_one(weak, caplog):
    with caplog.at_level(logging.WARNING):
        a = g.resolve_session_secret(weak, logging.getLogger("t"))
        b = g.resolve_session_secret(weak, logging.getLogger("t"))
    assert a != b and len(a) >= 32 and a not in ("changeit", weak)
    assert any("SESSION_SECRET" in r.message for r in caplog.records)


def test_strong_session_secret_is_kept():
    assert g.resolve_session_secret(STRONG, logging.getLogger("t")) == STRONG


@pytest.mark.parametrize(
    "domain,expected",
    [
        ("nettrades.ai", True),
        ("hub.example.com", True),
        ("https://hub.example.com", True),
        ("hub.example.com:8443", True),
        ("localhost", False),
        ("127.0.0.1", False),
        ("192.168.1.5", False),
        ("10.0.0.2:8000", False),
        ("nas.local", False),
        ("hub.lan", False),
        ("changeit", False),
        ("", False),
    ],
)
def test_cookie_secure_flag_follows_the_domain(domain, expected):
    assert g.cookie_secure(domain) is expected


def test_cookie_secure_explicit_override_wins():
    assert g.cookie_secure("localhost", "true") is True
    assert g.cookie_secure("nettrades.ai", "false") is False
