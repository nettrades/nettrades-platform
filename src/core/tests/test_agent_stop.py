"""#293, ADR-049 decision 6: one setting stops every agent, at once, also one
that is at work, and models go on answering."""

from __future__ import annotations

import asyncio
import time

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

import agent_stop
import connections
import node_policy
import schema_migrate as sm
import settings
import supervisor
from agents import common
from test_application_keys import INFRA


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


@pytest.fixture
def world(infra, monkeypatch):
    """run(work) with the pool, as the app has it. asked: the agents and the
    models that were asked."""
    asked = []

    class Agent:
        def __init__(self, name):
            self.name = name

        async def ainvoke(self, state):
            asked.append(self.name)
            return {"analysis": f"from {self.name}"}

    names = [n for n in vars(supervisor) if n.endswith("_agent")]
    names = [n for n in names if hasattr(getattr(supervisor, n), "ainvoke")]
    for name in names:
        monkeypatch.setattr(supervisor, name, Agent(name))

    async def model(state):
        asked.append("a model")
        return {"analysis": "from a model"}

    monkeypatch.setattr(supervisor.placement, "answer", model)

    def run(work):
        async def main():
            async with AsyncConnectionPool(infra, min_size=1, max_size=3) as pool:
                agent_stop.configure(pool)
                node_policy.configure(pool)
                try:
                    return await work(pool)
                finally:
                    agent_stop.configure(None)
                    node_policy.configure(None)

        return asyncio.run(main())

    run.asked, run.agents, run.dsn = asked, names, infra
    return run


async def stop(pool, on=1):
    await settings.change(pool, agent_stop.SETTING, on, changed_by="prn_ada")


INTENTS = {
    "gpu_marketplace_agent": "gpu_marketplace",
    "recruitment_agent": "recruitment",
    "freelance_agent": "freelance",
    "lead_gen_agent": "lead_gen",
    "gpu_management_agent": "gpu_management",
    "vision_agent": "vision",
    "action_agent": "action",
    "ask_someone_agent": "ask_someone",
    "good_answer_agent": "good_answer",
}


def test_no_agent_starts_and_models_go_on(world):
    # An agent that is added later has to be named here too.
    assert set(world.agents) == set(INTENTS)

    async def every(pool):
        return {i: (await supervisor.route({"intent": i})) for i in INTENTS.values()}

    world(every)
    assert sorted(world.asked) == sorted(INTENTS)
    world.asked.clear()

    async def stopped(pool):
        await stop(pool)
        said = await every(pool)
        for question in ("general", "medical", "legal"):
            state = await supervisor.route({"intent": question})
            assert state["analysis"] == "from a model"
        await stop(pool, 0)
        again = await supervisor.route({"intent": "recruitment"})
        return said, again

    said, again = world(stopped)
    for state in said.values():
        assert state["analysis"] == agent_stop.SAID and "error" not in state
        assert state["messages"][-1]["content"] == agent_stop.SAID
    assert world.asked == ["a model"] * 3 + ["recruitment_agent"]
    assert again["analysis"] == "from recruitment_agent"
    with psycopg.connect(world.dsn) as conn:
        changed = conn.execute(
            "SELECT previous, value, changed_by FROM nettrades_setting_change"
            " WHERE key = %s ORDER BY id",
            (agent_stop.SETTING,),
        ).fetchall()
    assert changed == [(0, 1, "prn_ada"), (1, 0, "prn_ada")]


def test_an_agent_at_work_asks_no_business_system_any_more(world, monkeypatch):
    """It started before the stop, and its next step is refused."""
    reached = []

    async def fitting(*a, **kw):
        reached.append(a)
        return [], []

    monkeypatch.setattr(connections, "_fitting", fitting)

    async def work(pool):
        monkeypatch.setattr("cluster_store.pool", lambda: pool)
        with pytest.raises(common.Without):  # not stopped: it looks for a system
            await common.read("crm.leads.read", {})
        await stop(pool)
        begun = time.perf_counter()
        with pytest.raises(common.Say, match="administrator has stopped"):
            await common.read("crm.leads.read", {})
        with pytest.raises(agent_stop.Stopped):
            await connections.ask(
                pool, "crm.leads.read", {}, workspace_id=None, asked_by="t"
            )
        return time.perf_counter() - begun

    assert world(work) < 1  # ADR-049: within one second
    assert len(reached) == 1


def test_nodes_stop_their_agents_and_get_their_rules_back(world):
    rules = {
        "api_formats": {f: True for f in node_policy.FORMATS},
        "mode_lapse_seconds": 900,
        "model_source": "catalogue",
        "agent_tools": True,
        "agent_changes": True,
        "agent_servers": [{"command": "/opt/tool", "args": []}],
    }
    tools = ("agent_tools", "agent_changes", "agent_servers")

    async def work(pool):
        await node_policy.set_policy(pool, rules, changed_by="prn_ada")
        before = await node_policy.for_nodes()
        await stop(pool)
        during = await node_policy.for_nodes()
        await stop(pool, 0)
        return before, during, await node_policy.for_nodes()

    before, during, after = world(work)
    assert [during[t] for t in tools] == [False, False, []]
    assert before == after and [before[t] for t in tools] == [rules[t] for t in tools]
    # Nothing else changes for the people on the NODEs.
    assert {**before, **{t: during[t] for t in tools}} == during


def test_what_cannot_be_read_counts_as_stopped(world):
    async def work(pool):
        async with pool.connection() as conn:
            await conn.execute("ALTER TABLE nettrades_setting RENAME TO gone")
        state = await supervisor.route({"intent": "action"})
        return state["analysis"], await agent_stop.in_force()

    assert world(work) == (agent_stop.SAID, True)
    assert world.asked == []


def test_a_server_without_a_database_has_no_such_setting():
    assert asyncio.run(agent_stop.in_force()) is False
