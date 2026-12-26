"""#507: the Coordinator's address without a path, in the web interface.

- nothing chosen, or the Coordinator doesn't answer: the page with the
  button to sign in; who is signed in goes on to the chat;
- the organisation's name, welcome text and logo, as text and as a picture;
- an own page, in a sandbox without scripts;
- another address, unless it leads back here;
- /chat opens with each choice, and the Coordinator is asked once for many
  visitors.
"""

import base64
import json
import subprocess
import sys
import tempfile
import textwrap

import pytest

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
MIA = {"id": "prn_mia", "name": "Mia", "roles": ["member"], "is_admin": False}
LOGO = b"\x89PNG\r\n\x1a\n" + b"x" * 9
FIRST = {
    "version": 3,
    "choice": "nettrades",
    "name": "",
    "welcome": "",
    "address": "",
    "page": None,
    "logo": None,
    "logo_type": None,
    "changed_by_name": "Ada",
}

_DRIVER = textwrap.dedent("""
    import json, sys
    sys.path[:0] = [{ui!r}, {tests!r}]
    import httpx
    from fastapi.testclient import TestClient
    import app.main as m
    from app import coordinator, first
    from ui_session import cookie

    given = json.loads(sys.stdin.read())
    asked, out = [], []

    def reply(request):
        asked.append([str(request.url), request.headers.get("x-api-key")])
        if given["first"] is None:
            raise httpx.ConnectError("no route to 10.9.8.7")
        if request.url.params["have"] == str(given["first"]["version"]):
            return httpx.Response(200, json={{"version": given["first"]["version"]}})
        return httpx.Response(200, json=given["first"])

    for path, user in given["visits"]:
        if path == "later":
            first.chosen._until = 0
            given["first"] = user
            continue
        coordinator.client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
        c = TestClient(m.app, base_url="https://ai.example.org", follow_redirects=False)
        headers = {{"Accept": "text/html"}}
        if user:
            headers["Cookie"] = cookie(m, user)
        r = c.get(path, headers=headers)
        out.append([r.status_code, dict(r.headers), r.text, r.content.hex()[:60]])
    print("RESULT" + json.dumps([out, asked]))
""")


def visit(first, *visits):
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            _DRIVER.format(ui=str(UI), tests=str(REPO / "src" / "core" / "tests")),
        ],
        input=json.dumps(
            {
                "first": first,
                "visits": [v if isinstance(v, tuple) else (v, None) for v in visits],
            }
        ),
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": tempfile.gettempdir(),
            "SESSION_SECRET": "s" * 40,
            "LANGGRAPH_API_KEY": "a-service-key-0123456789",
            "LANGGRAPH_URL": "http://coordinator",
            "NETTRADES_WEB_URL": "https://ai.example.org",
            "DOMAIN": "ai.example.org",
        },
        capture_output=True,
        text=True,
        timeout=60,
        cwd=UI,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.split("RESULT", 1)[1])


@pytest.mark.parametrize("answer", [FIRST, None])
def test_the_sign_in_is_the_default(answer):
    [first, chat, signed_in], asked = visit(answer, "/", "/chat", ("/", MIA))
    assert first[0] == 200
    assert "<h1>NETTRADES</h1>" in first[2] and "Sign in" in first[2]
    assert "script-src 'self'" in first[1]["content-security-policy"]
    assert chat[0] == 200 and "<title>" in chat[2]
    assert (signed_in[0], signed_in[1]["location"]) == (303, "/chat")
    # Three visits, one question, with the service key.
    assert asked == [
        ["http://coordinator/first-page?have=-1", "a-service-key-0123456789"]
    ]


def test_the_name_the_welcome_text_and_the_logo():
    own = {
        **FIRST,
        "name": "Example <b>",
        "welcome": "Hello\n<script>x</script>",
        "logo": base64.b64encode(LOGO).decode(),
        "logo_type": "image/png",
    }
    [first, logo], _ = visit(own, "/", "/ui/logo?v=3")
    assert "<h1>Example &lt;b&gt;</h1>" in first[2]
    assert "Hello\n&lt;script&gt;" in first[2] and "<script>" not in first[2]
    assert 'src="/ui/logo?v=3"' in first[2]
    assert (logo[1]["content-type"], logo[3]) == ("image/png", LOGO.hex()[:60])
    assert logo[1]["x-content-type-options"] == "nosniff"
    assert "max-age" in logo[1]["cache-control"]
    [none], _ = visit(FIRST, "/ui/logo")
    assert none[0] == 404


def test_an_own_page_is_shown_in_a_sandbox():
    page = "<h1>Ours</h1><script>x()</script>"
    [first, chat, admin], _ = visit(
        {**FIRST, "choice": "page", "page": page}, "/", "/chat", ("/admin", MIA)
    )
    assert (first[0], first[2]) == (200, page)
    rules = [r.strip() for r in first[1]["content-security-policy"].split(";")]
    assert rules[0].split() == [
        "sandbox",
        "allow-popups",
        "allow-popups-to-escape-sandbox",
    ]
    assert "default-src 'none'" in rules and "form-action 'none'" in rules
    assert not any(r.startswith(("script-src", "connect-src")) for r in rules)
    assert first[1]["x-content-type-options"] == "nosniff"
    assert "Ours" not in chat[2]
    assert "script-src 'self'" in chat[1]["content-security-policy"]
    assert admin[0] == 403  # for administrators, and the choice doesn't matter


def test_another_address():
    def go(address, **headers):
        [first], _ = visit({**FIRST, "choice": "address", "address": address}, "/")
        return first[0], first[1].get("location")

    assert go("https://example.org/start?a=b") == (302, "https://example.org/start?a=b")
    assert go("/odoo") == (302, "/odoo")
    # Back to this page: the browser would go round for ever.
    for here in ("https://ai.example.org", "https://ai.example.org/?a=b", "/"):
        assert go(here) == (200, None)


def test_a_change_is_seen_and_an_absence_is_not():
    changed = {**FIRST, "version": 4, "name": "New"}
    [one, two, three, four], asked = visit(
        {**FIRST, "name": "Old"},
        "/",
        ("later", changed),
        "/",
        ("later", None),
        "/",
        ("later", changed),
        "/",
    )
    assert "Old" in one[2]
    assert all("New" in page[2] for page in (two, three, four))
    assert [url.split("=")[1] for url, _ in asked] == ["-1", "3", "4", "4"]


def test_a_page_that_does_not_exist():
    [missing], _ = visit(FIRST, "/administrator")
    assert missing[0] == 404 and "There is no such page" in missing[2]
