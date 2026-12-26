"""#428: the admin console switches the operational mode.

The page shows the Launcher's panel (launcher/mode-switch.js, opened in a
browser by launcher/test-e2e/web-pages.js). Checked here is what the app
behind it does:

  - only a signed-in administrator can read or change the mode;
  - the Coordinator is asked with the service key, and told who pressed the
    button and which mode the change was decided on;
  - what goes wrong comes back as a sentence the page can show, with nothing
    about the Coordinator's address or key in it.

main.py runs in a subprocess because the UI's package is also called ``app``
(so is src/core/app.py) and the two cannot share sys.modules.
"""

import json
import subprocess
import sys
import tempfile
import textwrap

import pytest

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
TESTS = REPO / "src" / "core" / "tests"
KEY = "a-service-key-0123456789"
ADA = {"id": "prn_ada", "name": "Ada", "roles": ["admin"], "is_admin": True}
MEMBER = {**ADA, "roles": ["member"], "is_admin": False}
TOKEN = "Bearer token-of-prn_ada"
PATH = "/admin/api/operational-mode"
TO_HYBRID = {"mode": "hybrid", "previous_mode": "sovereign"}

# The Coordinator is a stand-in that records what it was asked: method, address,
# the person's token, the service key, body. Each step is (who is signed in, method, body, the
# Coordinator's answer), and the path if it isn't PATH.
_DRIVER = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, {ui!r})
    sys.path.append({tests!r})
    import httpx
    from fastapi.testclient import TestClient
    import app.main as m
    import ui_session

    asked = []
    answer = None

    class Coordinator(httpx.AsyncClient):
        def __init__(self, **kw):
            super().__init__(transport=httpx.MockTransport(self.reply), **kw)

        @staticmethod
        def reply(request):
            asked.append([request.method, str(request.url),
                          request.headers.get("authorization"),
                          request.headers.get("x-api-key"),
                          json.loads(request.content or b"null")])
            if answer is None:
                raise httpx.ConnectError("no route to 10.9.8.7")
            return httpx.Response(answer[0], json=answer[1])

    m.httpx.AsyncClient = Coordinator
    c = TestClient(m.app, client=("127.0.0.1", 5000), raise_server_exceptions=False)
    out = []
    for user, method, body, answer, *path in json.loads(sys.argv[1]):
        headers = {{}}
        if user:
            headers["cookie"] = ui_session.cookie(m, user)
        r = c.request(method, *(path or [{path!r}]), json=body, headers=headers,
                      follow_redirects=False)
        kind = r.headers.get("content-type", "")
        out.append([r.status_code, r.json() if "json" in kind else None])
    print("RESULT" + json.dumps([out, asked]))
""")


def run(*steps):
    """The app's answers, and what the Coordinator was asked."""
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            _DRIVER.format(ui=str(UI), tests=str(TESTS), path=PATH),
            json.dumps(steps),
        ],
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": tempfile.gettempdir(),
            "SESSION_SECRET": "s" * 40,
            "LANGGRAPH_URL": "http://coordinator:8000",
            "LANGGRAPH_API_KEY": KEY,
        },
        capture_output=True,
        text=True,
        timeout=60,
        cwd=tempfile.gettempdir(),
    )
    line = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    assert line, r.stdout + r.stderr
    return json.loads(line[0][6:])


def test_an_administrator_reads_and_changes_the_mode():
    now = {"mode": "sovereign", "name": "100% Sovereign AI"}
    then = {"mode": "hybrid", "name": "Hybrid Mode"}
    out, asked = run(
        (ADA, "GET", None, (200, now)), (ADA, "PUT", TO_HYBRID, (200, then))
    )
    assert out == [[200, now], [200, then]]
    address = "http://coordinator:8000/operational-mode"
    assert asked == [
        ["GET", address, TOKEN, None, None],
        ["PUT", address, TOKEN, None, TO_HYBRID],
    ]


def test_nobody_else_can():
    steps = [
        (who, method, TO_HYBRID, (200, {}))
        for who in (None, MEMBER)
        for method in ("GET", "PUT")
    ]
    out, asked = run(*steps)
    assert [status for status, _ in out] == [401, 401, 403, 403]
    assert asked == []


@pytest.mark.parametrize(
    "body",
    [
        {"mode": "hybrid"},
        {**TO_HYBRID, "mode": "purple"},
        {**TO_HYBRID, "previous_mode": ""},
    ],
)
def test_a_change_names_both_modes(body):
    out, asked = run((ADA, "PUT", body, (200, {})))
    assert out[0][0] == 422 and asked == []


def test_what_goes_wrong_is_said_in_words():
    changed = {"detail": {"error": "x", "mode_in_force": "cloud", "name": "Cloud"}}
    unsaved = {"detail": {"mode_in_force": "sovereign", "name": "100% Sovereign AI"}}
    out, _ = run(
        (ADA, "PUT", TO_HYBRID, (409, changed)),
        (ADA, "PUT", TO_HYBRID, (503, unsaved)),
        (ADA, "PUT", TO_HYBRID, (401, {"detail": "Unauthorized"})),
        (ADA, "GET", None, (503, {"detail": "nettrades_infra is not available yet"})),
        (ADA, "GET", None, None),
        (ADA, "PUT", TO_HYBRID, (403, {"detail": {"missing": "x"}})),
    )
    assert out[0] == [
        409,
        {"detail": "Someone changed the mode in the meantime. It is now Cloud."},
    ]
    assert out[1] == [
        503,
        {
            "detail": "The Coordinator could not save it. "
            "The mode is still 100% Sovereign AI."
        },
    ]
    assert out[3] == [503, {"detail": "The Coordinator answered HTTP 503."}]
    # The Coordinator doesn't know the person any more, or not their role.
    assert out[2] == [401, {"detail": "Please sign in again"}]
    assert out[5] == [403, {"detail": "Your role does not allow this"}]
    status, body = out[4]
    assert status == 502 and "10.9.8.7" not in json.dumps(body)
    assert "nettrades-ui log" in body["detail"]
