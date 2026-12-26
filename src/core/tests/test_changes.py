"""#275: changes reach every replica at once, and one audit view.

Covered here, with a real database:
  - two real Coordinator processes on one database: a mode change, a provider
    switched off and a revoked NODE on one are applied by the other within a
    second;
  - the listener: connects again after a break and then reads everything;
    several changes in a row are one reading; a failed reading doesn't end it;
    without it the time of each setting still bounds the delay;
  - the audit view: every change table is in it; pages without gaps or
    repetition, also while changes are made; filters; who may read it;
  - who made a token for a NODE, let it in and revoked it is recorded.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

import audit
import changes
import node_enrolment as ne
import schema_migrate as sm
import test_application_keys as keys
import test_node_enrolment as nodes
from test_application_keys import SERVICE, bearer, execute, new_key, rows, sign_in

coordinator = keys.coordinator
KEY = {"X-API-Key": keys.SERVICE_KEY}


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, keys.INFRA, log=lambda *_: None)
    return dsn


# -----------------------------------------------------------------------------
# Two replicas
# -----------------------------------------------------------------------------
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def replicas(infra, pg_database, tmp_path):
    """Two Coordinators, each a process of its own, on the same databases."""
    checkpoints = pg_database()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "INFRA_DATABASE_URL": infra,
        "CHECKPOINT_DATABASE_URL": checkpoints,
        "ODOO_URL": "http://127.0.0.1:9",
        "ODOO_PROXY_URL": "http://127.0.0.1:9",
        "LANGGRAPH_API_KEY": keys.SERVICE_KEY,
        "ENVIRONMENT": "production",
    }
    ports = [free_port(), free_port()]
    started, logs = [], []
    try:
        for port in ports:
            log = open(tmp_path / f"{port}.log", "w+")
            logs.append(log)
            started.append(
                subprocess.Popen(
                    [sys.executable, "-m", "uvicorn", "app:app", "--host"]
                    + ["127.0.0.1", "--port", str(port)],
                    cwd=Path(__file__).parents[1],
                    env=env,
                    stdout=log,
                    stderr=log,
                )
            )
        clients = [httpx.Client(base_url=f"http://127.0.0.1:{p}") for p in ports]
        end = time.monotonic() + 60
        for client, log, process in zip(clients, logs, started):
            while True:
                running = process.poll() is None and time.monotonic() < end
                assert running, Path(log.name).read_text()[-3000:]
                try:
                    if client.get("/ready").json().get("changes") == "listening":
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
        yield clients
    finally:
        for process in started:
            process.send_signal(signal.SIGTERM)
        for process in started:
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()


def seconds_until(seen, within=10):
    began = time.monotonic()
    while not seen():
        assert time.monotonic() - began < within, "the other replica never saw it"
        time.sleep(0.01)
    return time.monotonic() - began


def test_a_change_on_one_replica_is_applied_by_the_other_within_a_second(
    replicas, infra
):
    one, other = replicas
    took = []

    # The operational mode. More than once, because the replicas also read
    # their settings every few seconds, and one change could meet that.
    def mode_there():
        r = other.post("/inference/route-preview", headers=KEY, json={})
        return r.json()["mode"]

    for mode in ("cloud", "hybrid", "sovereign", "cloud"):
        r = one.put("/operational-mode", headers=KEY, json={"mode": mode})
        assert r.status_code == 200, r.text
        took.append(seconds_until(lambda: mode_there() == mode))

    # A provider that is switched off.
    execute(
        infra,
        "INSERT INTO nettrades_inference_provider (name, kind, endpoint, models,"
        " data_class_ceiling, jurisdiction, credential_ref, status, created_by,"
        " changed_by) VALUES ('own', 'vllm', 'https://gpu.internal/v1',"
        " '[{\"name\": \"m\"}]', 'organisation', 'DE', 'x', 'ok', 't', 't')",
    )

    def why_there():
        engines = other.get("/inference/engines", headers=KEY).json()["engines"]
        return next((e["why_not"] for e in engines if e["engine"] == "own"), "")

    for verb, why in (("disable", "it is disabled"), ("enable", None)) * 2:
        r = one.post(f"/inference-providers/own/{verb}", headers=KEY)
        assert r.status_code == 200, r.text
        took.append(seconds_until(lambda: why_there() == why))

    # A NODE that is revoked: its next heartbeat is refused there, too.
    for _ in range(3):
        private, public = nodes.new_key()
        key = nodes._enrol(one, public)["node_key"]
        assert nodes._signed_post(other, private, key, {}).status_code == 200
        assert one.post(f"/nodes/{key}/revoke", headers=KEY).status_code == 200
        took.append(
            seconds_until(
                lambda: nodes._signed_post(other, private, key, {}).status_code == 401
            )
        )
        listed = other.get("/nodes", headers=KEY).json()["nodes"]
        assert key not in {n["node_id"] for n in listed}

    assert statistics.median(took) < 1, took
    assert sorted(took)[-2] < 1, took  # one may meet a busy computer


# -----------------------------------------------------------------------------
# The listener
# -----------------------------------------------------------------------------
def announce(dsn, *what):
    with psycopg.connect(dsn) as conn:
        for text in what:
            conn.execute("SELECT pg_notify(%s, %s)", (changes.CHANNEL, text))


async def until(condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "it didn't happen in time"
        await asyncio.sleep(0.01)


def with_listener(dsn, apply, main, **kw):
    async def go():
        listener = changes.Listener(dsn, apply, **kw)
        await listener.start()
        try:
            await until(lambda: listener.listening)
            await main(listener)
        finally:
            await listener.stop()

    asyncio.run(asyncio.wait_for(go(), 40))


def test_after_a_break_everything_is_read_again(pg_database):
    dsn, heard = pg_database(), []

    async def apply(announced):
        heard.append(announced)

    async def main(listener):
        await asyncio.to_thread(announce, dsn, "router_policy")
        await until(lambda: heard == [{"router_policy"}])
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE application_name = 'nettrades-changes'"
                " AND datname = current_database()"
            )
        await until(lambda: len(heard) == 2)
        assert heard[-1] is None and listener.listening
        await asyncio.to_thread(announce, dsn, "node:nd-1")
        await until(lambda: heard[-1] == {"node:nd-1"})

    with_listener(dsn, apply, main)


def test_when_the_database_is_away_at_the_start_it_goes_on_trying(pg_database):
    dsn, heard = pg_database(), []

    async def apply(announced):
        heard.append(announced)

    async def main():
        listener = changes.Listener(dsn.rsplit("/", 1)[0] + "/not_there", apply)
        await listener.start()
        assert not listener.listening
        listener._conninfo = dsn
        await until(lambda: heard == [None] and listener.listening)
        await listener.stop()

    asyncio.run(asyncio.wait_for(main(), 40))


def test_changes_in_a_row_are_one_reading_and_a_failure_does_not_end_it(pg_database):
    dsn, heard = pg_database(), []

    async def apply(announced):
        heard.append(announced)
        if len(heard) == 1:
            await asyncio.sleep(0.5)
            raise RuntimeError("the database is away")

    async def main(listener):
        await asyncio.to_thread(announce, dsn, "router_policy")
        await until(lambda: heard)
        for n in range(20):  # each in a transaction of its own
            await asyncio.to_thread(announce, dsn, f"node:nd-{n}")
        await until(lambda: len(heard) > 1)
        await asyncio.sleep(0.2)
        assert set().union(*heard[1:]) == {f"node:nd-{n}" for n in range(20)}
        assert len(heard) < 12

    with_listener(dsn, apply, main)


def test_a_quiet_connection_is_tried_and_hears_the_next_change(pg_database):
    dsn, heard = pg_database(), []

    async def apply(announced):
        heard.append(announced)

    async def main(listener):
        await asyncio.sleep(0.3)  # several quiet times
        await asyncio.to_thread(announce, dsn, "model_rule")
        await until(lambda: {"model_rule"} in heard)
        assert heard == [{"model_rule"}]  # the same connection

    with_listener(dsn, apply, main, quiet=0.05)


def test_without_the_listener_the_time_bounds_the_delay(coordinator, monkeypatch):
    client, dsn = coordinator
    import app as app_module

    app_module.app.state.change_listener._tasks[0].cancel()
    app_module.app.state.change_listener.listening = False
    ready = client.get("/ready")
    assert ready.status_code == 200 and ready.json()["changes"] == "reconnecting"

    _, public = nodes.new_key()
    monkeypatch.setattr(app_module, "_CREDENTIAL_CACHE_SECONDS", 1.0)
    asyncio.run(_credential_is_read_again(dsn, public, app_module))


async def _credential_is_read_again(dsn, public, app_module):
    async with AsyncConnectionPool(dsn, min_size=1) as pool:
        made, _ = await ne.create_token(pool, created_by="ada")
        key = await ne.enrol(
            pool, token=made, public_key=public, hostname="a", endpoint="10.0.0.9"
        )
        assert await app_module._node_credential(pool, key)
        await ne.revoke(pool, key, revoked_by="ada")
        assert await app_module._node_credential(pool, key)  # from memory
        await asyncio.sleep(1.1)
        assert await app_module._node_credential(pool, key) is None


def test_a_credential_read_before_a_revoke_is_not_kept(infra, monkeypatch):
    """The reading began first and ends last: what it found is out of date."""
    import app as app_module

    async def slow(pool, node_key):
        app_module._forget_credential(node_key)  # the revoke arrives meanwhile
        return {"node_key": node_key}

    monkeypatch.setattr(app_module.node_enrolment, "active_credential", slow)
    asyncio.run(app_module._node_credential(None, "nd-late"))
    assert "nd-late" not in app_module._credential_cache


# -----------------------------------------------------------------------------
# The audit view
# -----------------------------------------------------------------------------
def test_every_change_table_is_in_the_view(infra):
    tables = {
        name
        for (name,) in rows(
            infra,
            "SELECT tablename::text FROM pg_tables WHERE schemaname = 'public'"
            " AND (tablename LIKE 'nettrades_%%_change'"
            "      OR tablename = 'nettrades_key_file_event')",
        )
    }
    ((view,),) = rows(infra, "SELECT pg_get_viewdef('nettrades_audit'::regclass)")
    assert len(tables) >= 12
    assert tables == set(re.findall(r"FROM (nettrades_\w+)", view))
    assert set(re.findall(r"'(\w+)'::text AS domain", view)) | set(
        re.findall(r"SELECT '(\w+)'::text", view)
    ) == set(audit.DOMAINS)
    # Who made it and when: found through an index in each of them.
    for table in tables:
        indexes = rows(
            infra, "SELECT indexdef FROM pg_indexes WHERE tablename = %s", table
        )
        assert any(re.search(r"\((changed|recorded)_at DESC\)", i) for (i,) in indexes)


def pages(dsn, **kw):
    async def go():
        found, before = [], None
        async with AsyncConnectionPool(dsn, min_size=1) as pool:
            while True:
                part, before = await audit.page(pool, before=before, **kw)
                found.append(part)
                if before is None:
                    return found

    return asyncio.run(go())


def test_pages_have_every_change_once_newest_first(infra):
    # Many at the same moment, in two parts of the platform.
    execute(
        infra,
        "INSERT INTO nettrades_job_change (name, detail, changed_by, changed_at)"
        " SELECT 'job' || i, '{}', 'ada',"
        "        '2026-12-01 12:00Z'::timestamptz - (i / 10) * interval '1 hour'"
        " FROM generate_series(1, 45) i",
    )
    execute(
        infra,
        "INSERT INTO nettrades_tenancy_change (action, target, changed_by, changed_at)"
        " SELECT 'grant_role', 'prn' || i, 'bob',"
        "        '2026-12-01 12:00Z'::timestamptz - (i / 10) * interval '1 hour'"
        " FROM generate_series(1, 45) i",
    )
    found = pages(infra, limit=7)
    assert [len(p) for p in found] == [7] * 12 + [6]
    all_of_them = [c for p in found for c in p]
    assert len({(c["domain"], c["target"]) for c in all_of_them}) == 90
    times = [c["changed_at"] for c in all_of_them]
    assert times == sorted(times, reverse=True)
    assert len(pages(infra, limit=90)) == 1  # no empty page at the end
    assert sum(map(len, pages(infra, limit=20, changed_by="bob"))) == 45
    assert sum(map(len, pages(infra, limit=20, domain="job"))) == 45
    assert sum(map(len, pages(infra, limit=20, since=times[0]))) == 18
    assert sum(map(len, pages(infra, limit=20, until=times[0]))) == 72


def test_get_audit_for_administrators_and_auditors(coordinator):
    client, dsn = coordinator
    admin, admin_id = sign_in(client, dsn, "ada", "admin")
    auditor, _ = sign_in(client, dsn, "aud", "auditor")
    member, _ = sign_in(client, dsn, "mia", "member")
    operator, _ = sign_in(client, dsn, "oz", "operator")

    assert client.put(
        "/operational-mode", headers=admin, json={"mode": "hybrid"}
    ).is_success
    assert client.put(
        "/jobs/jobs.prune",
        headers=admin,
        json={"enabled": False, "every_seconds": None},
    ).is_success
    new_key(client, admin)
    made = client.post("/nodes/enrolment-tokens", headers=admin, json={}).json()
    key = asyncio.run(_join(dsn, made["token"]))
    assert client.post(f"/nodes/{key}/revoke", headers=admin).is_success

    r = client.get(f"/audit?changed_by={admin_id}", headers=auditor)
    assert r.status_code == 200, r.text
    seen = [(c["domain"], c["action"]) for c in r.json()["changes"]]
    assert seen[:6] == [
        ("node", "revoke"),
        ("node", "enrol"),
        ("node", "create_token"),
        ("application_key", "create"),
        ("job", "change"),
        ("operational_mode", "change"),
    ]
    first = r.json()["changes"][0]
    assert first["target"] == key and first["changed_by_name"]
    assert r.json()["changes"][5]["detail"] == {
        "previous": "sovereign",
        "now": "hybrid",
    }
    assert made["token"] not in r.text

    one = client.get("/audit?limit=1", headers=SERVICE).json()
    two = client.get(f"/audit?limit=1&before={one['next']}", headers=SERVICE).json()
    assert one["changes"] != two["changes"]

    for refused in (member, operator):
        assert client.get("/audit", headers=refused).status_code == 403
    app_key = new_key(client, member)["key"]
    assert client.get("/audit", headers=bearer(app_key)).status_code == 403
    assert client.get("/audit").status_code == 401
    for wrong in ("before=nonsense", "before=WzFd", "domain=other", "limit=0"):
        assert client.get(f"/audit?{wrong}", headers=SERVICE).status_code == 422
    # A time without a zone could mean any of 24 hours.
    r = client.get("/audit?since=2026-12-01T00:00:00", headers=SERVICE)
    assert r.status_code == 422


async def _join(dsn, token):
    async with AsyncConnectionPool(dsn, min_size=1) as pool:
        return await ne.enrol(
            pool,
            token=token,
            public_key=nodes.new_key()[1],
            hostname="gpu",
            endpoint="10.0.0.8",
        )


def test_who_let_a_node_in_and_revoked_it_is_recorded(infra):
    async def go():
        async with AsyncConnectionPool(infra, min_size=1) as pool:
            token = await ne.issue_token(pool, created_by="ada")
            other = await ne.issue_token(pool, created_by="ada")
            assert await ne.revoke_token(pool, other["id"], revoked_by="bob")
            assert not await ne.revoke_token(pool, other["id"], revoked_by="bob")
        key = await _join(infra, token["token"])
        async with AsyncConnectionPool(infra, min_size=1) as pool:
            assert await ne.revoke(pool, key, revoked_by="cy")
            assert not await ne.revoke(pool, key, revoked_by="cy")
        return str(token["id"]), str(other["id"]), key

    token, other, key = asyncio.run(go())
    assert rows(
        infra,
        "SELECT action, target, changed_by FROM nettrades_node_change ORDER BY id",
    ) == [
        ("create_token", token, "ada"),
        ("create_token", other, "ada"),
        ("revoke_token", other, "bob"),
        ("enrol", key, "ada"),
        ("revoke", key, "cy"),
    ]
    held = json.dumps(rows(infra, "SELECT detail FROM nettrades_node_change"))
    assert "token_hash" not in held
