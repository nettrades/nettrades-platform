"""#646: which programs with tools people may add on the organisation's NODEs.

The administrator lists each command with its arguments. The NODEs get the
list with every heartbeat; what a NODE does with it is tested with the daemon
(internal/policy, internal/agent).
"""

from __future__ import annotations

import json

import pytest

import node_policy as np_
import test_node_policy as base
from test_node_policy import DEFAULT, KEY, q, run

infra = base.infra
NOTES = {"command": "npx", "args": ["-y", "notes@1.2.3"]}
OTHER = {"command": "C:\\Tools\\Kalender für alle.exe", "args": []}


def test_there_are_none_until_one_is_allowed_and_the_nodes_are_told(infra):
    async def go(pool):
        np_.configure(pool)
        try:
            first = await np_.for_nodes()
            await np_.set_policy(
                pool, {**DEFAULT, "agent_servers": [NOTES, OTHER]}, changed_by="ada"
            )
            return first, await np_.for_nodes()
        finally:
            np_.configure(None)

    first, then = run(infra, go)
    assert first["agent_servers"] == [] and then["agent_servers"] == [NOTES, OTHER]
    ((previous, now),) = q(
        infra, "SELECT previous, policy FROM nettrades_node_policy_change"
    )
    assert (previous["agent_servers"], now["agent_servers"]) == ([], [NOTES, OTHER])


@pytest.mark.parametrize(
    "odd, why",
    [
        ("npx", "a list of at most 20"),
        ([{"command": str(i), "args": []} for i in range(21)], "a list of at most 20"),
        (["npx"], "exactly command and args"),
        ([{"command": "npx"}], "exactly command and args"),
        ([{**NOTES, "env": {"TOKEN": "x"}}], "exactly command and args"),
        ([{"command": 5, "args": []}], "are texts"),
        ([{"command": "npx", "args": [5]}], "are texts"),
        ([{"command": "npx", "args": "-y"}], "args is a list of at most 100"),
        ([{"command": "npx", "args": ["x"] * 101}], "args is a list of at most 100"),
        ([{"command": "", "args": []}], "a path, or the name"),
        ([{"command": " npx", "args": []}], "a path, or the name"),
        ([{"command": "npx\n", "args": []}], "a path, or the name"),
        ([{"command": "npx", "args": ["a\nb"]}], "ordinary text on one line"),
        ([{"command": "npx", "args": ["a\u202eb"]}], "ordinary text on one line"),
        ([NOTES, dict(NOTES)], "lists a program twice"),
        ([{"command": "npx", "args": ["ü" * 4000]}], "more than 8000 bytes"),
    ],
)
def test_what_a_list_can_be(odd, why):
    with pytest.raises(ValueError, match=why):
        np_.validate({**DEFAULT, "agent_servers": odd})


def test_the_largest_list_fits_in_the_database(infra):
    # Letters that don't get smaller when they are stored.
    args = [f"{i * 7919 % 100003:05d}" for i in range(98)]
    many = [{"command": f"/opt/{i}", "args": args[i::20]} for i in range(20)]
    room = np_.AGENT_SERVERS_BYTES - len(json.dumps(many).encode())
    many[0]["command"] += "x" * room

    async def go(pool):
        await np_.set_policy(pool, {**DEFAULT, "agent_servers": many}, changed_by="ada")
        return await np_.read(pool)

    assert run(infra, go)["agent_servers"] == many


def test_the_api(monkeypatch, infra, pg_database):
    with base._client(monkeypatch, infra, pg_database) as c:

        def put(body):
            return c.put("/node-policy", headers=KEY, json=body)

        r = put({**DEFAULT, "agent_servers": [NOTES]})
        assert r.status_code == 200 and r.json()["agent_servers"] == [NOTES], r.text
        assert c.get("/node-policy", headers=KEY).json()["agent_servers"] == [NOTES]
        # An older program that doesn't know of it leaves it as it is.
        old = {k: v for k, v in DEFAULT.items() if k != "agent_servers"}
        assert put(old).json()["agent_servers"] == [NOTES]
        assert put({**DEFAULT, "agent_servers": [NOTES, NOTES]}).status_code == 422
        assert put({**DEFAULT, "agent_servers": ["npx"]}).status_code == 422
        assert c.get("/node-policy", headers=KEY).json()["agent_servers"] == [NOTES]
        assert put(DEFAULT).json()["agent_servers"] == []


def test_a_list_that_cant_be_used_is_none(infra):
    async def go(pool):
        np_.configure(pool)
        try:
            await np_.set_policy(
                pool, {**DEFAULT, "agent_servers": [NOTES]}, changed_by="ada"
            )
            q(
                infra,
                "UPDATE nettrades_node_policy SET agent_servers ="
                ' \'[{"command": "npx", "args": [], "later": 1}]\' RETURNING true',
            )
            return await np_.for_nodes()
        finally:
            np_.configure(None)

    then = run(infra, go)
    assert then["agent_servers"] == [], "never passed on as it is"
    assert then["model_source"] == "catalogue", "and the rest still counts"
