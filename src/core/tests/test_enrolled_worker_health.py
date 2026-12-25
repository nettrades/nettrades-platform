"""A NODE that joined with a token stays healthy while it sends heartbeats
(#470).

Such a NODE's record holds the address of its worker ("10.0.0.5"), not the
URL of a server that could be asked for /health. The health monitor must go
by its heartbeats, also after the inventory refresh, which runs each minute,
has given the monitor that address.
"""

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import app
import node_health
import node_store


def _refresh(monitor, monkeypatch, **row):
    """What the Coordinator does each minute: read its NODEs, tell the monitor."""
    row = {
        "node_key": "nd-0123456789abcdef",
        "hostname": "gpu-a",
        "role": "rpc_worker",
        "endpoint": "10.0.0.5",
        "vram_total_mb": 24576,
        "gpu_count": 1,
        "model_cached": False,
        "rpc_backends": ["10.0.0.5:50052"],
    } | row

    async def load_active(pool):
        return [row]

    monkeypatch.setenv("NETTRADES_ODOO_NODE_IMPORT", "off")
    monkeypatch.setattr(node_store, "load_active", load_active)
    monkeypatch.setattr(app, "get_health_monitor", lambda: monitor)
    asyncio.run(app._load_node_inventory_into_monitor(SimpleNamespace()))
    return row["node_key"]


def test_a_worker_that_reports_stays_healthy(monkeypatch):
    monitor = node_health.NodeHealthMonitor()
    lost = []

    async def tell(node):
        lost.append(node.node_id)

    monitor.on_node_unhealthy(tell)
    key = _refresh(monitor, monkeypatch)
    for _ in range(6):  # a minute: a heartbeat and a look every 10 seconds
        monitor.record_heartbeat(key, vram_total_mb=24576, gpu_count=1)
        asyncio.run(monitor._probe_all())
        assert monitor.is_node_healthy(key)
    assert lost == []


def test_a_worker_that_no_longer_reports_is_offline(monkeypatch):
    monitor = node_health.NodeHealthMonitor()
    lost = []

    async def tell(node):
        lost.append(node.node_id)

    monitor.on_node_unhealthy(tell)
    key = _refresh(monitor, monkeypatch)
    monitor.record_heartbeat(key, vram_total_mb=24576, gpu_count=1)
    asyncio.run(monitor._probe_all())
    monitor._nodes[key].last_heartbeat -= timedelta(seconds=31)
    asyncio.run(monitor._probe_all())
    assert not monitor.is_node_healthy(key)
    assert lost == [key]


def test_a_server_with_a_url_is_still_asked(monkeypatch):
    """A heartbeat doesn't stand in for a server that doesn't answer."""
    monitor = node_health.NodeHealthMonitor()
    asked = []

    async def no_answer(node):
        asked.append(node.endpoint)
        return False

    monkeypatch.setattr(monitor, "_probe_node", no_answer)
    key = _refresh(monitor, monkeypatch, endpoint="http://10.0.0.9:8001")
    for _ in range(3):
        monitor.record_heartbeat(key, vram_total_mb=24576, gpu_count=1)
        asyncio.run(monitor._probe_all())
    assert asked == ["http://10.0.0.9:8001"] * 3
    assert not monitor.is_node_healthy(key)
