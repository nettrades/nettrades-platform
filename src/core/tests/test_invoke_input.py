"""What POST /invoke takes as its input, and what it hands to the graph."""

import pytest
from fastapi.testclient import TestClient

API_KEY = "invoke-input-test-key"


@pytest.fixture
def invoke(monkeypatch):
    """Returns (post, calls): post sends an input, calls has what the graph got."""
    monkeypatch.setenv("LANGGRAPH_API_KEY", API_KEY)

    import app as app_module
    import routes.invoke as invoke_route

    calls = []

    async def supervisor(graph, state, config=None):
        calls.append(state.copy())
        return state

    monkeypatch.setattr(invoke_route, "LANGGRAPH_API_KEY", API_KEY)
    monkeypatch.setattr(invoke_route, "invoke_supervisor_with_retry", supervisor)
    monkeypatch.setattr(
        app_module.app.state, "ml_models", {"graph": object()}, raising=False
    )
    client = TestClient(app_module.app, raise_server_exceptions=False)

    def post(body):
        return client.post("/invoke", headers={"X-API-Key": API_KEY}, json=body)

    return post, calls


@pytest.mark.parametrize(
    "state",
    [
        {"intent": "general"},
        {"intent": "general", "inference_track": "rpc", "rpc_cluster_id": 17},
    ],
)
def test_the_graph_gets_the_input_as_it_is(invoke, state):
    post, calls = invoke
    response = post({"input": state})
    assert response.status_code == 200
    assert response.json() == state
    assert calls == [state]


def test_the_number_of_a_company_is_accepted_and_left_out(invoke):
    """Earlier clients had to send it. It must not break them, nor mean anything."""
    post, calls = invoke
    assert post({"input": {"company_id": 7, "intent": "general"}}).status_code == 200
    assert calls == [{"intent": "general"}]


@pytest.mark.parametrize("body", [{}, {"input": "hello"}, {"input": None}])
def test_an_input_that_is_no_object_is_refused(invoke, body):
    post, calls = invoke
    assert post(body).status_code == 422
    assert calls == []
