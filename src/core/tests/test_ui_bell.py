"""#272: the bell on every page asks for the person's own notifications only.

What it shows, and that it says when nobody uses the page, is tested in a
browser (launcher/test-e2e/web-bell.js). That a page left open keeps nobody
signed in is in test_ui_sign_in.py.
"""

from __future__ import annotations

import re

import pytest

from test_ui_experts import REPO, UI, run, step

ONE = "ntf_" + "4" * 26


def test_its_requests_go_as_the_person():
    requests = [
        ("GET", "?limit=30"),
        ("GET", "/unread"),
        ("POST", f"/{ONE}/read"),
        ("POST", "/read-all"),
    ]
    out, asked = run(*(step(m, f"/ui/notifications{p}") for m, p in requests))
    assert [s for s, _, _ in out] == [200] * len(requests)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/notifications{p}") for m, p in requests
    ]
    assert {h["authorization"] for _, _, h, _ in asked} == {"Bearer token-of-prn_mia"}


@pytest.mark.parametrize(
    "method, path",
    [("POST", "/unread"), ("GET", f"/{ONE}/read"), ("GET", "/x"), ("POST", "/../jobs")],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"/ui/notifications{path}"))
    assert out[0] in (404, 405) and asked == []


def test_every_page_of_somebody_who_is_signed_in_has_it():
    for name in (
        "admin",
        "documents",
        "experts",
        "index",
        "keys",
        "reading",
        "workspaces",
    ):
        page = (UI / "templates" / f"{name}.html").read_text(encoding="utf-8")
        assert 'id="bell"' in page and '"/static/bell.js"' in page, name
    (out, nobody), _ = run(step("GET", "/chat"), step("GET", "/chat", user=None))
    assert 'id="bell"' in out[2] and 'id="bell"' not in nobody[2]


def test_every_notification_leads_to_a_page_that_is_there():
    """A link names a page, and a tab of the admin console that exists."""
    admin = (UI / "templates" / "admin.html").read_text(encoding="utf-8")
    tabs = set(re.findall(r'data-tab="(\w+)"', admin))
    found = []
    for path in (REPO / "src" / "core").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "tests" in path.parts or "notify(" not in text:
            continue
        found += re.findall(r"""(?:link=|LINK = |else )"(/[^"]*)\"""", text)
    assert len(found) >= 9, found
    for link in found:
        page, _, tab = link.partition("?tab=")
        assert (page, bool(tab)) in {
            ("/admin", True),
            ("/experts", False),
            ("/keys", False),
            ("/reading", False),
            ("/documents", False),
        }
        assert not tab or tab in tabs, link
