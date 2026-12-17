from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

import supervisor


def _invoke_with_policy_read(monkeypatch, *, fail_policy_read, mode="hybrid"):
    """POST /invoke through bridge_route with the given operational mode.

    The default is Hybrid Mode, where the bridge to the HUB may be used;
    in 100% Sovereign AI it is not (issue #185).
    """
    api_key = "policy-test-api-key-16"
    monkeypatch.setenv("LANGGRAPH_API_KEY", api_key)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("AUTH_ENABLED", raising=False)

    import app as app_module
    import routes.invoke as invoke_route
    from rpc_scheduler import RPCScheduler

    odoo_reads = []
    bridge_calls = []
    routing_events = []

    class OdooClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return False

        async def post(self, url, **kwargs):
            odoo_reads.append(url)
            if fail_policy_read:
                raise httpx.ConnectError(
                    "Odoo policy service unavailable",
                    request=httpx.Request("POST", url),
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "result": [
                        {
                            "id": 17,
                            "trust_mode": "company_single_gpu",
                            "allow_dynamo_fallback": True,
                        }
                    ]
                },
            )

    class HealthMonitor:
        def get_healthy_nodes_by_role(self, role):
            if role == "dynamo_worker":
                return [SimpleNamespace(node_id="dynamo-1", vram_total_mb=8192)]
            return []

    class Graph:
        async def ainvoke(self, state, config=None):
            return await supervisor.bridge_route(state)

    async def route_request(self, intent, state, company_id):
        bridge_calls.append(state.get("inference_track"))
        return {"source": "local"}

    async def pre_generation_check(self, cluster_id):
        return False

    async def operational_mode_in_force():
        return mode

    monkeypatch.setattr(
        supervisor.operational_mode, "refresh", operational_mode_in_force
    )
    monkeypatch.setattr(supervisor.httpx, "AsyncClient", OdooClient)
    monkeypatch.setattr(supervisor, "get_health_monitor", lambda: HealthMonitor())
    monkeypatch.setattr(supervisor.BridgeService, "route_request", route_request)
    monkeypatch.setattr(RPCScheduler, "pre_generation_check", pre_generation_check)
    monkeypatch.setattr(
        supervisor,
        "record_routing_event",
        lambda event, track, detail: routing_events.append((event, track)),
    )
    monkeypatch.setattr(invoke_route, "LANGGRAPH_API_KEY", api_key)
    monkeypatch.setattr(
        app_module.app.state, "ml_models", {"graph": Graph()}, raising=False
    )

    response = TestClient(app_module.app, raise_server_exceptions=False).post(
        "/invoke",
        headers={"X-API-Key": api_key},
        json={
            "input": {
                "company_id": 1,
                "intent": "general",
                "inference_track": "rpc",
                "rpc_cluster_id": 17,
                "model_size_bytes": 1024,
            }
        },
    )
    return response, bridge_calls, routing_events, odoo_reads, invoke_route


def test_failed_odoo_policy_read_returns_503_without_fallback(monkeypatch):
    response, bridge_calls, routing_events, odoo_reads, invoke_route = (
        _invoke_with_policy_read(monkeypatch, fail_policy_read=True)
    )

    assert response.status_code == 503
    assert response.headers["Retry-After"] == str(
        invoke_route.CLUSTER_RECOVERY_RETRY_AFTER_SECONDS
    )
    assert len(odoo_reads) == 1
    assert bridge_calls == []
    assert ("failover_tier6", "cluster_recovering") in routing_events
    fallback_events = {event for event, _ in routing_events}
    assert fallback_events.isdisjoint(
        {
            "failover_tier2",
            "failover_tier3",
            "failover_tier4",
            "failover_tier5",
        }
    )


def test_allowed_dynamo_fallback_calls_bridge_and_returns_200(monkeypatch):
    response, bridge_calls, _, odoo_reads, _ = _invoke_with_policy_read(
        monkeypatch, fail_policy_read=False
    )

    assert response.status_code == 200
    assert len(odoo_reads) == 1
    assert bridge_calls == ["dynamo"]


def test_sovereign_dynamo_fallback_returns_200_without_the_bridge(monkeypatch):
    response, bridge_calls, _, odoo_reads, _ = _invoke_with_policy_read(
        monkeypatch, fail_policy_read=False, mode="sovereign"
    )

    assert response.status_code == 200
    assert len(odoo_reads) == 1
    assert bridge_calls == []
