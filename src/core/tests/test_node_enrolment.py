"""Issue #162: NODE enrolment with per-node credentials (ADR-034, decision 9).

A NODE joins with a single-use enrolment token, registers its own Ed25519
public key, and from then on signs each heartbeat with its private key:

  - node_enrolment.py, without a database: signing and checking heartbeat
    tokens (signature, audience, issuer, lifetime, body hash, replay) and the
    worker-address check on rpc_backends;
  - node_enrolment.py with PostgreSQL: tokens stored as a hash and usable
    once, enrolment, revocation;
  - app.py routes: /nodes/enrolment-tokens, /nodes/enrol, /nodes/{key}/revoke
    and both heartbeat forms (signed, and the shared-secret one kept for
    NODEs not enrolled yet).

Database tests use the pg_database fixture (conftest.py): a local PostgreSQL
or NETTRADES_TEST_PG_DSN.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from pathlib import Path

import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

import node_enrolment as ne
import node_store
import node_tls
import schema_migrate as sm

REPO = Path(__file__).resolve().parents[3]
INFRA = REPO / "deploy/docker/migrations/nettrades_infra"
NOW = 1_800_000_000  # fixed clock for the token tests


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def new_key():
    """A NODE key pair: (private key, public key as base64url raw bytes)."""
    priv = Ed25519PrivateKey.generate()
    return priv, ne.public_key_text(priv.public_key())


def q(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        return c.execute(sql, args or None).fetchall()


# ======================================================================# Signed heartbeat tokens (no database)
# =============================================================================
BODY = b'{"vram_total_mb": 8000}'


def test_a_signed_heartbeat_verifies():
    priv, pub = new_key()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW)
    claims = ne.verify_heartbeat(tok, BODY, pub, "nd-1", ne.ReplayCache(), now=NOW)
    assert claims["iss"] == "nd-1"
    assert claims["aud"] == ne.AUDIENCE


def test_another_nodes_key_is_refused():
    priv, _ = new_key()
    _, other_pub = new_key()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW)
    with pytest.raises(ne.HeartbeatAuthError, match="signature"):
        ne.verify_heartbeat(tok, BODY, other_pub, "nd-1", ne.ReplayCache(), now=NOW)


def test_a_changed_body_is_refused():
    priv, pub = new_key()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW)
    with pytest.raises(ne.HeartbeatAuthError, match="body"):
        ne.verify_heartbeat(
            tok, b'{"draining": true}', pub, "nd-1", ne.ReplayCache(), now=NOW
        )


def test_an_expired_token_is_refused():
    priv, pub = new_key()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW)
    later = NOW + ne.HEARTBEAT_TOKEN_SECONDS + ne.CLOCK_SKEW_SECONDS + 1
    with pytest.raises(ne.HeartbeatAuthError, match="expired"):
        ne.verify_heartbeat(tok, BODY, pub, "nd-1", ne.ReplayCache(), now=later)


def test_a_token_from_the_future_is_refused():
    priv, pub = new_key()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW + 3600)
    with pytest.raises(ne.HeartbeatAuthError, match="future"):
        ne.verify_heartbeat(tok, BODY, pub, "nd-1", ne.ReplayCache(), now=NOW)


def test_a_long_lived_token_is_refused():
    priv, pub = new_key()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW, lifetime=3600)
    with pytest.raises(ne.HeartbeatAuthError, match="lifetime"):
        ne.verify_heartbeat(tok, BODY, pub, "nd-1", ne.ReplayCache(), now=NOW)


def test_wrong_audience_or_issuer_is_refused():
    priv, pub = new_key()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW, audience="other")
    with pytest.raises(ne.HeartbeatAuthError, match="audience"):
        ne.verify_heartbeat(tok, BODY, pub, "nd-1", ne.ReplayCache(), now=NOW)
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW)
    with pytest.raises(ne.HeartbeatAuthError, match="issuer"):
        ne.verify_heartbeat(tok, BODY, pub, "nd-2", ne.ReplayCache(), now=NOW)


def test_a_replayed_token_is_refused():
    priv, pub = new_key()
    cache = ne.ReplayCache()
    tok = ne.sign_heartbeat(priv, "nd-1", BODY, now=NOW)
    ne.verify_heartbeat(tok, BODY, pub, "nd-1", cache, now=NOW)
    with pytest.raises(ne.HeartbeatAuthError, match="replay"):
        ne.verify_heartbeat(tok, BODY, pub, "nd-1", cache, now=NOW + 1)


def test_replay_cache_forgets_expired_entries():
    cache = ne.ReplayCache()
    assert cache.first_use("a", exp=NOW + 10, now=NOW)
    assert not cache.first_use("a", exp=NOW + 10, now=NOW + 1)
    cache.first_use("b", exp=NOW + 500, now=NOW + 500)  # prunes "a"
    assert "a" not in cache._seen


@pytest.mark.parametrize(
    "token",
    [
        "not-a-token",
        "a.b",
        "a.b.c.d",
        b64(b'{"alg":"none","typ":"JWT"}') + "." + b64(b"{}") + ".",
        b64(b'{"alg":"HS256","typ":"JWT"}') + "." + b64(b"{}") + "." + b64(b"x"),
    ],
)
def test_malformed_or_other_algorithm_tokens_are_refused(token):
    _, pub = new_key()
    with pytest.raises(ne.HeartbeatAuthError):
        ne.verify_heartbeat(token, BODY, pub, "nd-1", ne.ReplayCache(), now=NOW)


def test_unverified_issuer_reads_only_the_claim():
    priv, _ = new_key()
    tok = ne.sign_heartbeat(priv, "nd-9", BODY, now=NOW)
    assert ne.unverified_issuer(tok) == "nd-9"
    assert ne.unverified_issuer("garbage") is None


@pytest.mark.parametrize("text", ["", "abc", b64(b"x" * 31), b64(b"x" * 33)])
def test_bad_public_keys_are_refused(text):
    with pytest.raises(ne.EnrolmentError, match="public key"):
        ne.load_public_key(text)


def test_rpc_backends_only_on_the_recorded_address():
    kept, dropped = ne.filter_backends(
        ["10.44.0.7:50052", "10.44.0.7:50053", "10.0.0.99:50052", "10.44.0.7:0", "x"],
        "10.44.0.7",
    )
    assert kept == ["10.44.0.7:50052", "10.44.0.7:50053"]
    assert dropped == ["10.0.0.99:50052", "10.44.0.7:0", "x"]


def test_ipv6_rpc_backends_use_brackets():
    kept, dropped = ne.filter_backends(["[fd00::7]:50052", "fd00::7:50052"], "fd00::7")
    assert kept == ["[fd00::7]:50052"]
    assert dropped == ["fd00::7:50052"]


# =============================================================================
# Tokens, enrolment and revocation (PostgreSQL)
# =============================================================================
@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def run(dsn, coro_fn):
    """Run coro_fn(pool) against a fresh async pool on ``dsn``."""
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=2, open=False)
        await pool.open(wait=True)
        try:
            return await coro_fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def test_0003_applies_on_top_of_existing_nodes(pg_database, tmp_path):
    dsn = pg_database()
    upto2 = tmp_path / "m"
    upto2.mkdir()
    for name in ("0001_baseline.sql", "0002_node_state.sql"):
        (upto2 / name).write_text((INFRA / name).read_text())
    sm.migrate(dsn, upto2, log=lambda *_: None)
    q(
        dsn,
        "INSERT INTO nettrades_rpc_node (odoo_node_id, node_key) VALUES (7, '7') RETURNING id",
    )
    # Add 0003 alone: later migrations (0004, ...) have their own tests.
    (upto2 / "0003_node_enrolment.sql").write_text(
        (INFRA / "0003_node_enrolment.sql").read_text()
    )
    assert sm.migrate(dsn, upto2, log=lambda *_: None) == 1  # 0003 only
    assert q(dsn, "SELECT node_key FROM nettrades_rpc_node") == [("7",)]
    assert q(dsn, "SELECT count(*) FROM nettrades_node_credential") == [(0,)]


def test_token_is_stored_as_a_hash_and_works_once(infra):
    _, pub = new_key()

    async def go(pool):
        token, _exp = await ne.create_token(pool, created_by="admin", ttl_seconds=600)
        key = await ne.enrol(
            pool, token=token, public_key=pub, hostname="gpu-a", endpoint="10.44.0.7"
        )
        with pytest.raises(ne.EnrolmentError, match="invalid, used or expired"):
            await ne.enrol(
                pool,
                token=token,
                public_key=pub,
                hostname="gpu-b",
                endpoint="10.44.0.8",
            )
        return token, key

    token, key = run(infra, go)
    stored = q(
        infra, "SELECT token_hash, used_by_node_key FROM nettrades_node_enrolment_token"
    )
    assert stored == [(hashlib.sha256(token.encode()).hexdigest(), key)]
    assert token not in json.dumps(
        q(infra, "SELECT * FROM nettrades_node_enrolment_token"), default=str
    )
    assert q(
        infra,
        "SELECT hostname, role, endpoint, source, state FROM nettrades_rpc_node WHERE node_key=%s",
        key,
    ) == [("gpu-a", "rpc_worker", "10.44.0.7", "enrolled", "active")]
    assert q(
        infra,
        "SELECT public_key, endpoint FROM nettrades_node_credential WHERE node_key=%s",
        key,
    ) == [(pub, "10.44.0.7")]


def test_expired_token_is_refused(infra):
    _, pub = new_key()

    async def go(pool):
        token, _ = await ne.create_token(pool, created_by="admin", ttl_seconds=600)
        async with pool.connection() as c:
            await c.execute(
                "UPDATE nettrades_node_enrolment_token SET expires_at = now() - interval '1 second'"
            )
        with pytest.raises(ne.EnrolmentError, match="invalid, used or expired"):
            await ne.enrol(
                pool, token=token, public_key=pub, hostname="a", endpoint="10.44.0.7"
            )

    run(infra, go)
    assert q(infra, "SELECT count(*) FROM nettrades_node_credential") == [(0,)]


def test_token_lifetime_is_bounded(infra):
    async def go(pool):
        for bad in (0, -5, ne.TOKEN_TTL_MAX_SECONDS + 1):
            with pytest.raises(ValueError):
                await ne.create_token(pool, created_by="admin", ttl_seconds=bad)

    run(infra, go)


def test_a_failed_enrolment_does_not_use_up_the_token(infra):
    _, pub = new_key()

    async def go(pool):
        token, _ = await ne.create_token(pool, created_by="admin", ttl_seconds=600)
        with pytest.raises(ne.EnrolmentError, match="public key"):
            await ne.enrol(
                pool, token=token, public_key="bad", hostname="a", endpoint="10.44.0.7"
            )
        return await ne.enrol(
            pool, token=token, public_key=pub, hostname="a", endpoint="10.44.0.7"
        )

    assert run(infra, go).startswith("nd-")


def test_revoke(infra):
    _, pub = new_key()

    async def go(pool):
        token, _ = await ne.create_token(pool, created_by="admin", ttl_seconds=600)
        key = await ne.enrol(
            pool, token=token, public_key=pub, hostname="a", endpoint="10.44.0.7"
        )
        assert (await ne.active_credential(pool, key))["public_key"] == pub
        assert await ne.revoke(pool, key) is True
        assert await ne.revoke(pool, key) is False  # already revoked
        assert await ne.active_credential(pool, key) is None
        return key

    key = run(infra, go)
    assert q(infra, "SELECT state FROM nettrades_rpc_node WHERE node_key=%s", key) == [
        ("revoked",)
    ]


# =============================================================================
# Routes (app.py)
# =============================================================================
SERVICE_KEY = "test-service-key-0123456789"
KEY = {"X-API-Key": SERVICE_KEY}
LEGACY = {"Authorization": "Bearer test-heartbeat-secret"}
NODE_ADDR = "10.44.0.7"


def _client(
    monkeypatch,
    infra,
    pg_database,
    legacy="on",
    node_tls_listener=True,
    client_host=NODE_ADDR,
):
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", pg_database())
    monkeypatch.setenv("NETTRADES_ODOO_NODE_IMPORT", "off")
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    monkeypatch.setenv("NODE_LEGACY_HEARTBEAT", legacy)
    import app as app_module
    from node_health import get_health_monitor

    get_health_monitor()._nodes.clear()
    app_module._heartbeat_throttle = node_store.HeartbeatThrottle()
    app_module._heartbeat_replay = ne.ReplayCache()
    app_module._credential_cache.clear()
    monkeypatch.setattr(app_module, "_HEARTBEAT_API_KEY", "test-heartbeat-secret")
    # The address the Coordinator sees the NODE's requests come from.
    return TestClient(
        _as_deployed(app_module.app) if node_tls_listener else app_module.app,
        raise_server_exceptions=False,
        client=(client_host, 40000),
    )


def _as_deployed(app):
    """One test client for both listeners: NODE paths go through the NODE
    TLS listener's wrapper (node_tls.node_listener_app), as a NODE on the
    TLS port would reach them; everything else reaches the app directly,
    as the administrator's calls do. The lifespan runs once, on the app."""
    node_side = node_tls.node_listener_app(app)

    async def dispatch(scope, receive, send):
        if scope.get("type") == "http" and scope.get("path") in (
            "/nodes/enrol",
            "/nodes/heartbeat",
        ):
            await node_side(scope, receive, send)
        else:
            await app(scope, receive, send)

    return dispatch


def _enrol(c, pub, hostname="gpu-a"):
    tok = c.post("/nodes/enrolment-tokens", headers=KEY, json={"ttl_seconds": 600})
    assert tok.status_code == 201, tok.text
    r = c.post(
        "/nodes/enrol",
        json={"token": tok.json()["token"], "public_key": pub, "hostname": hostname},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _signed_post(c, priv, node_key, payload, **sign):
    body = json.dumps(payload).encode()
    tok = ne.sign_heartbeat(priv, node_key, body, **sign)
    return c.post(
        "/nodes/heartbeat",
        content=body,
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
    )


def test_enrol_then_signed_heartbeat(monkeypatch, infra, pg_database):
    priv, pub = new_key()
    with _client(monkeypatch, infra, pg_database) as c:
        node = _enrol(c, pub)
        assert node["node_key"].startswith("nd-")
        assert node["endpoint"] == NODE_ADDR  # from the connection, not the NODE
        r = _signed_post(
            c,
            priv,
            node["node_key"],
            {
                "vram_total_mb": 8000,
                "gpu_count": 1,
                "rpc_backends": [f"{NODE_ADDR}:50052", "192.168.1.66:50052"],
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["node_id"] == node["node_key"]
        nodes = {n["node_id"]: n for n in c.get("/nodes", headers=KEY).json()["nodes"]}
        assert nodes[node["node_key"]]["rpc_backends"] == [f"{NODE_ADDR}:50052"]
    assert q(
        infra,
        "SELECT rpc_backends, last_heartbeat IS NOT NULL FROM nettrades_rpc_node WHERE node_key=%s",
        node["node_key"],
    ) == [([f"{NODE_ADDR}:50052"], True)]


def test_body_node_id_cannot_name_another_node(monkeypatch, infra, pg_database):
    priv, pub = new_key()
    with _client(monkeypatch, infra, pg_database) as c:
        node = _enrol(c, pub)
        r = _signed_post(c, priv, node["node_key"], {"node_id": 11})
        assert r.status_code == 403


def test_signed_heartbeat_replay_and_wrong_key(monkeypatch, infra, pg_database):
    priv, pub = new_key()
    other, _ = new_key()
    with _client(monkeypatch, infra, pg_database) as c:
        key = _enrol(c, pub)["node_key"]
        body = b'{"gpu_count": 1}'
        tok = ne.sign_heartbeat(priv, key, body)
        h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
        assert c.post("/nodes/heartbeat", content=body, headers=h).status_code == 200
        assert c.post("/nodes/heartbeat", content=body, headers=h).status_code == 401
        assert _signed_post(c, other, key, {"gpu_count": 1}).status_code == 401
        assert _signed_post(c, priv, "nd-unknown", {}).status_code == 401


def test_revoked_node_is_refused(monkeypatch, infra, pg_database):
    priv, pub = new_key()
    with _client(monkeypatch, infra, pg_database) as c:
        key = _enrol(c, pub)["node_key"]
        assert _signed_post(c, priv, key, {}).status_code == 200
        assert c.post(f"/nodes/{key}/revoke").status_code == 401  # needs the key
        assert c.post(f"/nodes/{key}/revoke", headers=KEY).status_code == 200
        assert c.post(f"/nodes/{key}/revoke", headers=KEY).status_code == 404
        assert _signed_post(c, priv, key, {}).status_code == 401


def test_token_creation_needs_the_service_key(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        assert c.post("/nodes/enrolment-tokens", json={}).status_code == 401
        assert (
            c.post("/nodes/enrolment-tokens", headers=LEGACY, json={}).status_code
            == 401
        )
        r = c.post("/nodes/enrolment-tokens", headers=KEY, json={})
        assert r.status_code == 201
        assert set(r.json()) == {"id", "role", "token", "expires_at"}


def test_enrol_refuses_bad_tokens_and_keys(monkeypatch, infra, pg_database):
    _, pub = new_key()
    with _client(monkeypatch, infra, pg_database) as c:
        r = c.post(
            "/nodes/enrol", json={"token": "x" * 43, "public_key": pub, "hostname": "a"}
        )
        assert r.status_code == 401
        tok = c.post("/nodes/enrolment-tokens", headers=KEY, json={}).json()["token"]
        r = c.post(
            "/nodes/enrol", json={"token": tok, "public_key": "bad", "hostname": "a"}
        )
        assert r.status_code == 422


def _register_legacy(infra, node_key="12", wg_ip=NODE_ADDR, source="odoo"):
    """A NODE an operator registered (the inventory copied from Odoo)."""
    with psycopg.connect(infra) as c:
        c.execute(
            "INSERT INTO nettrades_rpc_node (node_key, odoo_node_id, hostname, role,"
            " endpoint, wg_ip, state, source, updated_at)"
            " VALUES (%s, %s, 'gpu-a', 'rpc_worker', '', %s, 'active', %s, now())",
            (node_key, int(node_key), wg_ip, source),
        )


def test_legacy_heartbeat_works_for_a_registered_node(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        _register_legacy(infra)
        r = c.post(
            "/nodes/heartbeat",
            headers=LEGACY,
            json={"node_id": 12, "rpc_backends": [f"{NODE_ADDR}:50052"]},
        )
        assert r.status_code == 200, r.text
        node = [
            n
            for n in c.get("/nodes", headers=KEY).json()["nodes"]
            if n["node_id"] == "12"
        ]
        assert node and node[0]["rpc_backends"] == [f"{NODE_ADDR}:50052"]
        # The legacy form has no node_key of an enrolled NODE to give: node_id
        # is an integer, enrolled keys are "nd-...".
        r = c.post("/nodes/heartbeat", headers=LEGACY, json={"node_id": "nd-abc"})
        assert r.status_code == 422
        r = c.post("/nodes/heartbeat", headers=LEGACY, json={})
        assert r.status_code == 422


def test_legacy_heartbeat_is_off_unless_switched_on(monkeypatch, infra, pg_database):
    monkeypatch.delenv("NODE_LEGACY_HEARTBEAT", raising=False)
    import app as app_module

    assert app_module._legacy_heartbeat_enabled() is False


def test_legacy_heartbeat_refuses_an_unregistered_node(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        r = c.post(
            "/nodes/heartbeat", headers=LEGACY, json={"node_id": 4242, "gpu_count": 8}
        )
        assert r.status_code == 403
        # A node first seen through a heartbeat is not registered by an operator.
        _register_legacy(infra, "13", source="heartbeat")
        r = c.post("/nodes/heartbeat", headers=LEGACY, json={"node_id": 13})
        assert r.status_code == 403
        assert [
            n["node_id"] for n in c.get("/nodes", headers=KEY).json()["nodes"]
        ] == []
    assert (
        q(infra, "SELECT node_key FROM nettrades_rpc_node WHERE node_key = '4242'")
        == []
    )


def test_legacy_heartbeat_keeps_only_backends_on_the_registered_address(
    monkeypatch, infra, pg_database
):
    with _client(monkeypatch, infra, pg_database) as c:
        _register_legacy(infra)
        r = c.post(
            "/nodes/heartbeat",
            headers=LEGACY,
            json={
                "node_id": 12,
                "rpc_backends": [
                    f"{NODE_ADDR}:50052",
                    "203.0.113.66:50052",
                    "198.51.100.9:50052",
                ],
            },
        )
        assert r.status_code == 200, r.text
        node = [
            n
            for n in c.get("/nodes", headers=KEY).json()["nodes"]
            if n["node_id"] == "12"
        ]
        assert node[0]["rpc_backends"] == [f"{NODE_ADDR}:50052"]
    saved = q(
        infra, "SELECT rpc_backends FROM nettrades_rpc_node WHERE node_key = '12'"
    )
    assert saved == [([f"{NODE_ADDR}:50052"],)]


def test_legacy_heartbeat_does_not_accept_the_service_key(
    monkeypatch, infra, pg_database
):
    with _client(monkeypatch, infra, pg_database) as c:
        _register_legacy(infra)
        r = c.post(
            "/nodes/heartbeat",
            headers={"Authorization": f"Bearer {SERVICE_KEY}"},
            json={"node_id": 12},
        )
        assert r.status_code == 401


def test_legacy_heartbeat_needs_its_own_secret(monkeypatch):
    # No LANGGRAPH_HEARTBEAT_SECRET: the service key is never used instead.
    import importlib

    monkeypatch.delenv("LANGGRAPH_HEARTBEAT_SECRET", raising=False)
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    import app as app_module

    try:
        importlib.reload(app_module)
        assert app_module._HEARTBEAT_API_KEY == ""
    finally:
        monkeypatch.setenv("LANGGRAPH_HEARTBEAT_SECRET", "test-heartbeat-secret")
        importlib.reload(app_module)


def test_legacy_heartbeat_needs_the_node_transport(monkeypatch, infra, pg_database):
    # From another computer on the plain listener: refused (NODEs use TLS).
    with _client(monkeypatch, infra, pg_database, node_tls_listener=False) as c:
        _register_legacy(infra)
        r = c.post("/nodes/heartbeat", headers=LEGACY, json={"node_id": 12})
        assert r.status_code == 403


def test_legacy_heartbeat_can_be_switched_off(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database, legacy="off") as c:
        r = c.post("/nodes/heartbeat", headers=LEGACY, json={"node_id": 12})
        assert r.status_code == 401


def test_heartbeat_answer_carries_the_operational_mode(monkeypatch, infra, pg_database):
    """#185: an enrolled NODE follows its Coordinator's mode, which the
    heartbeat answer carries. Unset means 100% Sovereign AI."""
    priv, pub = new_key()
    with _client(monkeypatch, infra, pg_database) as c:
        node = _enrol(c, pub)
        r = _signed_post(c, priv, node["node_key"], {"vram_total_mb": 0})
        assert r.status_code == 200, r.text
        # #184: also the API formats and the lapse time, with the defaults.
        formats = {"chat_completions": True, "responses": False, "messages": False}
        assert r.json()["policy"] == {
            "operational_mode": "sovereign",
            "api_formats": formats,
            "mode_lapse_seconds": 900,
            "model_source": "catalogue",
        }

        r = c.put("/operational-mode", headers=KEY, json={"mode": "cloud"})
        assert r.status_code == 200, r.text
        new = {
            "api_formats": {
                "chat_completions": True,
                "responses": True,
                "messages": False,
            },
            "mode_lapse_seconds": 300,
            "model_source": "cache",
        }
        r = c.put("/node-policy", headers=KEY, json=new)
        assert r.status_code == 200, r.text
        r = _signed_post(c, priv, node["node_key"], {"vram_total_mb": 0})
        assert r.json()["policy"] == {"operational_mode": "cloud", **new}


# --- #192: NODE traffic over TLS ---------------------------------------------
def test_plain_listener_refuses_nodes_on_other_computers(
    monkeypatch, infra, pg_database
):
    """Enrolment and signed heartbeats from another computer must use the
    TLS listener; on the plain one they are refused before the token is
    looked at, so the token is not used up."""
    priv, pub = new_key()
    with _client(monkeypatch, infra, pg_database, node_tls_listener=False) as c:
        tok = c.post("/nodes/enrolment-tokens", headers=KEY, json={}).json()["token"]
        r = c.post("/nodes/enrol", json={"token": tok, "public_key": pub})
        assert r.status_code == 403, r.text
        assert "TLS" in r.json()["detail"]
        assert _signed_post(c, priv, "nd-0123456789abcdef", {}).status_code == 403
    # The same token still works over the TLS listener.
    with _client(monkeypatch, infra, pg_database) as c:
        r = c.post("/nodes/enrol", json={"token": tok, "public_key": pub})
        assert r.status_code == 201, r.text


def test_plain_listener_still_serves_this_computer(monkeypatch, infra, pg_database):
    """A NODE on the Coordinator's own computer may use the plain listener."""
    priv, pub = new_key()
    with _client(
        monkeypatch,
        infra,
        pg_database,
        node_tls_listener=False,
        client_host="127.0.0.1",
    ) as c:
        node = _enrol(c, pub)
        assert _signed_post(c, priv, node["node_key"], {}).status_code == 200


def test_enrolment_token_carries_the_authority_when_tls_is_set_up(
    monkeypatch, infra, pg_database, tmp_path
):
    pin = node_tls.init(tmp_path, ["10.8.0.1"])
    with _client(monkeypatch, infra, pg_database) as c:
        monkeypatch.setenv("NODE_TLS_DIR", str(tmp_path))
        body = c.post("/nodes/enrolment-tokens", headers=KEY, json={}).json()
        assert body["ca_pin"] == pin
        assert node_tls.split_join_token(body["join_token"]) == (
            body["token"],
            node_tls.ca_cert_der(tmp_path),
        )
        monkeypatch.delenv("NODE_TLS_DIR")
        body = c.post("/nodes/enrolment-tokens", headers=KEY, json={}).json()
        assert "join_token" not in body and "ca_pin" not in body


# =============================================================================
# Listing and revoking enrolment tokens (#337)
# =============================================================================
# The administrator sees the tokens made for NODEs that have not joined yet,
# and can revoke one, so a token that was sent to the wrong place, or is no
# longer needed, can't be used. A revoked token is refused at enrolment like
# a used or expired one. The token itself is never listed: only its hash is
# stored.
TOKEN_FIELDS = {
    "id",
    "role",
    "created_by",
    "created_at",
    "expires_at",
    "used_at",
    "used_by_node_key",
    "revoked_at",
    "revoked_by",
    "state",
}


def test_0011_adds_revocation_to_existing_tokens(pg_database, tmp_path):
    dsn = pg_database()
    upto10 = tmp_path / "m"
    upto10.mkdir()
    for p in sorted(INFRA.glob("*.sql")):
        if int(p.name[:4]) <= 10:
            (upto10 / p.name).write_text(p.read_text())
    sm.migrate(dsn, upto10, log=lambda *_: None)
    q(
        dsn,
        "INSERT INTO nettrades_node_enrolment_token (token_hash, expires_at)"
        " VALUES ('h', now() + interval '1 hour') RETURNING id",
    )
    (upto10 / "0011_enrolment_token_revoke.sql").write_text(
        (INFRA / "0011_enrolment_token_revoke.sql").read_text()
    )
    assert sm.migrate(dsn, upto10, log=lambda *_: None) == 1
    # Expand only: the existing token is kept, open, and not revoked.
    assert q(
        dsn, "SELECT revoked_at, revoked_by FROM nettrades_node_enrolment_token"
    ) == [(None, "")]


def test_tokens_are_listed_with_their_state_and_never_the_token(infra):
    _, pub = new_key()

    async def go(pool):
        open_tok, _ = await ne.create_token(pool, created_by="ann", ttl_seconds=600)
        used_tok, _ = await ne.create_token(pool, created_by="ann", ttl_seconds=600)
        await ne.enrol(
            pool, token=used_tok, public_key=pub, hostname="a", endpoint="10.44.0.7"
        )
        exp_tok, _ = await ne.create_token(pool, created_by="ann", ttl_seconds=600)
        async with pool.connection() as c:
            await c.execute(
                "UPDATE nettrades_node_enrolment_token"
                " SET expires_at = now() - interval '1 second' WHERE token_hash = %s",
                (ne.hash_token(exp_tok),),
            )
        rev_tok, _ = await ne.create_token(
            pool, created_by="ann", ttl_seconds=600, role="inference_server"
        )
        rows = await ne.list_tokens(pool, include_closed=True)
        rev_id = next(r["id"] for r in rows if r["role"] == "inference_server")
        assert await ne.revoke_token(pool, rev_id, revoked_by="bob") is True
        return (
            [open_tok, used_tok, exp_tok, rev_tok],
            await ne.list_tokens(pool),
            await ne.list_tokens(pool, include_closed=True),
        )

    tokens, open_rows, all_rows = run(infra, go)
    assert [r["state"] for r in open_rows] == ["open"]
    # Newest first.
    assert [r["state"] for r in all_rows] == ["revoked", "expired", "used", "open"]
    for r in all_rows:
        assert set(r) == TOKEN_FIELDS
    revoked = all_rows[0]
    assert revoked["revoked_by"] == "bob" and revoked["revoked_at"] is not None
    assert all_rows[2]["used_by_node_key"].startswith("nd-")
    text = json.dumps(all_rows, default=str)
    for t in tokens:
        assert t not in text and ne.hash_token(t) not in text


def test_a_revoked_token_cannot_enrol(infra):
    _, pub = new_key()

    async def go(pool):
        token, _ = await ne.create_token(pool, created_by="ann", ttl_seconds=600)
        (row,) = await ne.list_tokens(pool)
        assert await ne.revoke_token(pool, row["id"], revoked_by="ann") is True
        with pytest.raises(ne.EnrolmentError, match="invalid, used or expired"):
            await ne.enrol(
                pool, token=token, public_key=pub, hostname="a", endpoint="10.44.0.7"
            )

    run(infra, go)
    assert q(infra, "SELECT count(*) FROM nettrades_node_credential") == [(0,)]


def test_only_an_open_token_can_be_revoked(infra):
    _, pub = new_key()

    async def go(pool):
        token, _ = await ne.create_token(pool, created_by="ann", ttl_seconds=600)
        (row,) = await ne.list_tokens(pool)
        await ne.enrol(
            pool, token=token, public_key=pub, hostname="a", endpoint="10.44.0.7"
        )
        # Used: revoking it would change nothing; revoke the NODE instead.
        assert await ne.revoke_token(pool, row["id"], revoked_by="ann") is False
        other, _ = await ne.create_token(pool, created_by="ann", ttl_seconds=600)
        open_id = (await ne.list_tokens(pool))[0]["id"]
        assert await ne.revoke_token(pool, open_id, revoked_by="ann") is True
        assert await ne.revoke_token(pool, open_id, revoked_by="ann") is False
        assert await ne.revoke_token(pool, 999999, revoked_by="ann") is False

    run(infra, go)


def test_token_routes_list_and_revoke(monkeypatch, infra, pg_database):
    _, pub = new_key()
    with _client(monkeypatch, infra, pg_database) as c:
        made = c.post(
            "/nodes/enrolment-tokens",
            headers=KEY,
            json={"ttl_seconds": 600, "role": "inference_server"},
        )
        assert made.status_code == 201, made.text
        token, token_id = made.json()["token"], made.json()["id"]
        assert made.json()["role"] == "inference_server"

        r = c.get("/nodes/enrolment-tokens", headers=KEY)
        assert r.status_code == 200, r.text
        (row,) = r.json()["tokens"]
        assert row["id"] == token_id and row["state"] == "open"
        assert set(row) == TOKEN_FIELDS
        assert token not in r.text

        r = c.post(f"/nodes/enrolment-tokens/{token_id}/revoke", headers=KEY)
        assert r.status_code == 200, r.text
        assert r.json() == {"status": "revoked", "id": token_id}
        # Twice, or a token that isn't open: 404.
        assert (
            c.post(
                f"/nodes/enrolment-tokens/{token_id}/revoke", headers=KEY
            ).status_code
            == 404
        )
        assert c.get("/nodes/enrolment-tokens", headers=KEY).json()["tokens"] == []
        everything = c.get(
            "/nodes/enrolment-tokens?include_closed=true", headers=KEY
        ).json()["tokens"]
        assert [t["state"] for t in everything] == ["revoked"]

        r = c.post(
            "/nodes/enrol",
            json={"token": token, "public_key": pub, "hostname": "gpu-a"},
        )
        assert r.status_code == 401


def test_token_routes_need_an_operator(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        assert c.get("/nodes/enrolment-tokens").status_code == 401
        assert c.get("/nodes/enrolment-tokens", headers=LEGACY).status_code == 401
        assert c.post("/nodes/enrolment-tokens/1/revoke").status_code == 401
        assert (
            c.post("/nodes/enrolment-tokens/1/revoke", headers=LEGACY).status_code
            == 401
        )


def test_the_odoo_token_route_is_gone(monkeypatch, infra, pg_database):
    # GET /tokens listed Odoo gpu.registration.token records, which no
    # installer uses since GPU workers enrol with the Coordinator (#322).
    with _client(monkeypatch, infra, pg_database) as c:
        assert c.get("/tokens", headers=KEY).status_code == 404
