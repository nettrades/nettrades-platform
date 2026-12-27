"""The administrator chooses an RPC cluster's model, starts it and stops it
through the API (#480): the real app against fresh databases, with the
computers' heartbeats and the engine's answers from the test.
"""

import time

import httpx
import pytest

import cluster_engine as ce
import cluster_models
import gguf_files as gguf
import node_health
from test_cluster_store import add_node
from test_identity_access import KEY, bearer, coordinator, invite, token  # noqa: F401

SERVICE = {"X-API-Key": KEY}


@pytest.fixture
def office(coordinator, tmp_path, monkeypatch):  # noqa: F811
    """A Coordinator with two models and two GPU workers that are online."""
    client, infra = coordinator
    folder = tmp_path / "models"
    monkeypatch.setattr(cluster_models, "FOLDER", folder)
    gguf.write(folder / "acme-v3.gguf", size_mb=1000)
    gguf.write(folder / "small.gguf", size_mb=100)
    (folder / "broken.gguf").write_text("no model")
    order = tmp_path / "rpc.env"
    order.write_text("RPC_BACKENDS=\n")
    monkeypatch.setattr(ce, "ORDER_FILE", order)

    class Office:
        engine = ce.State(ce.STARTING)
        monitor = node_health.NodeHealthMonitor()

    async def look(client=None):
        now = ce.ordered()
        if not now.workers:
            return ce.State()
        return ce.State(
            **{**vars(Office.engine), "model": now.model, "since": now.since}
        )

    monkeypatch.setattr(ce, "look", look)
    monkeypatch.setattr("rpc_scheduler.get_health_monitor", lambda: Office.monitor)
    for n, key in enumerate(("w1", "w2"), start=1):
        add_node(infra, key, vram=800)
        Office.monitor.register_node(key, f"pc-{key}", "rpc_worker", "")
        Office.monitor.record_heartbeat(
            key,
            vram_total_mb=800,
            gpu_count=1,
            rpc_backends=[f"10.0.0.{n}:50052"],
            per_gpu_vram_mb=[800],
        ).is_healthy = True
    invite(infra, "adam", "admin")
    invite(infra, "olga", "operator")
    invite(infra, "mia", "member")
    Office.client = client
    Office.admin = bearer(token("adam"))
    Office.operator = bearer(token("olga"))
    Office.member = bearer(token("mia"))
    return Office


def make(o, **spec):
    r = o.client.post("/rpc-clusters", headers=o.admin, json={"name": "office", **spec})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r = o.client.put(
        f"/rpc-clusters/{cid}/members",
        headers=o.admin,
        json={"node_keys": ["w1", "w2"]},
    )
    assert r.status_code == 200, r.text
    return f"/rpc-clusters/{cid}"


def test_the_models_a_cluster_can_run(office):
    o = office
    r = o.client.get("/rpc-models", headers=o.operator)
    assert r.status_code == 200, r.text
    assert [(m["file"], m["needs_mb"]) for m in r.json()["models"]] == [
        ("acme-v3.gguf", 1150),
        ("small.gguf", 115),
    ]
    assert r.json()["unusable"] == [
        {"file": "broken.gguf", "why_not": "this is not a GGUF model file"}
    ]
    assert o.client.get("/rpc-models", headers=o.member).status_code == 403
    assert o.client.get("/rpc-models").status_code == 401


def test_from_choosing_the_model_to_the_running_cluster(office):
    o = office
    url = make(o)
    r = o.client.post(f"{url}/start", headers=o.admin)
    assert r.status_code == 409
    assert r.json()["detail"] == {"error": "choose the cluster's model first"}

    body = {"model_file": "acme-v3.gguf", "model": "acme-assistant@v3"}
    r = o.client.patch(url, headers=o.admin, json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["model"], r.json()["running"]) == ("acme-assistant@v3", False)
    assert r.json()["engine"]["state"] == "off"
    assert r.json()["memory_mb"] == 1600

    begun = time.time()
    r = o.client.post(f"{url}/start", headers=o.admin)
    assert r.status_code == 202, r.text
    now = r.json()
    assert (now["running"], now["engine"]["state"]) == (True, "starting")
    assert now["engine"]["since"] >= begun
    assert [c["in_use"] for c in now["computers"]] == [True, True]
    assert now["changed_by"].startswith("prn_")
    assert ce.ordered().workers == ("10.0.0.1:50052", "10.0.0.2:50052")

    o.engine = ce.State(ce.READY, places=4, context_tokens=8192)
    now = o.client.get(url, headers=o.operator).json()
    assert now["engine"]["state"] == "ready" and now["engine"]["places"] == 4
    seen = o.client.get("/rpc-clusters", headers=o.operator).json()
    [listed] = seen["clusters"]
    assert seen["may_change"] is False
    for who in (o.admin, SERVICE):
        assert o.client.get("/rpc-clusters", headers=who).json()["may_change"]
    assert listed["engine"]["state"] == "ready"
    # The Launcher's Cluster tab reads the same, with the service key.
    r = o.client.get(url.replace("/rpc-clusters", "/cluster"), headers=SERVICE)
    assert r.json()["cluster"]["engine"]["context_tokens"] == 8192

    r = o.client.post(f"{url}/stop", headers=o.admin)
    assert r.status_code == 200, r.text
    assert (r.json()["running"], r.json()["engine"]["state"]) == (False, "off")
    assert ce.ordered().workers == ()


def test_changes_reach_the_engine_at_once(office):
    o = office
    url = make(o, model_file="acme-v3.gguf")
    assert o.client.post(f"{url}/start", headers=o.admin).status_code == 202
    # A Coordinator that has just started waits for the computers to report.
    # This one has been there for a while.
    import rpc_scheduler

    rpc_scheduler.get_scheduler()._started -= 1000
    r = o.client.patch(url, headers=o.admin, json={"model_file": "small.gguf"})
    assert r.status_code == 200, r.text
    assert (ce.ordered().file, ce.ordered().model) == ("small.gguf", "small")
    r = o.client.put(f"{url}/members", headers=o.admin, json={"node_keys": ["w2"]})
    assert r.status_code == 200, r.text
    assert ce.ordered().workers == ("10.0.0.2:50052",)
    # One computer can't hold the larger model: the smaller one stays.
    r = o.client.patch(url, headers=o.admin, json={"model_file": "acme-v3.gguf"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error"] == (
        "acme-v3.gguf needs 1.2 GB of graphics memory."
        " The cluster's computers have 0.7 GB together."
    )
    assert o.client.get(url, headers=o.operator).json()["model"] == "small"
    assert ce.ordered().file == "small.gguf"
    assert o.client.delete(url, headers=o.admin).status_code == 200
    assert ce.ordered().workers == ()


def test_what_is_refused(office):
    o = office
    url = make(o, model_file="small.gguf")
    for method, path in (
        ("POST", f"{url}/start"),
        ("POST", f"{url}/stop"),
        ("PATCH", url),
    ):
        for who in (o.operator, o.member):
            r = o.client.request(method, path, headers=who, json={})
            assert r.status_code == 403, (method, path, r.status_code)
        assert o.client.request(method, path, json={}).status_code == 401
    for path in ("/rpc-clusters/999/start", "/rpc-clusters/999/stop"):
        assert o.client.post(path, headers=o.admin).status_code == 404
    for body in (
        {"model_file": "none.gguf"},
        {"model_file": "broken.gguf"},
        {"model_file": "../rpc.env"},
        {"model": "two words"},
        {"running": True},
    ):
        r = o.client.patch(url, headers=o.admin, json=body)
        assert r.status_code == 422, (body, r.text)
    # The cluster that runs keeps the engine to itself.
    assert o.client.post(f"{url}/start", headers=o.admin).status_code == 202
    r = o.client.post(
        "/rpc-clusters",
        headers=o.admin,
        json={"name": "second", "model_file": "small.gguf"},
    )
    second = f"/rpc-clusters/{r.json()['id']}"
    r = o.client.post(f"{second}/start", headers=o.admin)
    assert r.status_code == 409


def test_the_old_way_to_start_it_is_gone(office):
    o = office
    r = o.client.post("/rpc/relaunch", headers=SERVICE, json={"cluster_id": 1})
    assert r.status_code == 404


def test_looking_after_the_engine_does_not_fill_the_log(office, caplog):
    """The Coordinator asks its engine every second. httpx would write a line
    for each request."""
    caplog.set_level("INFO")
    network = httpx.MockTransport(lambda request: httpx.Response(200))
    with httpx.Client(transport=network) as client:
        client.get("http://llama-rpc-master:8083/")
    assert [r for r in caplog.records if r.name.startswith("httpx")] == []
