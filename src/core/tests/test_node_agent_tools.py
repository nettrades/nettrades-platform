"""#645: whether a model on the organisation's NODEs may look into folders.

An administrator allows it. The NODEs get the answer with every heartbeat;
what a NODE does with it is tested with the daemon.
"""

from __future__ import annotations

import pytest

import node_policy as np_
import test_node_policy as base
from test_node_policy import DEFAULT, KEY, q, run

infra = base.infra
WITHOUT = {k: v for k, v in DEFAULT.items() if k != "agent_tools"}
WITHOUT_BOTH = {k: v for k, v in WITHOUT.items() if k != "agent_changes"}


def test_it_is_off_until_it_is_allowed_and_the_nodes_are_told(infra):
    async def go(pool):
        np_.configure(pool)
        try:
            first = await np_.for_nodes()
            await np_.set_policy(
                pool, {**DEFAULT, "agent_tools": True}, changed_by="ada"
            )
            return first, await np_.for_nodes()
        finally:
            np_.configure(None)

    first, then = run(infra, go)
    assert first["agent_tools"] is False and then["agent_tools"] is True
    ((previous, now, who),) = q(
        infra, "SELECT previous, policy, changed_by FROM nettrades_node_policy_change"
    )
    assert (previous["agent_tools"], now["agent_tools"]) == (False, True)
    assert who == "ada"


@pytest.mark.parametrize("odd", ["true", 1, 0, {}, []])
def test_only_yes_or_no(odd):
    with pytest.raises(ValueError, match="agent_tools is true or false"):
        np_.validate({**DEFAULT, "agent_tools": odd})


def test_the_api_leaves_it_alone_when_it_is_left_out(monkeypatch, infra, pg_database):
    with base._client(monkeypatch, infra, pg_database) as c:
        r = c.put("/node-policy", headers=KEY, json={**DEFAULT, "agent_tools": True})
        assert r.status_code == 200 and r.json()["agent_tools"] is True, r.text
        r = c.put("/node-policy", headers=KEY, json=WITHOUT)
        assert r.status_code == 200 and r.json()["agent_tools"] is True, r.text
        r = c.put("/node-policy", headers=KEY, json={**DEFAULT, "agent_tools": None})
        assert r.json()["agent_tools"] is True, r.text
        r = c.put("/node-policy", headers=KEY, json=DEFAULT)
        assert r.json()["agent_tools"] is False
        assert c.get("/node-policy", headers=KEY).json()["agent_tools"] is False


# Changing files (#645): a second yes, which counts only with the first.
LOOK = {**DEFAULT, "agent_tools": True}
CHANGE = {**LOOK, "agent_changes": True}


@pytest.mark.parametrize("odd", ["true", 1, 0, {}, []])
def test_changes_are_only_yes_or_no(odd):
    with pytest.raises(ValueError, match="agent_changes is true or false"):
        np_.validate({**DEFAULT, "agent_changes": odd})


def test_changes_need_a_model_that_may_look(monkeypatch, infra, pg_database):
    with base._client(monkeypatch, infra, pg_database) as c:

        def put(body):
            return c.put("/node-policy", headers=KEY, json=body)

        r = put({**DEFAULT, "agent_changes": True})
        assert r.status_code == 422 and "may not look into folders" in r.text
        assert c.get("/node-policy", headers=KEY).json()["agent_changes"] is False
        assert put(LOOK).json()["agent_changes"] is False
        assert put(CHANGE).json()["agent_changes"] is True
        # An older program that doesn't know of it leaves it as it is.
        old = {k: v for k, v in LOOK.items() if k != "agent_changes"}
        assert put(old).json()["agent_changes"] is True
        # Without looking there is no changing, also for that program.
        assert put({**old, "agent_tools": False}).json()["agent_changes"] is False
        assert put(old).json()["agent_changes"] is False, "it doesn't come back"
        assert put(WITHOUT_BOTH).status_code == 200


def test_the_nodes_are_told_of_both(infra):
    async def go(pool):
        np_.configure(pool)
        try:
            await np_.set_policy(pool, CHANGE, changed_by="ada")
            both = await np_.for_nodes()
            # The release before this one names only its own columns.
            q(
                infra,
                "UPDATE nettrades_node_policy SET agent_tools = false RETURNING true",
            )
            return both, await np_.for_nodes()
        finally:
            np_.configure(None)

    both, then = run(infra, go)
    assert (both["agent_tools"], both["agent_changes"]) == (True, True)
    assert (then["agent_tools"], then["agent_changes"]) == (False, False)
    ((now,),) = q(infra, "SELECT policy FROM nettrades_node_policy_change")
    assert now["agent_changes"] is True
