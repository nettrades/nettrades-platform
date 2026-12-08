from fastapi.testclient import TestClient

API_KEY = "invoke-company-id-test-key"


def _client(monkeypatch):
    monkeypatch.setenv("LANGGRAPH_API_KEY", API_KEY)

    import app as app_module
    import routes.invoke as invoke_route

    monkeypatch.setattr(invoke_route, "LANGGRAPH_API_KEY", API_KEY)
    return (
        TestClient(app_module.app, raise_server_exceptions=False),
        app_module,
        invoke_route,
    )


def test_invoke_rejects_missing_company_id(monkeypatch):
    client, _, _ = _client(monkeypatch)

    response = client.post(
        "/invoke",
        headers={"X-API-Key": API_KEY},
        json={"input": {"intent": "general"}},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Missing 'company_id' field in input"}


def test_invoke_accepts_company_id_for_pinned_and_unpinned_sessions(monkeypatch):
    client, app_module, invoke_route = _client(monkeypatch)
    calls = []

    async def invoke_supervisor(graph, state, config=None):
        calls.append(state.copy())
        return state

    monkeypatch.setattr(invoke_route, "invoke_supervisor_with_retry", invoke_supervisor)
    monkeypatch.setattr(
        app_module.app.state, "ml_models", {"graph": object()}, raising=False
    )

    states = [
        {"company_id": 1, "intent": "general"},
        {
            "company_id": 1,
            "intent": "general",
            "inference_track": "rpc",
            "rpc_cluster_id": 17,
        },
    ]

    for state in states:
        response = client.post(
            "/invoke",
            headers={"X-API-Key": API_KEY},
            json={"input": state},
        )
        assert response.status_code == 200
        assert response.json() == state

    assert calls == states
