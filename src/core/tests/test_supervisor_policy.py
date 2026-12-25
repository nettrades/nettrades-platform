from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

import supervisor
from routes._shared import CLUSTER_RECOVERY_RETRY_AFTER_SECONDS


def _invoke_with_policy_read(monkeypatch, *, fail_policy_read, mode="hybrid"):
    """POST /invoke through bridge_route with the given operational mode.

    The default is Hybrid Mode; the same request in 100% Sovereign AI
    keeps the same local track (issues #185, #259).
    """
    api_key = "policy-test-api-key-16"
    monkeypatch.setenv("LANGGRAPH_API_KEY", api_key)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    import app as app_module
    import cluster_store
    import routes.invoke as invoke_route
    from rpc_scheduler import RPCScheduler

    policy_reads = []  # reads of the cluster's failover policy (cluster_store, #24)
    odoo_calls = []  # any HTTP client the supervisor opens: there must be none
    tracks = []  # the inference track bridge_route() chose, per request
    routing_events = []

    async def failover_policy(pool):
        policy_reads.append(pool)
        if fail_policy_read:
            raise OSError("nettrades_infra unavailable")
        return 17, dict(cluster_store.off_policy(), allow_dynamo_fallback=True)

    class NoHttp:
        def __init__(self, *args, **kwargs):
            odoo_calls.append(args)
            raise AssertionError("the supervisor must not call Odoo for clusters")

    monkeypatch.setattr(cluster_store, "pool", lambda: object())
    monkeypatch.setattr(cluster_store, "failover_policy", failover_policy)

    class HealthMonitor:
        def get_healthy_nodes_by_role(self, role):
            if role == "dynamo_worker":
                return [SimpleNamespace(node_id="dynamo-1", vram_total_mb=8192)]
            return []

    class Graph:
        async def ainvoke(self, state, config=None):
            result = await supervisor.bridge_route(state)
            tracks.append(result.get("inference_track"))
            return result

    async def pre_generation_check(self, cluster_id):
        return False

    async def operational_mode_in_force():
        return mode

    monkeypatch.setattr(
        supervisor.operational_mode, "refresh", operational_mode_in_force
    )
    monkeypatch.setattr(supervisor.httpx, "AsyncClient", NoHttp)
    monkeypatch.setattr(supervisor, "get_health_monitor", lambda: HealthMonitor())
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
    assert odoo_calls == []
    return response, tracks, routing_events, policy_reads


def test_failed_policy_read_returns_503_without_fallback(monkeypatch):
    response, tracks, routing_events, policy_reads = _invoke_with_policy_read(
        monkeypatch, fail_policy_read=True
    )

    assert response.status_code == 503
    assert response.headers["Retry-After"] == str(CLUSTER_RECOVERY_RETRY_AFTER_SECONDS)
    assert len(policy_reads) == 1
    assert tracks == []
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


def test_allowed_dynamo_fallback_returns_200_on_the_dynamo_track(monkeypatch):
    response, tracks, _, policy_reads = _invoke_with_policy_read(
        monkeypatch, fail_policy_read=False
    )

    assert response.status_code == 200
    assert len(policy_reads) == 1
    assert tracks == ["dynamo"]


def test_sovereign_dynamo_fallback_returns_200_on_the_dynamo_track(monkeypatch):
    # Dynamo is the organisation's own computing, so 100% Sovereign AI keeps it.
    response, tracks, _, policy_reads = _invoke_with_policy_read(
        monkeypatch, fail_policy_read=False, mode="sovereign"
    )

    assert response.status_code == 200
    assert len(policy_reads) == 1
    assert tracks == ["dynamo"]
