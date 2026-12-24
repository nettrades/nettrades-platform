"""#310: the organisation decides where its enrolled NODEs get models.

The Coordinator's NODE policy gains model_source, one of:
  internet   Hugging Face search and the NETTRADES catalogue;
  catalogue  the NETTRADES catalogue only (the default);
  cache      the Coordinator's model cache only (ADR-048 decision 5):
             nothing from the internet, for sites without internet access.

Covered here:
  - migration 0010 adds the column with the default, on top of 0009, and the
    previous release still reads and writes the policy (ADR-041);
  - the database refuses any other value;
  - node_policy.py validates it, stores it with a change record, and sends
    the strictest value (cache) when the policy can't be read;
  - GET and PUT /node-policy carry it, and refuse an unknown value;
  - for_nodes() sends it (the heartbeat answer itself:
    test_node_enrolment.py).

Database tests use the pg_database fixture (conftest.py).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

import node_policy as np_
import schema_migrate as sm

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)
FORMATS = {"chat_completions": True, "responses": False, "messages": False}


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


def q(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        return c.execute(sql, args).fetchall()


def test_the_three_sources_strictest_last():
    assert np_.MODEL_SOURCES == ("internet", "catalogue", "cache")
    assert np_.MODEL_SOURCE_DEFAULT == "catalogue"
    assert np_.strictest()["model_source"] == "cache"


def test_0010_applies_on_top_of_0009_with_the_default(pg_database, tmp_path):
    dsn = pg_database()
    upto9 = tmp_path / "m"
    upto9.mkdir()
    for p in sorted(INFRA.glob("000[1-9]_*.sql")):
        (upto9 / p.name).write_text(p.read_text())
    sm.migrate(dsn, upto9, log=lambda *_: None)
    assert sm.migrate(dsn, INFRA, log=lambda *_: None) >= 1
    assert q(dsn, "SELECT model_source FROM nettrades_node_policy") == [("catalogue",)]


def test_the_previous_release_still_reads_and_writes_the_policy(infra):
    # The release before 0010 names its columns, so the new one is ignored
    # on read and keeps its value on write.
    with psycopg.connect(infra) as c:
        c.execute("UPDATE nettrades_node_policy SET model_source = 'cache'")
        c.execute(
            "INSERT INTO nettrades_node_policy (id, chat_completions, responses,"
            " messages, mode_lapse_seconds, changed_by, changed_at)"
            " VALUES (1, true, true, false, 600, 'old', now())"
            " ON CONFLICT (id) DO UPDATE SET responses = EXCLUDED.responses,"
            " mode_lapse_seconds = EXCLUDED.mode_lapse_seconds"
        )
        row = c.execute(
            "SELECT chat_completions, responses, messages, mode_lapse_seconds,"
            " changed_by, changed_at FROM nettrades_node_policy WHERE id = 1"
        ).fetchone()
    assert row[1] is True and row[3] == 600
    assert q(infra, "SELECT model_source FROM nettrades_node_policy") == [("cache",)]


def test_the_database_refuses_another_source(infra):
    for bad in ("hf", "", "Internet"):
        with pytest.raises(psycopg.errors.CheckViolation):
            with psycopg.connect(infra) as c:
                c.execute("UPDATE nettrades_node_policy SET model_source = %s", (bad,))


@pytest.mark.parametrize("source", ["internet", "catalogue", "cache"])
def test_each_source_is_stored_recorded_and_read_back(infra, source):
    new = {"api_formats": FORMATS, "mode_lapse_seconds": 900, "model_source": source}

    async def go(pool):
        await np_.set_policy(pool, new, changed_by="adam")
        np_.configure(pool)
        try:
            return await np_.read(pool), await np_.for_nodes()
        finally:
            np_.configure(None)

    row, sent = run(infra, go)
    assert row["model_source"] == source
    assert sent["model_source"] == source
    ((prev, now),) = q(
        infra, "SELECT previous, policy FROM nettrades_node_policy_change"
    )
    assert prev["model_source"] == "catalogue"
    assert now["model_source"] == source


@pytest.mark.parametrize("bad", ["hf", "", None, 1, "CACHE"])
def test_an_unknown_source_is_refused_and_nothing_changes(infra, bad):
    async def go(pool):
        with pytest.raises(ValueError):
            await np_.set_policy(
                pool,
                {
                    "api_formats": FORMATS,
                    "mode_lapse_seconds": 900,
                    "model_source": bad,
                },
                changed_by="adam",
            )
        return await np_.read(pool)

    assert run(infra, go)["model_source"] == "catalogue"
    assert q(infra, "SELECT count(*) FROM nettrades_node_policy_change") == [(0,)]


def test_a_policy_without_a_source_is_refused():
    with pytest.raises(ValueError):
        np_.validate({"api_formats": FORMATS, "mode_lapse_seconds": 900})


def test_unreadable_is_cache_only(infra):
    async def go(pool):
        np_.configure(pool)
        try:
            async with pool.connection() as conn:
                await conn.execute("DROP TABLE nettrades_node_policy")
            return await np_.for_nodes()
        finally:
            np_.configure(None)

    assert run(infra, go)["model_source"] == "cache"
    np_.configure(None)
    assert asyncio.run(np_.for_nodes())["model_source"] == "cache"


SERVICE_KEY = "test-service-key-0123456789"
KEY = {"X-API-Key": SERVICE_KEY}


def _client(monkeypatch, infra, pg_database):
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", pg_database())
    monkeypatch.setenv("NETTRADES_ODOO_NODE_IMPORT", "off")
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    import app as app_module

    return TestClient(app_module.app, raise_server_exceptions=False)


def test_routes_carry_the_source(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        assert c.get("/node-policy", headers=KEY).json()["model_source"] == "catalogue"
        body = {
            "api_formats": FORMATS,
            "mode_lapse_seconds": 900,
            "model_source": "cache",
        }
        r = c.put("/node-policy", headers=KEY, json=body)
        assert r.status_code == 200, r.text
        assert r.json()["model_source"] == "cache"
        assert c.get("/node-policy", headers=KEY).json()["model_source"] == "cache"
        for bad in ("hf", None):
            r = c.put("/node-policy", headers=KEY, json={**body, "model_source": bad})
            assert r.status_code == 422
        missing = {"api_formats": FORMATS, "mode_lapse_seconds": 900}
        assert c.put("/node-policy", headers=KEY, json=missing).status_code == 422
        assert c.get("/node-policy", headers=KEY).json()["model_source"] == "cache"
