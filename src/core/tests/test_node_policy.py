"""#184: the Coordinator's policy for its NODEs, beyond the operational mode.

The administrator chooses which API formats the NODEs serve from their
local models (OpenAI Chat Completions, OpenAI Responses, Anthropic
Messages) and how long a looser operational mode holds on a NODE that
can't reach its Coordinator. The NODEs receive this with every heartbeat
answer and apply "stricter wins" with their local settings.

Covered here:
  - migration 0005: one row with the defaults (Chat Completions on, the
    others off, 15 minutes), and a change record per change;
  - node_policy.py: reading, changing (with the record), refusing bad
    values, and the strictest policy when it can't be read;
  - app.py routes: GET and PUT /node-policy.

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

DEFAULT = {
    "api_formats": {"chat_completions": True, "responses": False, "messages": False},
    "mode_lapse_seconds": 900,
    "model_source": "catalogue",
    "own_models": {"choice": "any", "models": []},
    "agent_tools": False,
    "agent_changes": False,
    "agent_servers": [],
}
STRICTEST = {
    "api_formats": {"chat_completions": False, "responses": False, "messages": False},
    "mode_lapse_seconds": 900,
    "model_source": "cache",
    "own_models": {"choice": "listed", "models": []},
    "agent_tools": False,
    "agent_changes": False,
    "agent_servers": [],
}

FREE_CHATS = {
    "keep_days": 0,
    "delete_days": 0,
    "people_delete": "yes",
    "unrecorded": False,
    "hold": False,
}
KEPT_CHATS = FREE_CHATS | {"people_delete": "list", "hold": True}
# What the settings for updates say at first, and while nobody can read them.
UPDATES = {"by_themselves": True, "wait_days": 0, "major": 0}
NO_UPDATES = {"by_themselves": False, "wait_days": 0, "major": 0}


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


def execute(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        c.execute(sql, args)


def test_0005_applies_on_top_of_0004_with_the_defaults(pg_database, tmp_path):
    dsn = pg_database()
    upto4 = tmp_path / "m"
    upto4.mkdir()
    for p in sorted(INFRA.glob("000[1-4]_*.sql")):
        (upto4 / p.name).write_text(p.read_text())
    sm.migrate(dsn, upto4, log=lambda *_: None)
    sm.migrate(dsn, INFRA, log=lambda *_: None)

    async def go(pool):
        return await np_.read(pool)

    row = run(dsn, go)
    assert {k: row[k] for k in DEFAULT} == DEFAULT
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    assert q(dsn, "SELECT count(*) FROM nettrades_node_policy") == [(1,)]


def test_a_rollback_to_the_previous_release_is_accepted(infra, tmp_path):
    # ADR-041: 0005 only adds tables, so the release before it still runs.
    prev = tmp_path / "prev"
    prev.mkdir()
    for p in sorted(INFRA.glob("000[1-4]_*.sql")):
        (prev / p.name).write_text(p.read_text())
    lines = []
    assert sm.migrate(infra, prev, log=lines.append) == 0
    assert any("ahead of this release" in line for line in lines)
    assert q(infra, "SELECT mode FROM nettrades_operational_mode") == [("sovereign",)]


def test_only_one_row_and_a_sensible_lapse_can_be_stored(infra):
    with pytest.raises(psycopg.errors.CheckViolation):
        execute(infra, "INSERT INTO nettrades_node_policy (id) VALUES (2)")
    for bad in (0, 59, 86401):
        with pytest.raises(psycopg.errors.CheckViolation):
            execute(
                infra, "UPDATE nettrades_node_policy SET mode_lapse_seconds=%s", bad
            )


def test_change_is_stored_recorded_and_read_back(infra):
    new = {
        "api_formats": {"chat_completions": True, "responses": True, "messages": True},
        "mode_lapse_seconds": 300,
        "model_source": "internet",
    }

    async def go(pool):
        await np_.set_policy(pool, new, changed_by="service")
        return await np_.read(pool)

    row = run(infra, go)
    assert {k: row[k] for k in new} == new
    assert row["changed_by"] == "service"
    rec = q(
        infra,
        "SELECT previous, policy, changed_by FROM nettrades_node_policy_change",
    )
    assert len(rec) == 1
    prev, now, who = rec[0]
    assert {k: prev[k] for k in DEFAULT} == DEFAULT
    assert {k: now[k] for k in new} == new
    assert who == "service"


@pytest.mark.parametrize(
    "bad",
    [
        {**DEFAULT, "api_formats": {"chat_completions": True}},
        {**DEFAULT, "api_formats": {**DEFAULT["api_formats"], "other": True}},
        {**DEFAULT, "mode_lapse_seconds": 30},
        {**DEFAULT, "mode_lapse_seconds": "900"},
        {**DEFAULT, "api_formats": {**DEFAULT["api_formats"], "messages": "yes"}},
    ],
)
def test_bad_values_are_refused_and_nothing_changes(infra, bad):
    async def go(pool):
        with pytest.raises(ValueError):
            await np_.set_policy(pool, bad, changed_by="service")
        return await np_.read(pool)

    row = run(infra, go)
    assert {k: row[k] for k in DEFAULT} == DEFAULT


def test_for_nodes_is_the_strictest_when_unreadable(infra):
    async def go(pool):
        np_.configure(pool)
        first = await np_.for_nodes()
        async with pool.connection() as conn:
            await conn.execute("DROP TABLE nettrades_node_policy")
        return first, await np_.for_nodes()

    first, broken = run(infra, go)
    assert first == DEFAULT | {"chats": FREE_CHATS, "updates": UPDATES}
    # The rules for chats and updates have their own tables, still there.
    assert broken == STRICTEST | {"chats": FREE_CHATS, "updates": UPDATES}


def test_for_nodes_without_a_database_is_the_strictest():
    np_.configure(None)
    expected = STRICTEST | {"chats": KEPT_CHATS, "updates": NO_UPDATES}
    assert asyncio.run(np_.for_nodes()) == expected


def test_chats_on_nodes_are_kept_while_their_rule_cannot_be_read(infra, monkeypatch):
    monkeypatch.setattr(np_, "CHATS_FOR_SECONDS", 0)

    async def go(pool):
        np_.configure(pool)
        try:
            before = await np_.for_nodes()
            async with pool.connection() as conn:
                await conn.execute("DROP TABLE nettrades_conversation_hold")
            return before, await np_.for_nodes()
        finally:
            np_.configure(None)

    before, after = run(infra, go)
    assert before == DEFAULT | {"chats": FREE_CHATS, "updates": UPDATES}
    assert after == DEFAULT | {"chats": KEPT_CHATS, "updates": UPDATES}


def test_a_thousand_heartbeats_read_the_rule_for_chats_once(infra, monkeypatch):
    read = []
    real = np_.conversation_rules.for_nodes

    async def counted(pool):
        read.append(1)
        return await real(pool)

    monkeypatch.setattr(np_.conversation_rules, "for_nodes", counted)
    monkeypatch.setattr(np_, "CHATS_FOR_SECONDS", 3600)

    async def go(pool):
        np_.configure(pool)
        try:
            for _ in range(1000):
                await np_._rule_for_chats()
        finally:
            np_.configure(None)

    run(infra, go)
    assert len(read) == 1


# =============================================================================
# Routes (app.py)
# =============================================================================
SERVICE_KEY = "test-service-key-0123456789"
KEY = {"X-API-Key": SERVICE_KEY}


def _client(monkeypatch, infra, pg_database):
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", pg_database())
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    import app as app_module

    return TestClient(app_module.app, raise_server_exceptions=False)


def test_routes_need_the_service_key(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        assert c.get("/node-policy").status_code == 401
        assert c.put("/node-policy", json=DEFAULT).status_code == 401


def test_get_and_put_node_policy(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        r = c.get("/node-policy", headers=KEY)
        assert r.status_code == 200, r.text
        assert {k: r.json()[k] for k in DEFAULT} == DEFAULT

        new = {
            "api_formats": {
                "chat_completions": True,
                "responses": False,
                "messages": True,
            },
            "mode_lapse_seconds": 600,
            "model_source": "cache",
        }
        r = c.put("/node-policy", headers=KEY, json=new)
        assert r.status_code == 200, r.text
        assert {k: r.json()[k] for k in new} == new
        assert c.get("/node-policy", headers=KEY).json()["mode_lapse_seconds"] == 600

        bad = {**new, "mode_lapse_seconds": 10}
        assert c.put("/node-policy", headers=KEY, json=bad).status_code == 422
        bad = {**new, "extra": 1}
        assert c.put("/node-policy", headers=KEY, json=bad).status_code == 422
