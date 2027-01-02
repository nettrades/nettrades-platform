"""#238: the web app between a person and the Coordinator's /reviews.

It passes on the requests of a short list as the person who is signed in, with
their own access token, never with the service key. The pages themselves are
opened by launcher/test-e2e/web-experts.js.
"""

import json
import subprocess
import sys
import tempfile
import textwrap

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
KEY = "a-service-key-0123456789"
ITEM = "rev_01JZZZZZZZZZZZZZZZZZZZZZZZ"
MIA = {"id": "prn_mia", "name": "Mia", "roles": ["member"], "is_admin": False}

_DRIVER = textwrap.dedent("""
    import json, sys
    sys.path[:0] = [{ui!r}, {tests!r}]
    import httpx
    from fastapi.testclient import TestClient
    import app.main as m
    from app import coordinator
    from ui_session import cookie

    real = httpx.AsyncClient
    asked, out = [], []
    for user, method, path, body, more, answer in json.loads(sys.stdin.read()):
        def reply(request):
            asked.append([request.method, str(request.url), dict(request.headers),
                          request.content.decode()])
            if answer is None:
                raise httpx.ConnectError("no route to 10.9.8.7")
            return httpx.Response(answer[0], json=answer[1], headers=dict(answer[2:]))
        there = httpx.MockTransport(reply)
        coordinator.client = real(transport=there)
        # admin.py makes a client for each request.
        httpx.AsyncClient = lambda **more: real(**{{**more, "transport": there}})
        c = TestClient(m.app, raise_server_exceptions=False, follow_redirects=False)
        headers = dict(more)
        if user:
            headers["Cookie"] = cookie(m, user)
        r = c.request(method, path, content=body, headers=headers)
        out.append([r.status_code, dict(r.headers), r.text])
    print("RESULT" + json.dumps([out, asked]))
""")


def run(*steps):
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            _DRIVER.format(ui=str(UI), tests=str(REPO / "src" / "core" / "tests")),
        ],
        input=json.dumps(steps),
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": tempfile.gettempdir(),
            "SESSION_SECRET": "s" * 40,
            "AUTH_ENABLED": "true",
            "LANGGRAPH_URL": "http://coordinator:8000",
            "LANGGRAPH_API_KEY": KEY,
        },
        capture_output=True,
        text=True,
        timeout=60,
        cwd=tempfile.gettempdir(),
    )
    line = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    assert line, r.stdout + r.stderr
    return json.loads(line[0][6:])


def step(method, path, body="", user=MIA, more=(), answer=(200, {"ok": 1})):
    return user, method, path, body, dict(more), answer


def test_a_request_reaches_the_coordinator_as_the_person():
    requests = [
        ("GET", "identity/me"),
        ("GET", "review-fields"),
        ("GET", "reviews?list=assigned&limit=20&after=x"),
        ("POST", "reviews"),
        ("GET", "reviews/me"),
        ("PUT", "reviews/me"),
        ("GET", "reviews/comparisons"),
        ("POST", f"reviews/comparisons/our-answers-1/{ITEM}"),
        ("GET", f"reviews/{ITEM}"),
        ("DELETE", f"reviews/{ITEM}"),
        ("PUT", f"reviews/{ITEM}/training"),
        ("PUT", f"reviews/{ITEM}/sharing"),
        ("POST", "knowledge/search"),
        ("PUT", f"ratings/answers/req_{'a' * 32}"),
        ("PUT", f"ratings/reviews/{ITEM}"),
        ("GET", "ratings/session"),
        ("PUT", "ratings/session"),
        ("POST", "ratings/session/ask"),
        ("POST", "ratings/sessions"),
        *(
            ("POST", f"reviews/{ITEM}/{what}")
            for what in ("claim", "answer", "pass", "withdraw")
        ),
    ]
    out, asked = run(
        *(
            step(m, f"/ui/experts/{p}", '{"a":1}', more={"X-API-Key": "mine"})
            for m, p in requests
        )
    )
    assert [(s, json.loads(t)) for s, _, t in out] == [(200, {"ok": 1})] * len(out)
    assert [(m, u) for m, u, _, _ in asked] == [
        (m, f"http://coordinator:8000/{p}") for m, p in requests
    ]
    for _, _, headers, body in asked:
        assert headers["authorization"] == "Bearer token-of-prn_mia"
        assert "x-api-key" not in headers and "cookie" not in headers
        assert "x-nettrades-workspace" not in headers
        assert body == '{"a":1}'


def test_the_workspace_and_a_refusal_go_through():
    out, asked = run(
        step(
            "POST",
            "/ui/experts/reviews",
            "{}",
            more={"X-NETTRADES-Workspace": "wsp_a"},
            answer=(409, {"detail": "you have 50 questions"}),
        ),
        step("GET", "/ui/experts/reviews", answer=(401, {"detail": "Unauthorized"})),
        step("GET", "/ui/experts/reviews", answer=None),
    )
    assert asked[0][2]["x-nettrades-workspace"] == "wsp_a"
    assert out[0][0] == 409 and "50 questions" in out[0][2]
    assert out[1][0] == 401  # the page says: sign in again
    assert out[2][0] == 502 and "10.9.8.7" not in out[2][2]


def test_nothing_else_is_passed_on():
    others = [
        ("GET", "application-keys"),
        ("POST", "review-fields"),
        ("GET", "review-fields/overview"),
        ("GET", "identity/people"),
        ("DELETE", "reviews"),
        ("GET", f"reviews/comparisons/our-answers-1/{ITEM}"),
        ("POST", f"reviews/comparisons/../{ITEM}"),
        ("POST", f"reviews/{ITEM}/delete"),
        ("GET", f"reviews/{ITEM}/../../application-keys"),
        ("GET", f"reviews/{ITEM}%2f..%2f..%2fapplication-keys"),
        ("GET", f"reviews/{ITEM}%0a"),
        ("GET", "/coordinator:8000/reviews"),
    ]
    out, asked = run(*(step(m, f"/ui/experts/{p}") for m, p in others))
    assert asked == []
    assert {s for s, _, _ in out} == {404}
    out, asked = run(step("POST", "/ui/experts/reviews", "x" * (2 * 1024 * 1024 + 1)))
    assert out[0][0] == 413 and asked == []


def test_only_for_somebody_who_is_signed_in():
    out, asked = run(
        step("GET", "/ui/experts/reviews", user=None),
        step("GET", "/experts", user=None, more={"Accept": "text/html"}),
        step("GET", "/experts"),
    )
    assert asked == []
    assert out[0][0] == 401
    assert out[1][0] == 303
    assert out[1][1]["location"] == "/auth/login?next=%2Fexperts"
    assert out[2][0] == 200 and "Mia" in out[2][2]


def test_the_chat_asks_as_the_person_in_their_workspace():
    question = '{"messages": [{"role": "user", "content": "Hello"}]}'
    agents = question.replace("{", '{"agents": true, ', 1)
    more = {"X-NETTRADES-Workspace": "wsp_a", "Content-Type": "application/json"}
    refused = {"detail": "not a member of the workspace"}
    out, asked = run(
        step("GET", "/ui/models", more=more),
        step("POST", "/ui/chat", question, more=more),
        step("POST", "/ui/chat", agents, more=more, answer=(403, refused)),
        step("POST", "/ui/chat", question, more=more, answer=(401, {"detail": "x"})),
        step("POST", "/ui/chat", agents, more=more, answer=(401, {"detail": "x"})),
    )
    assert [u.removeprefix("http://coordinator:8000") for _, u, _, _ in asked] == [
        "/v1/models",
        "/v1/chat/completions",
        "/runs",
        "/v1/chat/completions",
        "/runs",
    ]
    for _, _, headers, _ in asked:
        assert headers["authorization"] == "Bearer token-of-prn_mia"
        assert headers["x-nettrades-workspace"] == "wsp_a"
        assert "x-api-key" not in headers
    assert [s for s, _, _ in out] == [200, 200, 200, 401, 200]
    assert "not a member of the workspace" in out[2][2]
    assert "not signed in any more" in out[4][2]
