"""#449: the web chat asks the Coordinator, never an engine.

So the administrator's rule for the models, the operational mode, the AI
Router and the records count for a person in the browser as they do for an
application. Checked here is the app behind the page
(deploy/docker/nettrades-ui): what it asks the Coordinator, and what the
browser gets. launcher/test-e2e/web-chat.js opens the page itself.

main.py runs in a subprocess because the UI's package is also called ``app``
(so is src/core/app.py) and the two cannot share sys.modules.
"""

import json
import subprocess
import sys
import tempfile
import textwrap

import pytest
import yaml

from conftest import REPO

UI = REPO / "deploy" / "docker" / "nettrades-ui"
KEY = "a-service-key-0123456789"
HERE, AWAY = "127.0.0.1", "203.0.113.9"
QUESTION = {"messages": [{"role": "user", "content": "Hello"}]}
ANSWER = (
    b": waiting for the model\n\n"
    b'data: {"model":"acme-assistant@v3","choices":[{"delta":{"content":"Hi"}}]}\n\n'
    b"data: [DONE]\n\n"
)

# The Coordinator is a stand-in that records what it was asked. Each step is
# (the browser's address, method, path, body, the Coordinator's answer): status,
# headers and text, or null when it can't be reached.
_DRIVER = textwrap.dedent("""
    import asyncio, json, sys
    sys.path.insert(0, {ui!r})
    import httpx
    from fastapi.testclient import TestClient
    import app.main as m
    from app import coordinator

    asked = []
    answer = None

    def reply(request):
        asked.append([request.method, str(request.url), dict(request.headers),
                      json.loads(request.content or b"null")])
        if answer is None:
            raise httpx.ConnectError("no route to 10.9.8.7")
        status, headers, text = answer
        return httpx.Response(status, headers=headers, content=text.encode())

    def stand_in(reply):
        coordinator.client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
""")

_STEPS = _DRIVER + textwrap.dedent("""
    stand_in(reply)
    out = []
    for address, method, path, body, answer in json.loads(sys.argv[1]):
        c = TestClient(m.app, client=(address, 5000), raise_server_exceptions=False)
        r = c.request(method, path, json=body)
        out.append([r.status_code, dict(r.headers), r.text])
    print("RESULT" + json.dumps([out, asked]))
""")

# A browser that goes away while nothing, or only a part, was written.
_LEAVING = _DRIVER + textwrap.dedent("""
    class Endless(httpx.AsyncByteStream):
        def __init__(self, pieces):
            self.pieces, self.closed = pieces, 0
        async def __aiter__(self):
            for piece in self.pieces:
                yield piece
            await asyncio.Event().wait()
        async def aclose(self):
            self.closed += 1

    async def leave(pieces):
        stream = Endless(pieces)
        stand_in(lambda request: httpx.Response(200, stream=stream))
        body = json.dumps({question!r}).encode()
        came = [dict(type="http.request", body=body, more_body=False)]
        got, gone = [], asyncio.Event()
        async def receive():
            if came:
                return came.pop()
            await gone.wait()
            return dict(type="http.disconnect")
        async def send(message):
            got.append(message.get("body"))
            if len(got) == 1 + len(pieces):  # the headers and the pieces
                gone.set()
        scope = dict(type="http", asgi=dict(version="3.0", spec_version="2.3"),
                     http_version="1.1", method="POST", scheme="http", path="/ui/chat",
                     raw_path=b"/ui/chat", query_string=b"", root_path="",
                     headers=[(b"content-type", b"application/json")],
                     client=("127.0.0.1", 5000), server=("127.0.0.1", 8000))
        async with asyncio.timeout(20):
            await m.app(scope, receive, send)
        return [b.decode() for b in got if b], stream.closed

    async def both():
        return [await leave([]), await leave([b"data: 1\\n\\n"])]
    print("RESULT" + json.dumps(asyncio.run(both())))
""")


def drive(driver, *steps):
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            driver.format(ui=str(UI), question=QUESTION),
            json.dumps(steps),
        ],
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": tempfile.gettempdir(),
            "SESSION_SECRET": "s" * 40,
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


def run(*steps):
    """What the browser got, and what the Coordinator was asked."""
    return drive(_STEPS, *steps)


def ask(body, answer=(200, {}, "data: [DONE]\n\n"), address=HERE):
    return (address, "POST", "/ui/chat", body, answer)


def test_a_question_goes_to_the_coordinator_and_its_answer_comes_back():
    headers = {
        "Content-Type": "text/event-stream; charset=utf-8",
        "X-Request-Id": "req_1",
        "Server-Timing": "route;dur=0.34",
        "Set-Cookie": "a=b",
        "Server": "uvicorn",
    }
    out, asked = run(ask(QUESTION, (200, headers, ANSWER.decode())))
    ((status, got, text),) = out
    assert status == 200 and text == ANSWER.decode()
    assert got["content-type"] == "text/event-stream; charset=utf-8"
    assert (got["x-request-id"], got["server-timing"]) == ("req_1", "route;dur=0.34")
    assert "set-cookie" not in got and "server" not in got
    assert got["cache-control"] == "no-store" and got["x-frame-options"] == "DENY"

    ((method, url, sent, body),) = asked
    assert (method, url) == ("POST", "http://coordinator:8000/v1/chat/completions")
    assert sent["x-api-key"] == KEY
    # No model was chosen, so the administrator's rule decides. How the answer
    # is written is the rule's or the model's decision too.
    assert body == {
        "messages": QUESTION["messages"],
        "stream": True,
        "stream_options": {"include_usage": True},
    }


def test_the_chosen_model_the_instructions_and_a_picture_are_sent_too():
    picture = {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}
    parts = [{"type": "text", "text": "What is this?"}, picture]
    question = {
        "messages": [{"role": "user", "content": parts}],
        "model": "acme-assistant@v3",
        "system_prompt": "Be brief.",
    }
    _, asked = run(ask(question))
    body = asked[0][3]
    assert body["model"] == "acme-assistant@v3"
    assert body["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": parts},
    ]


def test_what_goes_wrong_is_said_in_a_sentence():
    refusal = {
        "error": {
            "message": "Your organisation answers every request with the model 'a'.",
            "code": "model_not_allowed",
        }
    }
    kind = {"Content-Type": "application/json"}
    out, _ = run(
        ask(QUESTION, (403, kind, json.dumps(refusal))),
        ask(QUESTION, (503, {**kind, "Retry-After": "30"}, json.dumps(refusal))),
        # The service key is this app's matter: the person is logged in.
        ask(QUESTION, (401, kind, '{"detail": "Unauthorized"}')),
        ask(QUESTION, None),
    )
    refused, busy, wrong_key, away = [
        (status, json.loads(text)) for status, _, text in out
    ]
    assert refused == (403, refusal) and busy == (503, refusal)
    assert out[1][1]["retry-after"] == "30"
    assert wrong_key[0] == away[0] == 502
    assert "administrator can correct" in wrong_key[1]["error"]["message"]
    assert away[1] == {"error": {"message": "the Coordinator can't be reached"}}
    assert KEY not in str(out) and "10.9.8.7" not in str(out)


def test_the_models_are_the_ones_the_administrator_allows():
    models = json.dumps({"default_model": "a", "data": [{"id": "a"}]})
    kind = {"Content-Type": "application/json"}
    out, asked = run(
        (HERE, "GET", "/ui/models", None, (200, kind, models)),
        # Somebody elsewhere who isn't logged in learns nothing, and asks nothing.
        (AWAY, "GET", "/ui/models", None, (200, kind, models)),
        ask(QUESTION, address=AWAY),
    )
    assert [status for status, _, _ in out] == [200, 401, 401]
    assert out[0][2] == models
    ((method, url, sent, _),) = asked
    assert (method, url) == ("GET", "http://coordinator:8000/v1/models")
    assert sent["x-api-key"] == KEY


def test_the_agents_answer_in_the_same_form():
    question = {
        "agents": True,
        "system_prompt": "Be brief.",
        "messages": [
            {"role": "user", "content": "Hello"},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "And this?"},
                    {"type": "image_url", "image_url": {"url": "data:,x"}},
                    {"type": "text", "text": "File: a.txt\nabc"},
                ],
            },
        ],
    }
    said = {"messages": [{"role": "assistant", "content": "Good day.\nAda"}]}
    # The RPC cluster with their model is away: the Coordinator says how long.
    away = "The model 'a' can't answer now. Please try again in about 30 seconds."
    out, asked = run(
        ask(question, (200, {}, json.dumps(said))),
        ask(question, (503, {"Retry-After": "30"}, json.dumps({"detail": away}))),
        ask(question, (503, {}, '{"detail": "Graph not ready"}')),
        ask(question, (500, {}, '{"detail": "KeyError: 10.9.8.7"}')),
        ask(question, None),
    )
    (method, url, sent, body), *_ = asked
    assert (method, url) == ("POST", "http://coordinator:8000/runs")
    assert sent["x-api-key"] == KEY
    assert body == {
        "messages": [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Hello"},
            {"role": "user", "content": "And this?\n\nFile: a.txt\nabc"},
        ]
    }

    def events(text):
        return [x.removeprefix("data: ") for x in text.split("\n\n") if x]

    first, end = events(out[0][2])
    assert json.loads(first)["choices"][0]["delta"]["content"] == "Good day.\nAda"
    assert end == "[DONE]"
    (event,) = events(out[1][2])
    assert json.loads(event) == {"error": {"message": away}}
    for status, _, text in out[2:]:
        (event,) = events(text)  # an error, not an answer, and nothing after it
        assert status == 200 and "10.9.8.7" not in text
        assert json.loads(event)["error"]["message"].startswith("the agents could not")


def test_a_question_of_a_conversation_says_where_it_belongs():
    picture = {"type": "image_url", "image_url": {"url": "data:,x"}}
    parts = [{"type": "text", "text": "Look"}, picture]
    about = {"id": "cnv_1", "parent": 2, "files": ["a.png"]}
    question = {"messages": [{"role": "user", "content": parts}], "conversation": about}
    numbers = {"conversation": {"id": "cnv_1", "question": 3, "answer": 4}}
    said = {"messages": [{"role": "assistant", "content": "Hi"}], "nettrades": numbers}
    out, asked = run(
        ask({**question, "documents": True}),
        ask({**question, "agents": True}, (200, {}, json.dumps(said))),
        # One that is answered again has no message.
        ask({"messages": [], "conversation": {"id": "cnv_1", "parent": 3}}),
    )
    assert asked[0][3]["nettrades"] == {"conversation": about, "documents": {}}
    # The Coordinator keeps the picture, also when the agents can't see it.
    assert asked[1][3] == {
        "messages": question["messages"],
        "nettrades": {"conversation": about},
    }
    first = json.loads(out[1][2].split("\n\n")[0].removeprefix("data: "))
    assert first == {"choices": [], "nettrades": numbers}
    assert asked[2][3]["messages"] == []


def test_when_the_browser_goes_away_the_model_stops_writing():
    before_the_first_word, in_the_middle = drive(_LEAVING)
    assert before_the_first_word == [[], 1]
    assert in_the_middle == [["data: 1\n\n"], 1]


def test_the_app_has_no_way_to_an_engine():
    code = "".join(p.read_text() for p in (UI / "app").glob("*.py"))
    compose = yaml.safe_load((UI.parent / "docker-compose.yaml").read_text())
    environment = "\n".join(compose["services"]["nettrades-ui"]["environment"])
    for name in ("LLM_BASE_URL", "DYNAMO_API_KEY", "MODEL_NAME"):
        assert name not in code and name not in environment
    for name in ("LANGGRAPH_URL", "LANGGRAPH_API_KEY"):
        assert f"{name}=${{{name}}}" in environment
