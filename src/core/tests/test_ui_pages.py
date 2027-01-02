"""The Coordinator's web pages (nettrades-ui): the chat, the pages around the
sign-in and the admin console run only the scripts this app serves, load nothing
from another site, and show what they get from a model, a NODE or a person as
text.

Part of this is a rule for the browser (the Content Security Policy that
app/headers.py sends) and part is how the pages are written. Both are checked
here: the policy only helps while the pages work under it, so a page with a
script or a style inside it must not come back. launcher/test-e2e/web-pages.js
and web-chat.js open the same pages in a browser.

main.py runs in a subprocess because the UI's package is also called ``app``
(so is src/core/app.py) and the two cannot share sys.modules.
"""

import html
import json
import re
import subprocess
import sys
import tempfile
import textwrap
from html.parser import HTMLParser

import pytest

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
TESTS = REPO / "src" / "core" / "tests"
PAGES = sorted((UI / "templates").glob("*.html"))
SCRIPTS = sorted((UI / "static").glob("*.js"))
STYLES = sorted((UI / "static").glob("*.css"))
# Files the image takes from the Launcher, so both show the same thing.
SHARED = [
    REPO / m
    for m in re.findall(
        r"^COPY (launcher/\S+) \./static/$",
        (UI / "Dockerfile").read_text(encoding="utf-8"),
        re.M,
    )
]
ADMIN = {"id": "prn_ada", "name": "Ada", "roles": ["admin"], "is_admin": True}
MEMBER = {**ADMIN, "roles": ["member"], "is_admin": False}
AUDITOR = {**ADMIN, "roles": ["auditor"], "is_admin": False}

_DRIVER = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, {ui!r})
    sys.path.append({tests!r})
    from fastapi.testclient import TestClient
    import app.main as m
    import ui_session

    c = TestClient(m.app, client=("127.0.0.1", 5000), raise_server_exceptions=False)
    out = []
    for path, user in json.loads(sys.argv[1]):
        headers = {{"accept": "text/html"}}
        if user:
            headers["cookie"] = ui_session.cookie(m, user)
        r = c.get(path, headers=headers, follow_redirects=False)
        out.append([r.status_code, dict(r.headers), r.text])
    print("RESULT" + json.dumps(out))
""")


def get(*requests, env=None):
    """(status, headers, text) of each (path, who is signed in) asked of the app."""
    full_env = {
        "PATH": "/usr/bin:/bin",
        "HOME": tempfile.gettempdir(),
        "SESSION_SECRET": "s" * 40,
        **(env or {}),
    }
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            _DRIVER.format(ui=str(UI), tests=str(TESTS)),
            json.dumps(requests),
        ],
        env=full_env,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=tempfile.gettempdir(),  # the app must find its files from anywhere
    )
    line = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    assert line, r.stdout + r.stderr
    return json.loads(line[0][6:])


def rules(headers):
    """The policy a browser gets, as {"script-src": ["'self'"], ...}."""
    parts = [p.split() for p in headers["content-security-policy"].split(";")]
    return {p[0]: p[1:] for p in parts if p}


# ---------------------------------------------------------------------------
# What the app tells the browser
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def answers():
    asked = {
        "chat": ("/chat", None),
        "sign-in": ("/auth/signed-out", None),
        "admin": ("/admin", ADMIN),
        "refused": ("/admin", MEMBER),
        "to sign-in": ("/admin", None),
        "missing": ("/no-such-page", None),
        "api": ("/ui/health", None),
        "script": ("/static/chat.js", None),
    }
    return dict(zip(asked, get(*asked.values())))


def test_every_answer_limits_what_a_page_may_do(answers):
    assert {n: a[0] for n, a in answers.items()} == {
        "chat": 200,
        "sign-in": 200,
        "admin": 200,
        "refused": 403,
        "to sign-in": 303,
        "missing": 404,
        "api": 200,
        "script": 200,
    }
    for name, (_, headers, _) in answers.items():
        policy = rules(headers)
        assert policy["default-src"] == ["'none'"], name
        for kind in ("script-src", "style-src", "connect-src", "form-action"):
            assert policy[kind] == ["'self'"], (name, kind)
        # No other site can show a page of ours, and no text of any kind can
        # be turned into HTML by a script, whoever wrote the script.
        assert policy["frame-ancestors"] == ["'none'"], name
        assert policy["base-uri"] == ["'none'"], name
        assert policy["require-trusted-types-for"] == ["'script'"], name
        assert policy["trusted-types"] == ["'none'"], name
        assert headers["x-content-type-options"] == "nosniff", name
        assert headers["x-frame-options"] == "DENY", name
        assert headers["referrer-policy"] == "same-origin", name
        # Only the chat's microphone button needs anything from the device.
        assert headers["permissions-policy"] == (
            "camera=(), geolocation=(), microphone=(self)"
        ), name


def test_the_pages_can_be_installed_like_an_app(answers):
    # On a phone or a computer (#290). A browser takes the name, the icons and
    # the first page from the manifest. What isn't there makes it refuse.
    assert rules(answers["chat"][1])["manifest-src"] == ["'self'"]
    static = UI / "static"
    manifest = json.loads((static / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone" and manifest["scope"] == "/"
    sizes = set()
    for icon in manifest["icons"]:
        data = (static / icon["src"].removeprefix("/static/")).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        real = "x".join(str(int.from_bytes(data[i : i + 4])) for i in (16, 20))
        assert real == icon["sizes"], icon["src"]
        sizes.add((real, icon.get("purpose", "any")))
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes
    # It opens pages that are there, and that ask to sign in when needed.
    paths = [manifest["start_url"], *(s["url"] for s in manifest["shortcuts"])]
    for status, _, _ in get(*((path, ADMIN) for path in paths)):
        assert status == 200
    for page in PAGES:
        files = _Page(page.read_text(encoding="utf-8")).files
        assert "/static/manifest.json" in files, page.name
        assert "/static/icon-180.png" in files, page.name  # iPhones and iPads
    # Nothing is kept on the phone: no program of ours runs in the background.
    for script in SCRIPTS + SHARED:
        assert "serviceWorker" not in script.read_text(encoding="utf-8"), script.name


def test_nothing_personal_is_kept_and_scripts_are_never_out_of_date(answers):
    for name in ("chat", "sign-in", "admin", "api"):
        assert answers[name][1]["cache-control"] == "no-store", name
    assert answers["script"][1]["cache-control"] == "no-cache"  # asks if it changed


def test_the_app_has_no_page_about_its_own_api():
    # FastAPI's own pages for this load their scripts from another site.
    for status, _, _ in get(
        ("/docs", ADMIN), ("/redoc", ADMIN), ("/openapi.json", None)
    ):
        assert status == 404


def test_no_other_page_may_be_shown_inside_ours(answers):
    # A frame needs a rule that allows it, and there is none: default-src 'none'.
    for name in ("chat", "admin"):
        policy = rules(answers[name][1])
        assert policy["default-src"] == ["'none'"]
        assert not {"frame-src", "child-src"} & set(policy), name
    for page in PAGES:
        assert "<iframe" not in page.read_text(encoding="utf-8"), page.name


def test_the_console_shows_each_role_what_it_can_use():
    (_, _, admin), (status, _, auditor) = get(("/admin", ADMIN), ("/admin", AUDITOR))
    assert status == 200
    tabs = [set(re.findall(r'data-tab="(\w+)"', page)) for page in (admin, auditor)]
    # Who answers for a subject, and what this app does itself, such as a
    # backup, is for administrators.
    assert tabs[0] - tabs[1] == {"backup", "experts", "voice"}
    assert {"changes", "settings", "workflows"} <= tabs[1]


def test_a_page_that_needs_a_person_leads_to_the_sign_in_and_back():
    ((status, headers, _),) = get(("/admin?tab=nodes", None))
    assert status == 303
    assert headers["location"] == "/auth/login?next=%2Fadmin%3Ftab%3Dnodes"


def test_names_are_put_into_the_pages_as_text():
    name = '"><script src=//x.example></script>'
    user = {**ADMIN, "name": name}
    for status, _, text in get(("/chat", user), ("/admin", user)):
        assert status == 200
        assert name not in text and html.escape(name, quote=False)[2:] in text


# ---------------------------------------------------------------------------
# How the pages are written
# ---------------------------------------------------------------------------
class _Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.inside, self.files, self.handlers = [], [], []
        self._open = None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name.startswith("on") or name == "style":
                self.handlers.append(f"<{tag} {name}={value!r}>")
            if name in ("src", "href") and tag in ("script", "link", "img"):
                self.files.append(value)
        self._open = tag if tag in ("script", "style") else None

    def handle_data(self, data):
        if self._open and data.strip():
            self.inside.append(f"<{self._open}> {data.strip()[:60]}")


def test_there_are_pages_and_scripts_to_check():
    assert [p.name for p in PAGES] == [
        "admin.html",
        "api-docs.html",
        "documents.html",
        "experts.html",
        "first.html",
        "index.html",
        "keys.html",
        "reading.html",
        "signin.html",
        "workflows.html",
        "workspaces.html",
    ]
    assert {"admin.js", "chat.js", "theme.js"} <= {p.name for p in SCRIPTS}


@pytest.mark.parametrize("path", PAGES, ids=lambda p: p.name)
def test_a_page_has_no_script_or_style_inside_it(path):
    page = _Page(path.read_text(encoding="utf-8"))
    assert page.inside == []
    assert page.handlers == []


@pytest.mark.parametrize("path", PAGES, ids=lambda p: p.name)
def test_a_page_only_asks_for_files_the_image_has(path):
    page = _Page(path.read_text(encoding="utf-8"))
    have = {f"/static/{p.name}" for p in [*SHARED, *(UI / "static").iterdir()]}
    # The organisation's own logo comes from the app (first.py), not a file.
    files = set(page.files) - {"{{ logo }}"}
    assert files and files <= have


@pytest.mark.parametrize("path", SCRIPTS + STYLES + SHARED, ids=lambda p: p.name)
def test_a_script_never_reads_text_as_html_and_names_no_other_site(path):
    text = path.read_text(encoding="utf-8")
    for bad in (
        r"\.(inner|outer)HTML",
        r"insertAdjacentHTML",
        r"document\.write",
        r"\beval\(",
        r"new Function",
        r"setHTMLUnsafe",
        r"createContextualFragment",
        r"@import",
        # An address of another site, with or without its scheme.
        r"https?://[\w-]+\.[a-z]{2,}",
        r"""["'`(]\s*//[\w-]+\.[a-z]{2,}""",
    ):
        assert not re.search(bad, text), f"{path.name}: {bad}"


def test_the_image_shares_files_with_the_launcher():
    # How a page is built, the formatter of the answers, the buttons of the
    # operational mode, which model answers, and the other settings.
    assert [p.name for p in SHARED] == [
        "dom.js",
        "markdown.js",
        "formulas.js",
        "formulas.css",
        "temml.js",
        "confirm-person.js",
        "confirm-person.css",
        "mode-switch.js",
        "mode-switch.css",
        "model-rule.js",
        "model-rule.css",
        "settings-list.js",
        "settings-list.css",
        "first-page.js",
        "first-page.css",
        "people-admin.js",
        "people-admin.css",
        "groups-admin.js",
        "workspaces-admin.js",
        "workspaces-admin.css",
        "keys-admin.js",
        "keys-admin.css",
        "hours-admin.js",
        "hours-admin.css",
        "fairness-admin.js",
        "fairness-admin.css",
        "connections-admin.js",
        "connections-admin.css",
        "my-changes.js",
        "mail-admin.js",
        "providers-admin.js",
        "cluster-admin.js",
        "models-admin.js",
        "speech-admin.js",
        "explain.js",
        "training-admin.js",
        "workflow-outline.js",
        "workflow-canvas.js",
        "workflow-step.js",
        "workflow-editor.js",
        "workflow-run.js",
        "workflows-admin.js",
        "workflow-canvas.css",
        "workflows-admin.css",
        "services-admin.js",
        "diagnosis-admin.js",
        "support-file-admin.js",
        "wireguard-admin.js",
        "backups-admin.js",
        "conversations-admin.js",
        "conversations-admin.css",
        "conversations-access.js",
        "nodes-admin.js",
        "nodes-admin.css",
        "model-catalog.json",
        "updates-admin.js",
        "updates-admin.css",
        "egress-view.js",
        "usage-view.js",
        "usage-view.css",
        "experts-admin.js",
        "experts-admin.css",
    ]
    dockerfile = (UI / "Dockerfile").read_text(encoding="utf-8")
    assert "\nCOPY deploy/docker/nettrades-ui/static/ ./static/\n" in dockerfile
    for path in SHARED:
        assert path.is_file()
        used = [
            p.name
            # A page loads scripts and styles; a script fetches data.
            for p in (SCRIPTS if path.suffix == ".json" else PAGES)
            if re.search(
                rf"""["']/static/{re.escape(path.name)}["']""",
                p.read_text(encoding="utf-8"),
            )
        ]
        assert used, path.name
        # Its own copy here would be a second one to keep up to date.
        assert not (UI / "static" / path.name).exists()
