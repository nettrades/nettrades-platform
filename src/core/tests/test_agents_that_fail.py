"""An answer of the agents that failed (#886): every route says so, with words
that help the person, and what went wrong stays in the log."""

import asyncio

import pytest
from fastapi.testclient import TestClient

import placement
import supervisor

KEY = "agents-that-fail-test-key"
QUESTION = {"messages": [{"role": "user", "content": "hello"}]}
ROUTES = ["/invoke", "/runs", "/threads/{}/runs"]
INSIDE = "10.9.8.7:8080 said no"


@pytest.fixture
def world(monkeypatch):
    """(post, fails): post asks a route, fails(e) decides what goes wrong.
    None: nothing. The graph itself is the real one, without a memory."""
    monkeypatch.setenv("LANGGRAPH_API_KEY", KEY)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    import app as app_module
    import routes.invoke as invoke_route

    wrong = []

    async def answer(state):
        if wrong[0]:
            raise wrong[0]
        return {"analysis": "Good day."}

    class Graph:
        async def ainvoke(self, state, config=None):
            return await supervisor.route({"intent": "general", **state})

    monkeypatch.setattr(placement, "answer", answer)
    monkeypatch.setattr(invoke_route, "LANGGRAPH_API_KEY", KEY)
    monkeypatch.setattr(
        app_module.app.state, "ml_models", {"graph": Graph()}, raising=False
    )
    client = TestClient(app_module.app, raise_server_exceptions=False)
    client.headers["X-API-Key"] = KEY

    def post(route):
        thread = client.post("/threads").json()["thread_id"]
        body = {"input": QUESTION} if route == "/invoke" else QUESTION
        return client.post(route.format(thread), json=body)

    return post, lambda e: wrong.__setitem__(slice(None), [e])


@pytest.mark.parametrize("route", ROUTES)
def test_no_model_now_is_said_with_when_to_ask_again(world, route):
    post, fails = world
    fails(placement.NoPlacement("no model may answer this now"))
    r = post(route)
    assert r.status_code == 503 and r.headers["Retry-After"] == "30"
    assert r.json() == {"detail": "no model may answer this now"}


@pytest.mark.parametrize("route", ROUTES)
def test_a_model_that_is_not_here_is_not_asked_for_again(world, route):
    post, fails = world
    fails(placement.ModelNotFound("big", "nobody has it"))
    r = post(route)
    assert r.status_code == 404 and "Retry-After" not in r.headers
    assert r.json() == {"detail": "there is no model 'big' here"}


@pytest.mark.parametrize("route", ROUTES)
def test_what_went_wrong_stays_in_the_log(world, route, caplog):
    post, fails = world
    fails(RuntimeError(INSIDE))
    r = post(route)
    assert r.status_code == 500
    assert r.json() == {"detail": "the agents could not finish it"}
    assert INSIDE in caplog.text
    # The next one is a question of its own.
    fails(None)
    r = post(route)
    assert r.status_code == 200 and "Good day." in r.text and "error" not in r.json()


def test_a_turn_carries_nothing_of_the_one_that_failed(world):
    _, fails = world
    fails(None)
    before = {"intent": "general", "error": "the agents could not finish it"}
    state = asyncio.run(supervisor.route(before))
    assert state["analysis"] == "Good day." and "error" not in state


def test_an_agent_without_words_fails_when_no_model_has_them(world, monkeypatch):
    """The model answers the person for an agent that leaves no text. When it
    can't, there is no answer."""
    _, fails = world

    class Silent:
        async def ainvoke(self, state):
            return {"action_plan": {"action": "speak"}}

    async def running():
        return False

    monkeypatch.setattr(supervisor, "_agent_for", lambda intent: Silent())
    monkeypatch.setattr(supervisor.agent_stop, "in_force", running)
    fails(RuntimeError(INSIDE))
    state = asyncio.run(supervisor.route({"intent": "action"}))
    assert state["error"] == supervisor.COULD_NOT and INSIDE not in str(state)
    fails(placement.NoPlacement("nothing now"))
    with pytest.raises(placement.NoPlacement):
        asyncio.run(supervisor.route({"intent": "action"}))
