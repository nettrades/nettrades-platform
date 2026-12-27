"""#622: the page /reading passes on its own requests only, as the person."""

from __future__ import annotations

import pytest

from test_ui_experts import run, step

ACCESS = "conversation-access/acs_" + "3" * 26
ONE = f"{ACCESS}/conversations/prn_{'1' * 26}/cnv_{'2' * 26}"


def test_the_page_and_its_requests_go_as_the_person():
    paths = [
        "conversation-access/mine",
        f"{ACCESS}/conversations?before=x",
        f"{ONE}?before=9",
        f"{ACCESS}/download",
    ]
    out, asked = run(*(step("GET", f"/ui/reading/{p}") for p in paths))
    assert [s for s, _, _ in out] == [200] * len(paths)
    assert [u for _, u, _, _ in asked] == [
        f"http://coordinator:8000/{p}" for p in paths
    ]
    assert {h["authorization"] for _, _, h, _ in asked} == {"Bearer token-of-prn_mia"}
    (page,), asked = run(step("GET", "/reading"))
    assert page[0] == 200 and "/static/reading.js" in page[2] and asked == []


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "conversation-access"),
        ("POST", "conversation-access"),
        ("DELETE", ACCESS),
        ("GET", "conversations"),
        ("GET", f"{ACCESS}/download/../../../identity/people"),
    ],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"/ui/reading/{path}", "{}"))
    assert out[0] in (404, 405) and asked == []


def test_without_a_sign_in_nothing_is_asked():
    out, asked = run(
        step("GET", "/reading", user=None),
        step("GET", "/ui/reading/conversation-access/mine", user=None),
    )
    assert all(s in (302, 303, 307, 401) for s, _, _ in out) and asked == []
