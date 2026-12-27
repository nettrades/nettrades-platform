"""What the agents remember of old runs is removed (#622, agent_memory.py):
with a real database and LangGraph's own checkpoints."""

import asyncio
import datetime as dt
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

import agent_memory
import conversation_rules as cr
import schema_migrate as sm
from test_application_keys import execute, rows, run
from test_inference_api import INFRA

pytestmark = pytest.mark.usefixtures("no_pool_left")


@pytest.fixture
def no_pool_left(monkeypatch):
    monkeypatch.setattr(agent_memory, "_checkpoints", None)


@pytest.fixture
def places(pg_database):
    infra, checkpoints = pg_database(), pg_database()
    sm.migrate(infra, INFRA, log=lambda *_: None)
    return SimpleNamespace(infra=infra, checkpoints=checkpoints)


def with_memory(places, work):
    async def main():
        kwargs = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
        async with AsyncConnectionPool(
            places.checkpoints, min_size=1, max_size=3, open=False, kwargs=kwargs
        ) as pool:
            saver = AsyncPostgresSaver(pool)
            await saver.setup()
            await agent_memory.configure(pool)
            async with AsyncConnectionPool(
                places.infra, min_size=1, max_size=3, open=False
            ) as infra:
                return await work(saver, infra)

    return asyncio.run(main())


def remember(places, **ages):
    """A run for each name, with a checkpoint for each of its ages in days."""

    async def store(saver, _):
        for name, days in ages.items():
            config = {"configurable": {"thread_id": name, "checkpoint_ns": ""}}
            for n, age in enumerate(days):
                at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=age)
                checkpoint = empty_checkpoint() | {
                    "id": agent_memory.first_id(at) + "a000-000000000000",
                    "ts": at.isoformat(),
                    "channel_values": {"messages": [f"secret of {name}"]},
                    "channel_versions": {"messages": f"{n + 1}"},
                }
                config = await saver.aput(
                    config, checkpoint, {}, checkpoint["channel_versions"]
                )
                await saver.aput_writes(config, [("messages", "x")], "task")

    with_memory(places, store)


def forget(places):
    return with_memory(places, lambda _, infra: agent_memory.forget(infra))


def left(places):
    """The runs that are there, in every table."""
    found = [
        {t for (t,) in rows(places.checkpoints, f"SELECT thread_id FROM {table}")}
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
    ]
    assert found[0] == found[1] == found[2]
    return found[0]


def choose(places, *rules):
    """These rules, as if they counted already."""
    given = [dict.fromkeys(cr._RULE) | r for r in rules]
    execute(
        places.infra,
        "INSERT INTO nettrades_conversation_rules (rules, changed_by, counts_from)"
        " VALUES (%s, 't', now())",
        psycopg.types.json.Jsonb(given),
    )


def test_an_id_begins_with_its_time():
    at = dt.datetime(2026, 12, 26, 12, 0, 0, 123456, tzinfo=dt.timezone.utc)
    mine = agent_memory.first_id(at)
    ticks = uuid.UUID(mine + "8000-000000000000")
    assert ticks.version == 6
    before, after = empty_checkpoint()["id"], empty_checkpoint()["id"]
    now = dt.datetime.now(dt.timezone.utc)
    hour = dt.timedelta(hours=1)
    assert before < after
    assert agent_memory.first_id(now - hour) < before
    assert after < agent_memory.first_id(now + hour)


def test_nothing_is_removed_until_an_administrator_chooses(places):
    remember(places, old=[4000], new=[0])
    assert forget(places) == 0 and left(places) == {"old", "new"}
    choose(places, {"kind": "models", "delete_days": 1})
    assert forget(places) == 0 and left(places) == {"old", "new"}


def test_the_last_use_counts(places):
    remember(places, old=[100, 50], used=[100, 5], new=[1])
    choose(places, {"delete_days": 30})
    assert forget(places) == 1 and left(places) == {"used", "new"}
    assert forget(places) == 0
    record = (
        "SELECT action, target, detail, changed_by FROM nettrades_conversation_change"
    )
    assert rows(places.infra, record) == [("forget", "agents", {"runs": 1}, "system")]


def test_the_longest_time_of_all_workspaces_counts(places):
    remember(places, old=[100])
    somewhere = "wsp_" + "0" * 26
    choose(places, {"delete_days": 30}, {"workspace_id": somewhere, "delete_days": 0})
    assert forget(places) == 0
    choose(places, {"delete_days": 30}, {"workspace_id": somewhere, "delete_days": 200})
    assert forget(places) == 0
    choose(places, {"delete_days": 30}, {"workspace_id": somewhere, "keep_days": 90})
    assert forget(places) == 1 and left(places) == set()


def test_a_hold_keeps_all_of_them(places):
    remember(places, old=[100])
    choose(places, {"delete_days": 30})
    execute(
        places.infra,
        "INSERT INTO nettrades_conversation_hold (hold_id, name, reason, people,"
        " created_by) VALUES (%s, 'Case 7', 'A claim', '{x}', 't')",
        "hld_" + "0" * 26,
    )
    assert forget(places) == 0 and left(places) == {"old"}
    execute(
        places.infra,
        "UPDATE nettrades_conversation_hold SET ends_at = now(), ended_by = 't'",
    )
    assert forget(places) == 1


def test_a_persons_run_that_was_cut_off_goes_after_a_day(places):
    cut, fresh = agent_memory.once(), agent_memory.once()
    remember(places, **{cut: [2], fresh: [0.5], "program": [2]})
    assert forget(places) == 1 and left(places) == {fresh, "program"}
    assert rows(places.infra, "SELECT 1 FROM nettrades_conversation_change") == []


def test_portions_and_rules_that_change_meanwhile(places, monkeypatch):
    monkeypatch.setattr(agent_memory, "BATCH", 2)
    remember(places, a=[90, 1], b=[80], c=[70, 1], d=[60], e=[50])
    choose(places, {"delete_days": 30})
    portion, seen = agent_memory._portion, []

    async def and_then_kept(until, is_once, after):
        done = await portion(until, is_once, after)
        if not is_once:
            seen.append(done[1])
            if len(seen) == 2:
                choose(places, {"delete_days": 0})
        return done

    monkeypatch.setattr(agent_memory, "_portion", and_then_kept)
    assert forget(places) == 2 and left(places) == {"a", "c", "e"}
    assert seen == [1, 1]
    choose(places, {"delete_days": 30})
    assert forget(places) == 1 and left(places) == {"a", "c"}


def test_rules_that_cannot_be_read_remove_nothing(places):
    remember(places, old=[100])
    choose(places, {"delete_days": 30, "new_field": 1})
    with pytest.raises(cr.Invalid):
        forget(places)
    assert left(places) == {"old"}
    with pytest.raises(RuntimeError):
        agent_memory._checkpoints = None
        run(places.infra, agent_memory.forget)
