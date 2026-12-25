"""#445: the admin console decides which model answers.

The page shows the Launcher's panel (launcher/model-rule.js, opened in a
browser by launcher/test-e2e/model-rule.js and web-pages.js). The panel asks
the Coordinator itself, and the app behind the page passes its requests on.
Checked here is that the app

  - passes on the requests of a short list, for a signed-in administrator,
    with the service key and the administrator's name, and nothing else;
  - hands back the Coordinator's answer as it is, also when it refuses, but
    says nothing about the address or the key when there is none;
  - has the same list as the Launcher (launcher/coordinator-api.js).
"""

import json
import re

import pytest

from conftest import REPO
from test_ui_operational_mode import ADA, KEY, run

API = "/admin/api/coordinator"
WORKSPACE = "wsp_01JZZZZZZZZZZZZZZZZZZZZZZZ"
RULE = {"choice": "fixed", "models": ["acme-assistant@v3"]}


def test_the_panels_requests_reach_the_coordinator_with_the_administrators_name():
    sent = [
        ("GET", "/recovery-kit", None),
        ("GET", "/audit?limit=50&domain=job", None),
        ("GET", "/settings", None),
        ("PUT", "/settings/retention.requests_days", {"value": 90}),
        ("GET", "/jobs", None),
        ("PUT", "/jobs/jobs.prune", {"enabled": True, "every_seconds": None}),
        ("POST", "/jobs/jobs.prune/run", None),
        ("GET", "/model-rules", None),
        ("GET", "/model-rules/changes?limit=20", None),
        ("PUT", "/model-rules/organisation?version=3", RULE),
        ("PUT", f"/model-rules/{WORKSPACE}?version=4&even_if_not_served=true", RULE),
        ("DELETE", f"/model-rules/{WORKSPACE}?version=5", None),
        ("GET", "/router-policy", None),
        ("PUT", "/router-policy", {"auto_models": []}),
        ("GET", "/inference/engines", None),
        ("POST", "/inference/route-preview", {"model": None}),
    ]
    answer = {"version": 6}
    out, asked = run(*((ADA, m, body, (200, answer), API + p) for m, p, body in sent))
    assert out == [[200, answer]] * len(sent)
    assert asked == [
        [m, f"http://coordinator:8000{p}", KEY, "ada", body] for m, p, body in sent
    ]


def test_nobody_else_can():
    steps = [
        (who, method, RULE, (200, {}), f"{API}/{path}")
        for who in (None, {**ADA, "is_admin": False})
        for method, path in (
            ("GET", "model-rules"),
            ("PUT", "model-rules/organisation"),
        )
    ]
    out, asked = run(*steps)
    assert [status for status, _ in out] == [401, 401, 403, 403]
    assert asked == []


def test_nothing_else_is_passed_on():
    others = [
        ("GET", "application-keys"),
        ("DELETE", "model-rules"),
        ("DELETE", "router-policy"),
        ("GET", "inference/route-preview"),
        ("PUT", "model-rules/everyone"),
        ("PUT", f"model-rules/{WORKSPACE.lower()}"),
        ("PUT", "model-rules/organisation/"),
        ("GET", "model-rules/../application-keys"),
        ("GET", "model-rules/%2e%2e/application-keys"),
        ("GET", "model-rules%2f..%2fapplication-keys"),
        ("GET", "model-rules%3fx=1"),
        ("GET", "model-rules%0a/changes"),
        ("GET", "/coordinator:8000/model-rules"),
    ]
    out, asked = run(*((ADA, m, None, (200, {}), f"{API}/{p}") for m, p in others))
    assert asked == []
    assert {status for status, _ in out} == {404}, list(zip(others, out))


def test_the_coordinators_reasons_reach_the_page():
    idle = {"detail": {"code": "not_served", "error": "nothing serves x now"}}
    wrong = {"detail": [{"msg": "Input should be 'any', 'listed', 'fixed' or 'auto'"}]}
    down = {"detail": {"error": "the rule was not saved"}}
    path = f"{API}/model-rules/organisation"
    out, _ = run(
        *((ADA, "PUT", RULE, a, path) for a in ((409, idle), (422, wrong), (503, down)))
    )
    assert out == [[409, idle], [422, wrong], [503, down]]


def test_what_is_between_the_app_and_the_coordinator_stays_there():
    path = f"{API}/model-rules"
    out, _ = run(
        (ADA, "GET", None, (401, {"detail": "Unauthorized"}), path),
        (ADA, "GET", None, (403, {"detail": "x"}), path),
        (ADA, "GET", None, None, path),
    )
    # A 401 would say that the administrator isn't signed in.
    assert out[0] == [502, {"detail": "The Coordinator answered HTTP 401."}]
    assert out[1] == [502, {"detail": "The Coordinator answered HTTP 403."}]
    status, body = out[2]
    assert status == 502 and "10.9.8.7" not in json.dumps(body)
    assert "nettrades-ui log" in body["detail"]


def _list(path, start, one):
    text = (REPO / path).read_text(encoding="utf-8")
    inside = text[text.index(start) :].split("\n]", 1)[0]
    return re.findall(one, inside)


@pytest.mark.parametrize("what", ["requests", "scope"])
def test_the_launcher_passes_on_the_same_requests(what):
    app, launcher = (
        "deploy/docker/nettrades-ui/app/admin.py",
        "launcher/coordinator-api.js",
    )
    if what == "scope":
        have = re.search(r'^_SCOPE = r"(.+)"$', (REPO / app).read_text(), re.M)
        same = re.search(
            r"^const SCOPE = '(.+)';$", (REPO / launcher).read_text(), re.M
        )
        assert have and same and have[1] == same[1]
        return
    ours = _list(app, "PASSED_ON = [", r'\("(\w+)", rf?"([^"]+)"\)')
    theirs = _list(
        launcher, "PASSED_ON = Object.freeze([", r"""\['(\w+)', ['`]([^'`]+)['`]\]"""
    )
    assert len(ours) >= 7
    assert [(m, p.replace("{_SCOPE}", "${SCOPE}")) for m, p in ours] == theirs
