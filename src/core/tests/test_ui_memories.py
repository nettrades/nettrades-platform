"""The web chat's way to what the assistant remembers about a person (#282)."""

import pytest

from test_ui_experts import REPO, UI, run, step

ONE = "mem_" + "0" * 26
HERE = "/ui/conversations/memories"


def test_the_page_reaches_the_persons_own_memory():
    requests = [
        ("GET", ""),
        ("GET", "/download"),
        ("PUT", "/choice"),
        ("POST", ""),
        ("POST", "/upload"),
        ("PUT", f"/{ONE}"),
        ("DELETE", f"/{ONE}"),
        ("DELETE", "?all=true"),
    ]
    out, asked = run(*(step(m, f"{HERE}{p}") for m, p in requests))
    assert [s for s, _, _ in out] == [200] * len(requests)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/memories{p}") for m, p in requests
    ]
    assert {h["authorization"] for _, _, h, _ in asked} == {"Bearer token-of-prn_mia"}


@pytest.mark.parametrize(
    "method, path",
    [("GET", f"/{ONE}"), ("PATCH", f"/{ONE}"), ("POST", "/choice"), ("PUT", "/x")],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"{HERE}{path}"))
    assert out[0] in (404, 405) and asked == []
