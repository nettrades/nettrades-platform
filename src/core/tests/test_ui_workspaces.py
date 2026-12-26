"""#272: the page /workspaces passes on its own requests only, as the person."""

from __future__ import annotations

import json

import pytest

from test_ui_experts import MIA, run, step

WS, PERSON = "wsp_" + "7" * 26, "prn_" + "2" * 26


def test_the_page_and_its_requests_go_as_the_person():
    requests = [
        ("GET", "workspaces?q=res"),
        ("GET", f"workspaces/{WS}/members"),
        ("GET", f"workspaces/{WS}/candidates?q=mi"),
        ("PUT", f"workspaces/{WS}/members/{PERSON}"),
        ("DELETE", f"workspaces/{WS}/members/{PERSON}"),
    ]
    out, asked = run(*(step(m, f"/ui/workspaces/{p}", "{}") for m, p in requests))
    assert [s for s, _, _ in out] == [200] * len(requests)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/{p}") for m, p in requests
    ]
    assert {h["authorization"] for _, _, h, _ in asked} == {"Bearer token-of-prn_mia"}
    (page,), asked = run(step("GET", "/workspaces"))
    assert page[0] == 200 and "workspaces-admin.js" in page[2] and asked == []


@pytest.mark.parametrize(
    "method, path",
    [
        ("POST", "workspaces"),
        ("PUT", f"workspaces/{WS}"),
        ("GET", "identity/people"),
        ("GET", f"workspaces/{WS}/members/../../../jobs"),
    ],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"/ui/workspaces/{path}"))
    assert out[0] in (404, 405) and asked == []


def test_without_a_sign_in_nothing_is_asked():
    out, asked = run(
        step("GET", "/workspaces", user=None),
        step("GET", "/ui/workspaces/workspaces", user=None),
    )
    assert all(s in (302, 303, 307, 401) for s, _, _ in out), json.dumps(out)[:500]
    assert asked == [] and MIA
