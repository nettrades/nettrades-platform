"""#321: the organisation's rule for updates of NETTRADES on its computers.

Two settings, and every heartbeat carries them. What the Launcher does with
them is tested in launcher/test/update-majors.test.js, and the way through the
NODE in nettrades-node/internal/policy/updates_test.go.
"""

from __future__ import annotations

import json

import node_policy
import settings
import test_node_policy as base
import updates
from test_node_policy import run

infra = base.infra


def _told(infra, **chosen) -> list[dict]:
    """What the NODEs hear at first, and after the administrator's choice."""

    async def go(pool):
        node_policy.configure(pool)
        try:
            said = [(await node_policy.for_nodes())["updates"]]
            for name, value in chosen.items():
                await settings.change(
                    pool, f"computers.{name}", value, changed_by="ada"
                )
            node_policy.configure(pool)  # as after CHATS_FOR_SECONDS
            return [*said, (await node_policy.for_nodes())["updates"]]
        finally:
            node_policy.configure(None)

    return run(infra, go)


def test_updates_come_by_themselves_until_an_administrator_decides(infra):
    first, then = _told(infra, update_by_themselves=0, update_wait_days=7)
    assert first == {"by_themselves": True, "wait_days": 0, "major": 0}
    assert then == {"by_themselves": False, "wait_days": 7, "major": 0}


def test_the_computers_hear_which_major_version_this_coordinator_has(infra):
    # Its updater says which version is installed, also when a newer one waits.
    report = {
        "installed": "2.4.1",
        "next": {"version": "3.0.0"},
        "fixed": [],
        "policy": {},
        "history": [],
    }

    async def go(pool):
        await updates.exchange(pool, updates.read_report(json.dumps(report).encode()))
        node_policy.configure(pool)
        try:
            return (await node_policy.for_nodes())["updates"]
        finally:
            node_policy.configure(None)

    assert run(infra, go) == {"by_themselves": True, "wait_days": 0, "major": 2}


def test_while_the_choice_can_not_be_read_none_is_looked_for(infra, monkeypatch):
    async def broken(pool, key):
        raise OSError("no database")

    monkeypatch.setattr(settings, "value", broken)
    first, _ = _told(infra)
    assert first == node_policy.UPDATES_UNREADABLE
    assert first["by_themselves"] is False


def test_heartbeats_do_not_ask_the_database_each_time(infra, monkeypatch):
    asked = []
    value = settings.value

    async def counted(pool, key):
        asked.append(key)
        return await value(pool, key)

    monkeypatch.setattr(settings, "value", counted)

    async def go(pool):
        node_policy.configure(pool)
        try:
            for _ in range(50):
                await node_policy.for_nodes()
        finally:
            node_policy.configure(None)

    run(infra, go)
    assert len([k for k in asked if k.startswith("computers.")]) == 2
