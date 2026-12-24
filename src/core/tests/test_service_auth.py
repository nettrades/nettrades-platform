"""Every LangGraph route except /health and the self-authenticated heartbeat
must demand the service key (previously most routes were wide open and
AUTH_ENABLED=true made *everything* return 500)."""

import pytest
from fastapi.testclient import TestClient

KEY = "test-service-key"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("LANGGRAPH_API_KEY", KEY)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    import app as app_module

    # No `with` block: skip lifespan (needs Postgres); we only test routing/auth.
    return TestClient(app_module.app, raise_server_exceptions=False)


PROTECTED = [
    ("GET", "/nodes"),
    ("GET", "/nodes/1/health"),
    ("GET", "/routing/events"),
    ("GET", "/cluster/1"),
    ("GET", "/tokens"),
    ("POST", "/rpc/relaunch"),
    ("POST", "/threads"),
    ("GET", "/assistants"),
    ("POST", "/runs"),
    ("POST", "/invoke"),
    ("GET", "/metrics"),
]


@pytest.mark.parametrize("method,path", PROTECTED)
def test_protected_routes_reject_anonymous(client, method, path):
    r = client.request(method, path, json={})
    assert r.status_code == 401, f"{method} {path} returned {r.status_code}"
    assert r.headers.get("www-authenticate") == "Bearer"


@pytest.mark.parametrize("method,path", PROTECTED)
def test_wrong_key_rejected(client, method, path):
    r = client.request(method, path, json={}, headers={"X-API-Key": "nope"})
    assert r.status_code == 401


@pytest.mark.parametrize(
    "header", [{"X-API-Key": KEY}, {"Authorization": f"Bearer {KEY}"}]
)
def test_correct_key_accepted_both_header_styles(client, header):
    r = client.get("/assistants", headers=header)
    assert r.status_code == 200


def test_health_is_public(client):
    assert client.get("/health").status_code == 200


def test_non_ascii_key_does_not_crash(client):
    r = client.get("/nodes", headers={"X-API-Key": "k\u00e9y".encode("latin-1")})
    assert r.status_code == 401


def test_heartbeat_bad_token_is_401_not_500(monkeypatch):
    """_logger was undefined on this path -> NameError -> HTTP 500. The
    token is compared only for the legacy form switched on, from this
    computer (NODE routes on the plain listener answer loopback only)."""
    monkeypatch.setenv("LANGGRAPH_API_KEY", KEY)
    monkeypatch.setenv("NODE_LEGACY_HEARTBEAT", "on")
    import app as app_module

    local = TestClient(
        app_module.app, raise_server_exceptions=False, client=("127.0.0.1", 40000)
    )
    r = local.post(
        "/nodes/heartbeat",
        json={"node_id": 1},
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert r.status_code == 401
    assert "Invalid Bearer token" in r.text


def test_heartbeat_missing_token_is_401(client):
    assert client.post("/nodes/heartbeat", json={"node_id": 1}).status_code == 401


def test_fails_closed_when_key_not_configured(monkeypatch):
    monkeypatch.delenv("LANGGRAPH_API_KEY", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    import app as app_module

    c = TestClient(app_module.app, raise_server_exceptions=False)
    assert c.get("/nodes").status_code == 503
    assert c.get("/health").status_code == 200


def test_auth_cannot_be_disabled_outside_development(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("LANGGRAPH_API_KEY", KEY)
    import app as app_module

    c = TestClient(app_module.app, raise_server_exceptions=False)
    assert c.get("/nodes").status_code == 401


def test_dev_opt_out_requires_both_flags(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("ENVIRONMENT", "development")
    import app as app_module

    c = TestClient(app_module.app, raise_server_exceptions=False)
    assert c.get("/assistants").status_code == 200


def test_cors_closed_by_default(client):
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


@pytest.mark.parametrize(
    "weak", ["changeit", "CHANGEIT", "password", "short", "x" * 15, "   "]
)
def test_placeholder_or_short_keys_fail_closed_even_if_presented(monkeypatch, weak):
    """.env.example ships LANGGRAPH_API_KEY=changeit; anyone who knows the
    default must NOT get in."""
    monkeypatch.setenv("LANGGRAPH_API_KEY", weak)
    monkeypatch.setenv("ENVIRONMENT", "production")
    import app as app_module

    c = TestClient(app_module.app, raise_server_exceptions=False)
    r = c.get("/assistants", headers={"X-API-Key": weak})
    assert r.status_code == 503
    assert c.get("/health").status_code == 200


def test_metrics_can_be_made_public_explicitly(monkeypatch):
    monkeypatch.setenv("LANGGRAPH_API_KEY", KEY)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AUTH_PUBLIC_PATHS", "/metrics")
    import app as app_module

    c = TestClient(app_module.app, raise_server_exceptions=False)
    assert c.get("/metrics").status_code == 200
    assert c.get("/nodes").status_code == 401
