"""Issue #24: the Coordinator's own record of its nodes, in nettrades_infra.

With Odoo stopped, or after a restart, the control plane must still know its
nodes and save their heartbeats. Odoo's gpu.node is copied in read-only while
Odoo answers (NODEs still register there until enrolment moves, M2).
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


def test_inventory_copy_heartbeat_and_load(infra):
    async def go(pool):
        await node_store.upsert_inventory(
            pool,
            [
                {
                    "node_key": "1",
                    "hostname": "a",
                    "role": "rpc_worker",
                    "gpus": [{"memory_mb": 16000}],
                    "vram_total_mb": 16000,
                    "gpu_count": 1,
                    "rpc_backends": ["10.0.0.1:50052"],
                },
                {
                    "node_key": "2",
                    "hostname": "b",
                    "role": "dynamo_worker",
                    "endpoint": "http://b:8001",
                },
            ],
        )
        # A node first seen through a heartbeat is registered.
        await node_store.record_heartbeat(
            pool, "spoke-x", vram_total_mb=8000, gpu_count=1, draining=False
        )
        # Odoo no longer lists node 2: inactive, not deleted; heartbeat nodes untouched.
        await node_store.upsert_inventory(pool, [{"node_key": "1", "hostname": "a"}])
        # A heartbeat with zero VRAM keeps the known VRAM.
        await node_store.record_heartbeat(
            pool, "spoke-x", vram_total_mb=0, model_cached=True, draining=True
        )
        return await node_store.load_active(pool)

    rows = run(go, infra)
    assert [r["node_key"] for r in rows] == ["1", "spoke-x"]
    x = next(r for r in rows if r["node_key"] == "spoke-x")
    assert (x["vram_total_mb"], x["model_cached"], x["draining"], x["source"]) == (
        8000,
        True,
        True,
        "heartbeat",
    )
    assert x["last_heartbeat"] is not None
    assert q(infra, "SELECT state FROM nettrades_rpc_node WHERE node_key = '2'") == [
        ("inactive",)
    ]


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
    monkeypatch.setenv("LANGGRAPH_HEARTBEAT_SECRET", "test-heartbeat-secret")
    # These nodes send the shared-secret heartbeat (spoke-agent.py), from
    # this computer: NODE routes on the plain listener answer loopback only.
    monkeypatch.setenv("NODE_LEGACY_HEARTBEAT", "on")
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
HB = {"Authorization": "Bearer test-heartbeat-secret"}


def test_nodes_survive_odoo_stopping_and_a_restart(
    monkeypatch, infra, pg_database, odoo_proxy
):
    _FakeOdooProxy.nodes = [
        {
            "id": 11,
            "hostname": "gpu-a",
            "endpoint": "",
            "wireguard_ip": "10.8.0.11",
            "gpus": [{"memory_mb": 24000}],
            "compute_profile": {},
            "inference_capability": "rpc_worker",
        }
    ]
    ckpt = pg_database()
    url = f"http://127.0.0.1:{odoo_proxy.server_port}"
    # 1. Odoo answers: its node is copied into nettrades_infra.
    with _start(monkeypatch, infra, ckpt, url) as c:
        assert _FakeOdooProxy.hits >= 1
        assert [n["node_id"] for n in c.get("/nodes", headers=KEY).json()["nodes"]] == [
            "11"
        ]
        r = c.post(
            "/nodes/heartbeat",
            headers=HB,
            json={"node_id": 11, "vram_total_mb": 24000, "gpu_count": 1},
        )
        assert r.status_code == 200
    assert q(infra, "SELECT node_key, source FROM nettrades_rpc_node") == [
        ("11", "odoo")
    ]
    assert q(
        infra,
        "SELECT last_heartbeat IS NOT NULL FROM nettrades_rpc_node WHERE node_key='11'",
    ) == [(True,)]

    # 2. Odoo stopped, Coordinator restarted: the node is still known and its
    #    heartbeat is saved; a node no operator registered is refused, and
    #    nothing is saved for it.
    with _start(monkeypatch, infra, ckpt, "http://127.0.0.1:9") as c:
        assert [n["node_id"] for n in c.get("/nodes", headers=KEY).json()["nodes"]] == [
            "11"
        ]
        r = c.post(
            "/nodes/heartbeat",
            headers=HB,
            json={"node_id": 11, "vram_total_mb": 24000, "gpu_count": 1},
        )
        assert r.status_code == 200
        r = c.post(
            "/nodes/heartbeat",
            headers=HB,
            json={"node_id": 12, "vram_total_mb": 8000, "gpu_count": 1},
        )
        assert r.status_code == 403
        assert sorted(
            n["node_id"] for n in c.get("/nodes", headers=KEY).json()["nodes"]
        ) == ["11"]
    assert sorted(q(infra, "SELECT node_key, source FROM nettrades_rpc_node")) == [
        ("11", "odoo"),
    ]


def test_nothing_is_written_to_odoo(monkeypatch, infra, pg_database, odoo_proxy):
    seen = []
    orig = _FakeOdooProxy.do_POST

    def spy(self):
        n = int(self.headers.get("Content-Length", 0))
        seen.append(json.loads(self.rfile.read(n)))
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": []}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    monkeypatch.setattr(_FakeOdooProxy, "do_POST", spy)
    with _start(
        monkeypatch, infra, pg_database(), f"http://127.0.0.1:{odoo_proxy.server_port}"
    ):
        pass
    methods = {(m["params"]["args"][3], m["params"]["args"][4]) for m in seen}
    assert methods == {("gpu.node", "search_read")}


@pytest.mark.parametrize(
    "env", [{"NETTRADES_ODOO_NODE_IMPORT": "off"}, {"USE_ODOO_PROXY": "false"}]
)
def test_odoo_copy_can_be_switched_off(
    monkeypatch, infra, pg_database, odoo_proxy, env
):
    # Odoo is being removed from the Coordinator: with the copy off, Odoo is
    # never contacted, and the saved nodes are still loaded.
    for k, v in env.items():
        monkeypatch.setenv(k, v)

    async def seed(pool):
        await node_store.record_heartbeat(pool, "n1", vram_total_mb=8000, gpu_count=1)

    run(seed, infra)
    with _start(
        monkeypatch, infra, pg_database(), f"http://127.0.0.1:{odoo_proxy.server_port}"
    ) as c:
        assert [n["node_id"] for n in c.get("/nodes", headers=KEY).json()["nodes"]] == [
            "n1"
        ]
    assert _FakeOdooProxy.hits == 0
