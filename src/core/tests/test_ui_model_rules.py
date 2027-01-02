"""#445: the admin console decides which model answers.

The page shows the Launcher's panel (launcher/model-rule.js, opened in a
browser by launcher/test-e2e/model-rule.js and web-pages.js). The panel asks
the Coordinator itself, and the app behind the page passes its requests on.
Checked here is that the app

  - passes on the requests of a short list, as the person who is signed in,
    with their own access token, and nothing else;
  - hands back the Coordinator's answer as it is, also when it refuses, but
    says nothing about the address when there is none;
  - has the same list as the Launcher (launcher/coordinator-api.js).
"""

import json
import re

import pytest

from conftest import REPO
from test_ui_operational_mode import ADA, MEMBER, TOKEN, run

API = "/admin/api/coordinator"
WORKSPACE = "wsp_01JZZZZZZZZZZZZZZZZZZZZZZZ"
RULE = {"choice": "fixed", "models": ["acme-assistant@v3"]}


def test_the_panels_requests_reach_the_coordinator_as_the_person():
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
        [m, f"http://coordinator:8000{p}", TOKEN, None, body] for m, p, body in sent
    ]


def test_nobody_else_can():
    steps = [
        (who, method, RULE, (200, {}), f"{API}/{path}")
        for who in (None, MEMBER)
        for method, path in (
            ("GET", "model-rules"),
            ("PUT", "model-rules/organisation"),
        )
    ]
    out, asked = run(*steps)
    assert [status for status, _ in out] == [401, 401, 403, 403]
    assert asked == []


def test_tokens_for_computers_only_on_the_web_page():
    # The Launcher makes them in its main process, so that they stay out of its
    # page (launcher/enrolment-tokens.js).
    sent = [
        ("GET", "/nodes/enrolment-tokens", None),
        ("POST", "/nodes/enrolment-tokens", {"role": "rpc_worker"}),
        ("POST", "/nodes/enrolment-tokens/12/revoke", None),
    ]
    out, asked = run(*((ADA, m, body, (200, {}), API + p) for m, p, body in sent))
    assert [status for status, _ in out] == [200] * 3 and len(asked) == 3
    others = ["nodes/enrol", "nodes/enrolment-tokens/x/revoke", "nodes/abc/revoke"]
    out, asked = run(*((ADA, "POST", {}, (200, {}), f"{API}/{p}") for p in others))
    assert [status for status, _ in out] == [404] * 3 and asked == []
    launcher = (REPO / "launcher/coordinator-api.js").read_text(encoding="utf-8")
    assert "nodes/enrolment-tokens" not in launcher


def test_nothing_else_is_passed_on():
    others = [
        ("DELETE", "application-keys"),
        ("DELETE", "model-rules"),
        ("DELETE", "router-policy"),
        ("GET", "inference/route-preview"),
        ("PUT", "model-rules/everyone"),
        ("PUT", f"model-rules/{WORKSPACE.lower()}"),
        ("PUT", "model-rules/organisation/"),
        ("POST", "rpc-clusters/1/start"),
        ("DELETE", "rpc-clusters/one"),
        ("POST", "nodes"),
        ("GET", "model-rules/../jobs/x"),
        ("GET", "model-rules/%2e%2e/jobs/x"),
        ("GET", "model-rules%2f..%2fjobs/x"),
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
    assert out[0] == [401, {"detail": "Please sign in again"}]
    assert out[1] == [403, {"detail": "Your role does not allow this"}]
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
        for name in ("SCOPE", "FIELD", "PERSON"):
            have = re.search(rf'^_{name} = r"(.+)"$', (REPO / app).read_text(), re.M)
            same = re.search(
                rf"^const {name} = '(.+)';$", (REPO / launcher).read_text(), re.M
            )
            assert have and same and have[1] == same[1], name
        return
    ours = _list(app, "PASSED_ON = [", r'\("(\w+)", rf?"([^"]+)"\)')
    theirs = _list(
        launcher, "PASSED_ON = Object.freeze([", r"""\['(\w+)', ['`]([^'`]+)['`]\]"""
    )
    assert len(ours) >= 7
    assert [(m, re.sub(r"\{_([A-Z]+)\}", r"${\1}", p)) for m, p in ours] == theirs


def test_every_request_of_the_training_page_is_passed_on():
    """A new route of routes/training.py does nothing on a screen before it is in
    both lists, and the screens' own tests have a stand-in for the Coordinator."""
    routes = (REPO / "src/core/routes/training.py").read_text(encoding="utf-8")
    found = re.findall(r'@router\.(\w+)\(\s*"([^"]*)"', routes)
    lists = ("deploy/docker/nettrades-ui/app/admin.py", "launcher/coordinator-api.js")
    assert len(found) >= 7
    examples = {"{key}": "trx_0123456789abcdef", "{name}": "our-answers.2"}
    for file in lists:
        text = (REPO / file).read_text(encoding="utf-8")
        allowed = re.findall(r"\W(\w+)\W, r?\W(training[^'\"]*)['\"]", text)
        for method, path in found:
            for part, value in examples.items():
                path = path.replace(part, value)
            assert any(
                method.upper() == m and re.fullmatch(p, f"training{path}")
                for m, p in allowed
            ), f"{method.upper()} /training{path} isn't in {file}"
