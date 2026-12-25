"""RPC clusters in nettrades_infra (issues #24 and #480): cluster_store.py,
migrations 0012 and 0018, and the supervisor reading them with no Odoo call.
The scheduler has its own tests (test_rpc_scheduler.py).

Database tests use the pg_database fixture (conftest.py).
"""

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

import cluster_models
import cluster_store as cs
import gguf_files as gguf
import schema_migrate as sm
from conftest import REPO

INFRA = REPO / "deploy" / "docker" / "migrations" / "nettrades_infra"
CORE = REPO / "src" / "core"


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


@pytest.fixture
def models(tmp_path, monkeypatch):
    """The Coordinator's models folder, with two models."""
    monkeypatch.setattr(cluster_models, "FOLDER", tmp_path)
    gguf.write(tmp_path / "big.gguf", size_mb=1000)
    gguf.write(tmp_path / "small.gguf", size_mb=100)
    return tmp_path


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


def test_validate_the_model():
    for bad in ("two words", "a" * 201, "<b>", "x\n", 7, ["x"]):
        with pytest.raises(cs.Invalid, match="model may hold"):
            cs.validate({"model": bad}, partial=True)
    with pytest.raises(cs.Invalid, match="model_file must be"):
        cs.validate({"model_file": 7}, partial=True)
    # Whether it runs, and what runs where, nobody writes directly.
    for field in ("running", "layer_assignment"):
        with pytest.raises(cs.Invalid, match="unknown field"):
            cs.validate({field: True}, partial=True)
    assert cs.validate(
        {"model": "acme-assistant@v3", "model_file": None}, partial=True
    ) == {"model": "acme-assistant@v3", "model_file": ""}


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


def test_workers_and_the_assignment(infra):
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
            conn.execute(
                "UPDATE nettrades_rpc_node SET hostname='' WHERE node_key='w2'"
            )
        # The active ones, with a name to show.
        assert await cs.workers(pool, c["id"]) == [
            {"node_key": "w1", "name": "host-w1", "vram_total_mb": 8192},
            {"node_key": "w2", "name": "w2", "vram_total_mb": 4096},
        ]
        assert c["layer_assignment"] == {}
        await cs.save_assignment(pool, c["id"], {"w1:50052": {"share": 1.0}})
        assert (await cs.get(pool, c["id"]))["layer_assignment"] == {
            "w1:50052": {"share": 1.0}
        }
        assert await cs.active_vram_mb(pool, "rpc_worker") == 12288
        cid, policy = await cs.failover_policy(pool)
        assert cid == c["id"] and policy == cs.off_policy()

    run(infra, go)


# -----------------------------------------------------------------------------
# The cluster's model, and whether it runs (#480)
# -----------------------------------------------------------------------------
def test_a_cluster_gets_its_model_from_a_file(infra, models):
    async def go(pool):
        c = await cs.create(
            pool, {"name": "a", "model_file": "big.gguf"}, changed_by="x"
        )
        assert (c["model_file"], c["model"], c["running"]) == (
            "big.gguf",
            "big",
            False,
        )

        async def change(**spec):
            now = await cs.update(pool, c["id"], spec, changed_by="x")
            return now["model_file"], now["model"]

        # The organisation's own name for it.
        assert await change(model="acme-assistant@v3") == (
            "big.gguf",
            "acme-assistant@v3",
        )
        # The same file keeps the name; another one brings its own, so one
        # name never stands for two models by accident.
        assert await change(model_file="big.gguf") == ("big.gguf", "acme-assistant@v3")
        assert await change(model_file="small.gguf") == ("small.gguf", "small")
        assert await change(model_file="big.gguf", model="b") == ("big.gguf", "b")
        # Other changes leave it alone; an empty name is the file's again.
        assert await change(name="other") == ("big.gguf", "b")
        assert await change(model="") == ("big.gguf", "big")
        with pytest.raises(cs.Invalid, match="no file gone.gguf"):
            await change(model_file="gone.gguf")
        with pytest.raises(cs.Invalid, match="not valid"):
            await change(model_file="../big.gguf")
        assert await change(model_file="") == ("", "")
        with pytest.raises(cs.Invalid, match="model_file"):
            await change(model="only-a-name")
        with pytest.raises(cs.Invalid, match="model_file"):
            await cs.create(pool, {"name": "b", "model": "m"}, changed_by="x")

    run(infra, go)
    (detail,) = q(
        infra,
        "SELECT detail FROM nettrades_rpc_cluster_change WHERE action = 'create'",
    )[0]
    assert detail == {"name": "a", "model_file": "big.gguf", "model": "big"}


def test_one_cluster_runs_and_only_with_a_model(infra, models):
    async def go(pool):
        a = await cs.create(pool, {"name": "a"}, changed_by="x")
        b = await cs.create(
            pool, {"name": "b", "model_file": "big.gguf"}, changed_by="x"
        )
        assert await cs.running_cluster(pool) is None
        with pytest.raises(cs.Conflict, match="choose the cluster's model first"):
            await cs.set_running(pool, a["id"], True, changed_by="prn_a")
        with pytest.raises(cs.NotFound):
            await cs.set_running(pool, 999, True, changed_by="prn_a")
        on = await cs.set_running(pool, b["id"], True, changed_by="prn_a")
        assert on["running"] is True and on["changed_by"] == "prn_a"
        assert await cs.running_cluster(pool) == on
        # The failover settings that count are those of the one that runs.
        await cs.update(pool, b["id"], {"allow_dynamo_fallback": True}, changed_by="x")
        cid, policy = await cs.failover_policy(pool)
        assert (cid, policy["allow_dynamo_fallback"]) == (b["id"], True)

        await cs.update(pool, a["id"], {"model_file": "small.gguf"}, changed_by="x")
        with pytest.raises(cs.Conflict, match="the cluster b is running"):
            await cs.set_running(pool, a["id"], True, changed_by="x")
        # Its model can be changed while it runs, but not taken away.
        with pytest.raises(cs.Conflict, match="stop the cluster"):
            await cs.update(pool, b["id"], {"model_file": ""}, changed_by="x")
        now = await cs.update(
            pool, b["id"], {"model_file": "small.gguf"}, changed_by="x"
        )
        assert (now["running"], now["model"]) == (True, "small")

        off = await cs.set_running(pool, b["id"], False, changed_by="prn_b")
        assert off["running"] is False
        assert (await cs.set_running(pool, a["id"], True, changed_by="x"))["running"]
        await cs.delete(pool, a["id"], changed_by="x")
        assert await cs.running_cluster(pool) is None
        return b["id"]

    cid = run(infra, go)
    log = q(
        infra,
        "SELECT action, changed_by, detail FROM nettrades_rpc_cluster_change"
        " WHERE cluster_id = %s AND action IN ('start', 'stop') ORDER BY id",
        (cid,),
    )
    assert log == [
        ("start", "prn_a", {"model": "big"}),
        ("stop", "prn_b", {"model": "small"}),
    ]


def test_two_starts_at_the_same_moment(infra, models):
    """The one that comes second is refused, not a crash."""

    async def go(pool):
        ids = [
            (
                await cs.create(
                    pool, {"name": n, "model_file": "big.gguf"}, changed_by="x"
                )
            )["id"]
            for n in ("a", "b")
        ]
        results = await asyncio.gather(
            *(cs.set_running(pool, i, True, changed_by="x") for i in ids),
            return_exceptions=True,
        )
        kinds = sorted(type(r).__name__ for r in results)
        assert kinds == ["Conflict", "dict"], results
        assert (await cs.running_cluster(pool)) is not None

    for _ in range(5):
        run(infra, go)
        with psycopg.connect(infra, autocommit=True) as c:
            c.execute("DELETE FROM nettrades_rpc_cluster")


def test_the_database_itself_keeps_the_rules(infra):
    with psycopg.connect(infra, autocommit=True) as c:
        for columns, values in (
            ("name, model", "'a', 'm'"),
            ("name, model_file", "'a', 'm.gguf'"),
            ("name, running", "'a', true"),
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                c.execute(
                    f"INSERT INTO nettrades_rpc_cluster ({columns}) VALUES ({values})"
                )
        run_it = (
            "INSERT INTO nettrades_rpc_cluster (name, model, model_file, running)"
            " VALUES (%s, 'm', 'm.gguf', true)"
        )
        c.execute(run_it, ("a",))
        with pytest.raises(psycopg.errors.UniqueViolation):
            c.execute(run_it, ("b",))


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
