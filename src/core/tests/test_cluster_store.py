"""RPC clusters in nettrades_infra (issue #24): cluster_store.py, migration
0012, the /rpc-clusters API, and the scheduler and supervisor reading them
with no Odoo call.

Database tests use the pg_database fixture (conftest.py).
"""

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

import cluster_store as cs
import schema_migrate as sm
from conftest import REPO

INFRA = REPO / "deploy" / "docker" / "migrations" / "nettrades_infra"
CORE = REPO / "src" / "core"


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def run(dsn, coro_fn):
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=2, open=False)
        await pool.open(wait=True)
        try:
            return await coro_fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def add_node(dsn, key, *, role="rpc_worker", state="active", vram=8192, **kw):
    gpus = kw.get("gpus", [{"index": 0, "memory_mb": vram, "rpc_port": 50052}])
    last = kw.get("last_heartbeat", datetime.now(timezone.utc))
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(
            "INSERT INTO nettrades_rpc_node (node_key, hostname, role, endpoint, wg_ip,"
            " gpus, vram_total_mb, gpu_count, model_cached, state, source, last_heartbeat)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s, %s, 'enrolled', %s)",
            (
                key,
                f"host-{key}",
                role,
                kw.get("endpoint", ""),
                kw.get("wg_ip", f"10.100.0.{len(key)}"),
                json.dumps(gpus),
                vram,
                kw.get("model_cached", True),
                state,
                last,
            ),
        )


def q(dsn, sql, args=()):
    with psycopg.connect(dsn) as c:
        return c.execute(sql, args).fetchall()


# =============================================================================
# Validation (no database)
# =============================================================================
def test_validate_refuses_unknown_fields_and_bad_values():
    with pytest.raises(cs.Invalid, match="unknown field"):
        cs.validate({"name": "a", "allow_dynamo": True}, partial=False)
    with pytest.raises(cs.Invalid, match="name is required"):
        cs.validate({}, partial=False)
    with pytest.raises(cs.Invalid, match="true or false"):
        cs.validate({"allow_dynamo_fallback": "yes"}, partial=True)
    with pytest.raises(cs.Invalid, match="network"):
        cs.validate({"wireguard_mesh_subnet": "10.100.0.1/24"}, partial=True)
    with pytest.raises(cs.Invalid, match="letters, digits"):
        cs.validate({"external_api_provider": "https://u:p@x"}, partial=True)
    with pytest.raises(cs.Invalid, match="control character"):
        cs.validate({"name": "a\x1bb"}, partial=False)
    assert cs.validate(
        {"name": " Office ", "wireguard_mesh_subnet": "10.100.0.0/24"}, partial=False
    ) == {"name": "Office", "wireguard_mesh_subnet": "10.100.0.0/24"}


def test_scheduler_node_shape():
    ts = datetime(2026, 12, 24, 10, 0, 5, tzinfo=timezone.utc)
    n = cs.scheduler_node(
        {
            "node_key": "nd1",
            "hostname": "gpu-a",
            "wg_ip": None,
            "endpoint": "http://10.0.0.9:9000",
            "gpus": '[{"memory_mb": 4096}]',
            "vram_total_mb": 4096,
            "model_cached": True,
            "state": "active",
            "last_heartbeat": ts,
        }
    )
    assert n["id"] == "nd1" and n["name"] == "gpu-a"
    assert n["wireguard_ip"] == "10.0.0.9"
    assert n["gpus"] == [{"memory_mb": 4096}]
    assert n["compute_profile"] == {"model_cached": True, "vram_gb": 4.0}
    assert n["last_seen"] == "2026-12-24 10:00:05"


# =============================================================================
# The store (PostgreSQL)
# =============================================================================
def test_0012_keeps_a_worker_when_its_cluster_is_deleted(infra):
    with psycopg.connect(infra, autocommit=True) as c:
        c.execute("INSERT INTO nettrades_rpc_cluster (name) VALUES ('raw')")
    add_node(infra, "w1")
    with psycopg.connect(infra, autocommit=True) as c:
        c.execute("UPDATE nettrades_rpc_node SET cluster_id = 1 WHERE node_key='w1'")
        c.execute("DELETE FROM nettrades_rpc_cluster WHERE id = 1")
    assert q(infra, "SELECT node_key, cluster_id FROM nettrades_rpc_node") == [
        ("w1", None)
    ]


def test_create_list_update_delete(infra):
    async def go(pool):
        made = await cs.create(
            pool,
            {"name": "Office", "allow_dynamo_fallback": True},
            changed_by="prn_admin",
        )
        assert made["name"] == "Office" and made["allow_dynamo_fallback"] is True
        assert made["allow_marketplace_fallback"] is False
        assert made["members"] == [] and made["created_by"] == "prn_admin"
        with pytest.raises(cs.Conflict):
            await cs.create(pool, {"name": "office"}, changed_by="x")
        changed = await cs.update(
            pool,
            made["id"],
            {"allow_rpc_partial_fallback": True, "name": "Office 2"},
            changed_by="prn_b",
        )
        assert changed["allow_rpc_partial_fallback"] and changed["name"] == "Office 2"
        assert changed["changed_by"] == "prn_b"
        assert [c["id"] for c in await cs.list_clusters(pool)] == [made["id"]]
        with pytest.raises(cs.Invalid, match="nothing to change"):
            await cs.update(pool, made["id"], {}, changed_by="x")
        assert (await cs.delete(pool, made["id"], changed_by="prn_c"))["deleted"]
        with pytest.raises(cs.NotFound):
            await cs.get(pool, made["id"])
        return made["id"]

    cid = run(infra, go)
    log = q(
        infra,
        "SELECT action, changed_by FROM nettrades_rpc_cluster_change "
        "WHERE cluster_id = %s ORDER BY id",
        (cid,),
    )
    assert log == [("create", "prn_admin"), ("update", "prn_b"), ("delete", "prn_c")]


def test_external_failover_must_name_its_provider_and_model(infra):
    async def go(pool):
        with pytest.raises(cs.Invalid, match="external_api_provider"):
            await cs.create(
                pool, {"name": "c", "allow_external_api_fallback": True}, changed_by="x"
            )
        c = await cs.create(pool, {"name": "c"}, changed_by="x")
        with pytest.raises(cs.Invalid, match="external_api_model"):
            await cs.update(
                pool,
                c["id"],
                {"allow_external_api_fallback": True, "external_api_provider": "p"},
                changed_by="x",
            )
        ok = await cs.update(
            pool,
            c["id"],
            {
                "allow_external_api_fallback": True,
                "external_api_provider": "provider-a",
                "external_api_model": "model-a",
            },
            changed_by="x",
        )
        assert ok["allow_external_api_fallback"] is True

    run(infra, go)


def test_members_are_active_workers_in_one_cluster(infra):
    add_node(infra, "w1")
    add_node(infra, "w2")
    add_node(infra, "dyn", role="dynamo_worker")
    add_node(infra, "off", state="inactive")

    async def go(pool):
        a = await cs.create(pool, {"name": "a"}, changed_by="x")
        b = await cs.create(pool, {"name": "b"}, changed_by="x")
        assert (await cs.set_members(pool, a["id"], ["w1", "w2"], changed_by="x"))[
            "members"
        ] == ["w1", "w2"]
        with pytest.raises(cs.Conflict, match="w1"):
            await cs.set_members(pool, b["id"], ["w1"], changed_by="x")
        with pytest.raises(cs.Invalid, match="dyn"):
            await cs.set_members(pool, b["id"], ["dyn"], changed_by="x")
        with pytest.raises(cs.Invalid, match="off"):
            await cs.set_members(pool, b["id"], ["off"], changed_by="x")
        with pytest.raises(cs.NotFound, match="ghost"):
            await cs.set_members(pool, b["id"], ["ghost"], changed_by="x")
        with pytest.raises(cs.Invalid):
            await cs.set_members(pool, b["id"], "w1", changed_by="x")
        # A failed change changes nothing.
        assert (await cs.get(pool, b["id"]))["members"] == []
        # Leaving: w2 is dropped, w1 stays.
        assert (await cs.set_members(pool, a["id"], ["w1"], changed_by="x"))[
            "members"
        ] == ["w1"]
        assert (await cs.set_members(pool, b["id"], ["w2"], changed_by="x"))[
            "members"
        ] == ["w2"]
        await cs.delete(pool, a["id"], changed_by="x")

    run(infra, go)
    assert q(infra, "SELECT node_key FROM nettrades_rpc_node ORDER BY 1") == [
        ("dyn",),
        ("off",),
        ("w1",),
        ("w2",),
    ]


def test_scheduler_reads_and_spares(infra):
    add_node(infra, "w1", vram=8192)
    add_node(infra, "w2", vram=4096)
    add_node(infra, "w3", vram=4096)

    async def go(pool):
        c = await cs.create(pool, {"name": "a"}, changed_by="x")
        await cs.set_members(pool, c["id"], ["w1", "w2", "w3"], changed_by="x")
        with psycopg.connect(infra, autocommit=True) as conn:
            conn.execute(
                "UPDATE nettrades_rpc_node SET state='inactive' WHERE node_key='w3'"
            )
        cluster, nodes = await cs.read_for_scheduler(pool, c["id"])
        assert cluster["name"] == "a" and cluster["layer_assignment"] == {}
        assert [n["id"] for n in nodes] == ["w1", "w2"]
        spares = await cs.spare_candidates(pool, c["id"], ["w1"])
        assert [n["id"] for n in spares] == ["w2"]
        await cs.save_assignment(pool, c["id"], {"w1:50052": {"share": 1.0}})
        cluster, _ = await cs.read_for_scheduler(pool, c["id"])
        assert cluster["layer_assignment"] == {"w1:50052": {"share": 1.0}}
        assert await cs.active_vram_mb(pool, "rpc_worker") == 12288
        cid, policy = await cs.failover_policy(pool)
        assert cid == c["id"] and policy == cs.off_policy()

    run(infra, go)


def test_no_cluster_means_every_failover_off(infra):
    assert run(infra, cs.failover_policy) == (None, cs.off_policy())


def test_pool_must_be_configured():
    cs.configure(None)
    with pytest.raises(cs.Unavailable):
        cs.pool()


# =============================================================================
# The scheduler and the supervisor read nettrades_infra, never Odoo
# =============================================================================
def test_scheduler_and_supervisor_make_no_cluster_call_to_odoo():
    # app.py's copy of the old node inventory (NETTRADES_ODOO_NODE_IMPORT)
    # is separate from clusters and leaves with the last Odoo dependency.
    for name, models in (
        ("rpc_scheduler.py", ("gpu.cluster", "gpu.node")),
        ("supervisor.py", ("gpu.cluster", "gpu.node")),
        ("app.py", ("gpu.cluster",)),
    ):
        src = (CORE / name).read_text()
        for model in models:
            calls = [
                line.strip()
                for line in src.splitlines()
                if f'"{model}"' in line and not line.strip().startswith("#")
            ]
            assert calls == [], (name, model, calls)
    sched = (CORE / "rpc_scheduler.py").read_text()
    assert "_odoo_rpc" not in sched and "odoo_service_user" not in sched


def test_scheduler_uses_the_store(infra, monkeypatch):
    import rpc_scheduler

    add_node(infra, "w1", vram=16384)
    add_node(infra, "w2", vram=16384)

    async def go(pool):
        cs.configure(pool)
        try:
            c = await cs.create(pool, {"name": "a"}, changed_by="x")
            await cs.set_members(pool, c["id"], ["w1", "w2"], changed_by="x")
            sched = rpc_scheduler.RPCScheduler()
            cluster, nodes = await sched.read_cluster_and_nodes(c["id"])
            assert [n["id"] for n in nodes] == ["w1", "w2"]
            await sched.persist_assignment(c["id"], {"k": 1})
            spare = await sched._find_warm_spare(
                cluster, [nodes[0]], 16384, exclude_node_ids=["w9"]
            )
            assert spare is not None and spare["id"] == "w2"
            # Nothing excluded and nothing surviving: refuse, never "any".
            assert (
                await sched._find_warm_spare(cluster, [], 16384, exclude_node_ids=[])
                is None
            )
            with pytest.raises(rpc_scheduler.RPCSchedulerError, match="not found"):
                await sched.read_cluster_and_nodes(c["id"] + 100)
            return c["id"]
        finally:
            cs.configure(None)

    cid = run(infra, go)
    assert q(
        infra, "SELECT layer_assignment FROM nettrades_rpc_cluster WHERE id=%s", (cid,)
    ) == [({"k": 1},)]


def test_scheduler_without_the_database_is_an_error_not_a_crash():
    import rpc_scheduler

    cs.configure(None)
    sched = rpc_scheduler.RPCScheduler()
    with pytest.raises(rpc_scheduler.RPCSchedulerError, match="nettrades_infra"):
        asyncio.run(sched.read_cluster_and_nodes(1))
    assert asyncio.run(sched.pre_generation_check(1)) is False


def test_supervisor_reads_the_policy_from_the_store(infra, monkeypatch):
    import supervisor

    add_node(infra, "dyn", role="dynamo_worker", vram=24576)

    async def go(pool):
        cs.configure(pool)
        try:
            c = await cs.create(
                pool,
                {"name": "a", "allow_dynamo_fallback": True},
                changed_by="x",
            )
            hw = await supervisor._get_available_hardware(1)
            assert hw["rpc_cluster_id"] == c["id"]
            assert hw["fallback_policy"]["allow_dynamo_fallback"] is True
            assert hw["fallback_policy"]["allow_marketplace_fallback"] is False
            assert hw["dynamo_vram_mb"] == 24576
        finally:
            cs.configure(None)

    run(infra, go)


def test_supervisor_without_the_database_keeps_every_failover_off():
    import supervisor

    cs.configure(None)
    hw = asyncio.run(supervisor._get_available_hardware(1))
    assert hw["rpc_cluster_id"] is None
    assert not any(hw["fallback_policy"][f] for f in cs.FALLBACK_FLAGS)
