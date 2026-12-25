"""Issue #24: the Coordinator's own record of its nodes, in nettrades_infra.

NODEs and GPU workers enrol with the Coordinator and send it signed heartbeats
(ADR-047). After a restart the control plane still knows its nodes, and it
never asks Odoo for them.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

import node_store
import schema_migrate as sm

REPO = Path(__file__).resolve().parents[3]
INFRA = REPO / "deploy/docker/migrations/nettrades_infra"


def q(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        return c.execute(sql, args or None).fetchall()


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def test_0002_keeps_existing_rows_and_keys_them_by_their_odoo_id(pg_database, tmp_path):
    dsn = pg_database()
    only1 = tmp_path / "m"
    only1.mkdir()
    (only1 / "0001_baseline.sql").write_text((INFRA / "0001_baseline.sql").read_text())
    sm.migrate(dsn, only1, log=lambda *_: None)
    q(
        dsn,
        "INSERT INTO nettrades_rpc_node (odoo_node_id, hostname) VALUES (7, 'old') RETURNING id",
    )
    # Add 0002 alone: later migrations (0003, ...) have their own tests.
    (only1 / "0002_node_state.sql").write_text(
        (INFRA / "0002_node_state.sql").read_text()
    )
    assert sm.migrate(dsn, only1, log=lambda *_: None) == 1  # 0002 only
    assert q(
        dsn, "SELECT node_key, hostname, state, source FROM nettrades_rpc_node"
    ) == [("7", "old", "active", "odoo")]


def _pool(dsn):
    from psycopg_pool import AsyncConnectionPool

    return AsyncConnectionPool(dsn, min_size=1, max_size=2, open=False)


def run(coro_fn, dsn):
    async def main():
        pool = _pool(dsn)
        await pool.open(wait=True)
        try:
            return await coro_fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def test_heartbeat_and_load(infra):
    async def go(pool):
        # A node first seen through a heartbeat is registered.
        await node_store.record_heartbeat(
            pool, "spoke-x", vram_total_mb=8000, gpu_count=1, draining=False
        )
        # A heartbeat with zero VRAM keeps the known VRAM.
        await node_store.record_heartbeat(
            pool, "spoke-x", vram_total_mb=0, model_cached=True, draining=True
        )
        return await node_store.load_active(pool)

    (x,) = run(go, infra)
    assert (x["node_key"], x["vram_total_mb"], x["gpu_count"]) == ("spoke-x", 8000, 1)
    assert (x["model_cached"], x["draining"], x["source"]) == (True, True, "heartbeat")
    assert x["last_heartbeat"] is not None


def test_0021_keeps_copied_rows_and_makes_them_inactive(pg_database, tmp_path):
    dsn = pg_database()
    earlier = tmp_path / "m"
    earlier.mkdir()
    for f in sorted(INFRA.glob("*.sql")):
        if f.name < "0021":
            (earlier / f.name).write_text(f.read_text())
    sm.migrate(dsn, earlier, log=lambda *_: None)
    q(
        dsn,
        "INSERT INTO nettrades_rpc_node (node_key, hostname, source) VALUES "
        "('7', 'copied', 'odoo'), ('n1', 'enrolled', 'heartbeat') RETURNING id",
    )
    last = "0021_nodes_enrol_here.sql"
    (earlier / last).write_text((INFRA / last).read_text())
    assert sm.migrate(dsn, earlier, log=lambda *_: None) == 1
    assert q(
        dsn, "SELECT node_key, state FROM nettrades_rpc_node ORDER BY node_key"
    ) == [("7", "inactive"), ("n1", "active")]


def test_heartbeat_throttle_saves_first_changes_and_once_a_minute():
    t = node_store.HeartbeatThrottle(interval=60)
    s1 = t.signature(8000, 1, False, ["h:1"], False)
    assert t.due("n", 0, s1)
    t.saved("n", 0, s1)
    assert not t.due("n", 30, s1)  # same state within a minute
    assert t.due(
        "n", 30, t.signature(8000, 1, False, ["h:1"], True)
    )  # draining changed
    assert t.due("n", 60, s1)  # a minute later
    assert t.due("other", 30, s1)  # per node


class _FakeOdooProxy(BaseHTTPRequestHandler):
    nodes: list = []
    hits = 0

    def do_POST(self):
        type(self).hits += 1
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "result": type(self).nodes}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def odoo_proxy():
    srv = HTTPServer(("127.0.0.1", 0), _FakeOdooProxy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _FakeOdooProxy.hits = 0
    yield srv
    srv.shutdown()


def _start(monkeypatch, infra, ckpt, proxy_url):
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", ckpt)
    monkeypatch.setenv("ODOO_PROXY_URL", proxy_url)
    monkeypatch.setenv("ODOO_URL", proxy_url)
    monkeypatch.setenv("LANGGRAPH_API_KEY", "test-service-key-0123456789")
    # The scoped Odoo service user (#3): the node inventory copy reads Odoo
    # only with it.
    monkeypatch.setenv("ODOO_USER", "7")
    monkeypatch.setenv("ODOO_PASSWORD", "service-test-password")
    import app as app_module
    from node_health import get_health_monitor

    get_health_monitor()._nodes.clear()
    app_module._heartbeat_throttle = node_store.HeartbeatThrottle()
    return TestClient(
        app_module.app, raise_server_exceptions=False, client=("127.0.0.1", 40000)
    )


KEY = {"X-API-Key": "test-service-key-0123456789"}
# A shared secret isn't enough: only enrolled NODEs' signed heartbeats are
# accepted (ADR-047, #322).
HB = {"Authorization": "Bearer test-heartbeat-secret"}


def test_nodes_survive_a_restart_and_odoo_is_never_asked(
    monkeypatch, infra, pg_database, odoo_proxy
):
    async def seed(pool):
        await node_store.record_heartbeat(pool, "n1", vram_total_mb=8000, gpu_count=1)

    run(seed, infra)
    ckpt = pg_database()
    url = f"http://127.0.0.1:{odoo_proxy.server_port}"
    for _ in range(2):  # the second one is the restart
        with _start(monkeypatch, infra, ckpt, url) as c:
            nodes = c.get("/nodes", headers=KEY).json()["nodes"]
            assert [n["node_id"] for n in nodes] == ["n1"]
            # Only an enrolled NODE's signed heartbeat is accepted.
            for node_id in ("n1", 12):
                r = c.post(
                    "/nodes/heartbeat",
                    headers=HB,
                    json={"node_id": node_id, "vram_total_mb": 24000, "gpu_count": 1},
                )
                assert r.status_code in (401, 422)
    assert _FakeOdooProxy.hits == 0
    assert q(infra, "SELECT node_key, vram_total_mb FROM nettrades_rpc_node") == [
        ("n1", 8000)
    ]
