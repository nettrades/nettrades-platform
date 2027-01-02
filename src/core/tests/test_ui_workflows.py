"""#977: the page /workflows passes on its own requests only, as the person, in
the workspace that the page names. The Launcher passes on the same ones."""

from __future__ import annotations

import json
import re

import pytest

from conftest import REPO
from test_ui_experts import run, step

ONE = "ast_" + "3" * 26
RUN = "wfr_" + "4" * 26
HERE = "wsp_" + "5" * 26
REQUESTS = [
    ("GET", "identity/me"),
    ("GET", "v1/models"),
    ("GET", "studio/assistants"),
    ("DELETE", f"studio/assistants/{ONE}"),
    ("PUT", f"studio/assistants/{ONE}/sharing"),
    ("GET", f"studio/assistants/{ONE}/versions"),
    ("GET", "studio/workflows/steps"),
    ("POST", "studio/workflows/check"),
    ("GET", f"studio/workflows?before={ONE}"),
    ("POST", "studio/workflows"),
    ("GET", f"studio/workflows/{ONE}?version=3"),
    ("PUT", f"studio/workflows/{ONE}"),
    ("POST", f"studio/workflows/{ONE}/publish"),
    ("POST", f"studio/workflows/{ONE}/runs"),
    ("GET", "studio/workflow-runs?limit=20"),
    ("GET", f"studio/workflow-runs/{RUN}"),
    ("POST", f"studio/workflow-runs/{RUN}/stop"),
]


def test_the_page_and_its_requests_go_as_the_person():
    out, asked = run(*(step(m, f"/ui/workflows/{p}", "{}") for m, p in REQUESTS))
    assert [s for s, _, _ in out] == [200] * len(REQUESTS)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/{p}") for m, p in REQUESTS
    ]
    assert {h["authorization"] for _, _, h, _ in asked} == {"Bearer token-of-prn_mia"}
    (page,), asked = run(step("GET", "/workflows"))
    assert page[0] == 200 and "workflows-admin.js" in page[2] and asked == []


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "identity/people"),
        ("POST", "studio/assistants"),
        ("PUT", f"studio/assistants/{ONE}/offer"),
        ("DELETE", f"studio/workflows/{ONE}"),
        ("POST", f"studio/workflows/{ONE}/runs/../../../../jobs"),
        ("GET", "studio/workflow-runs/all"),
    ],
)
def test_nothing_else_is_passed_on(method, path):
    (out,), asked = run(step(method, f"/ui/workflows/{path}", "{}"))
    assert out[0] in (404, 405) and asked == []


def test_without_a_sign_in_nothing_is_asked():
    out, asked = run(
        step("GET", "/workflows", user=None),
        step("GET", "/ui/workflows/studio/workflows", user=None),
    )
    assert all(s in (302, 303, 307, 401) for s, _, _ in out), json.dumps(out)[:500]
    assert asked == []


def test_the_launcher_passes_on_the_same_requests():
    """Two lists in two languages. Here each request goes through both."""
    text = (REPO / "launcher" / "coordinator-api.js").read_text(encoding="utf-8")
    own = text.split("const OWN = Object.freeze([")[1].split("]);")[0]
    names = dict(re.findall(r"const (\w+) = '([^']+)';", text))
    there = [
        (m, re.sub(r"\$\{(\w+)\}", lambda n: names[n[1]], p))
        for m, p in re.findall(r"""\['(\w+)', ['`]([^'`]+)['`]\]""", own)
    ]
    for method, path in REQUESTS:
        bare = path.split("?")[0]
        assert any(m == method and re.fullmatch(p, bare) for m, p in there), path
    ours = (REPO / "deploy/docker/nettrades-ui/app/workflows.py").read_text()
    ours = ours.split("PASSED_ON = [")[1].split("\n]")[0]
    assert ours.count("studio/") == sum(p.startswith("studio/") for _, p in there)
