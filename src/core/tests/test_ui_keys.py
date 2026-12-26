"""#272: the page /keys passes on its own requests only, as the person."""

from __future__ import annotations

import json

import pytest

from test_ui_experts import run, step

KEY = "key_" + "3" * 26


def test_the_page_and_its_requests_go_as_the_person():
    requests = [
        ("GET", "identity/me"),
        ("GET", "application-keys?mine=true&q=lap"),
        ("POST", "application-keys"),
        ("POST", f"application-keys/{KEY}/revoke"),
    ]
    out, asked = run(*(step(m, f"/ui/keys/{p}", "{}") for m, p in requests))
    assert [s for s, _, _ in out] == [200] * len(requests)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/{p}") for m, p in requests
    ]
    assert {h["authorization"] for _, _, h, _ in asked} == {"Bearer token-of-prn_mia"}
    (page,), asked = run(step("GET", "/keys"))
    assert page[0] == 200 and "keys-admin.js" in page[2] and asked == []


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "identity/service-accounts"),
        ("POST", "identity/service-accounts"),
        ("GET", "identity/people"),
        ("POST", "application-keys/x/revoke"),
        ("POST", f"application-keys/{KEY}/revoke/../../../jobs"),
    ],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"/ui/keys/{path}", "{}"))
    assert out[0] in (404, 405) and asked == []


def test_without_a_sign_in_nothing_is_asked():
    out, asked = run(
        step("GET", "/keys", user=None),
        step("GET", "/ui/keys/application-keys", user=None),
    )
    assert all(s in (302, 303, 307, 401) for s, _, _ in out), json.dumps(out)[:500]
    assert asked == []
