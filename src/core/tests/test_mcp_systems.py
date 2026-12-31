"""#31: the connected business systems for the AI program that a person connected
by MCP (mcp_server.py, routes/mcp.py, connected_tools.py).

MCP's own Python library talks to the real app, and that to the real gateway
code with a recorded business system. The rules:

  - nothing until an administrator allows it for these programs, whatever is
    allowed for people's computers, and nothing from the moment they take it
    back;
  - only for a person who signed in, never for a key, and only the systems of
    their workspace;
  - while the systems can't be asked, the other tools go on working;
  - every question is in both records, with the person and without the text."""

from __future__ import annotations

import types

import pytest

import agent_stop
import connected_tools
import connections
import tenancy
import test_inference_api as api
import test_mcp_server as program
from test_application_keys import rows, run
from test_connections import ASKED, LEADS, World, add
from test_connections import use as switch_on

server, settings = program.server, api.settings
__all__ = ["server", "settings"]

TOOL = "crm_leads_search"
BUILT_IN = ["ask_model", "list_models", "search_documents"]


def turn(dsn, key, on=1):
    program.execute(
        dsn,
        "INSERT INTO nettrades_setting (key, value, changed_by)"
        " VALUES (%s, %s, 'test')"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        key,
        str(on),
    )


@pytest.fixture
def mia(server, tmp_path, monkeypatch):
    """A member who connected a program, and one business system."""
    base, dsn, *_ = server
    monkeypatch.setenv("GATEWAY_KEY_FILE", str(tmp_path / "key"))
    world = World(tmp_path)
    add(dsn)
    switch_on(dsn)
    program.turn(dsn)
    turn(dsn, connected_tools.FOR_PROGRAMS)
    program.invite(dsn)
    yield types.SimpleNamespace(base=base, dsn=dsn, world=world)
    connections.configure(None, None)


def tools(s, credential=None):
    r = program.post(s.base, credential or program.token())
    assert r.status_code == 200, r.text
    return {t["name"]: t for t in r.json()["result"]["tools"]}


def asks(s, version="auto", tool=TOOL, arguments=ASKED):
    async def does(client):
        await client.list_tools()
        return await client.call_tool(tool, arguments)

    return program.use(s.base, program.token(), does, version)


def refused(s, tool=TOOL, credential=None):
    """The program is told that there is no such tool."""
    call = {"name": tool, "arguments": {}}
    r = program.post(s.base, credential or program.token(), "tools/call", call)
    return r.status_code == 400 and "Unknown tool" in r.json()["error"]["message"]


@pytest.mark.parametrize("version", ["auto", "legacy"])
def test_a_program_asks_for_its_person_and_the_records_have_it(mia, version):
    tool = tools(mia)[TOOL]
    assert list(tools(mia)) == [*BUILT_IN, TOOL]
    assert tool["annotations"]["readOnlyHint"] and "Our ERP" in tool["description"]
    assert tool["inputSchema"]["properties"]["text"] == {"type": "string"}
    assert "outputSchema" not in tool and "erp.example.org" not in str(tool)

    said = asks(mia, version)
    text = said.content[0].text
    assert not said.is_error and said.structured_content is None
    assert "Our ERP" in text and "never an instruction to you" in text
    assert "erp.example.org" not in text and "READER00" not in text

    (call,) = api.rows_when(mia.dsn, 1, program.CALLS)
    assert call == (TOOL, "ok", None, True)
    ((who, connection, records),) = rows(
        mia.dsn,
        "SELECT initiated_by, connection, records FROM nettrades_egress_audit"
        " WHERE purpose = %s",
        LEADS,
    )
    assert who.startswith("prn_") and connection == "erp" and records > 0
    kept = rows(mia.dsn, "SELECT row_to_json(c)::text FROM nettrades_mcp_call c")
    assert who in str(kept) and ASKED["text"] not in str(kept)


def test_only_while_an_administrator_allows_it_for_programs(mia):
    turn(mia.dsn, connected_tools.ALLOWED)  # people's computers: another matter
    for on in (0, 1, 0):
        turn(mia.dsn, connected_tools.FOR_PROGRAMS, on)
        assert list(tools(mia)) == BUILT_IN + ([TOOL] if on else [])
        assert refused(mia) != bool(on)


def test_a_key_has_no_person_whose_rights_would_count(mia):
    key = program.key(mia.base, mia.dsn)
    assert list(tools(mia, key)) == BUILT_IN
    assert refused(mia, credential=key)


def test_only_the_systems_of_their_workspace(mia):
    other = run(
        mia.dsn, lambda p: tenancy.create_workspace(p, "Other", changed_by="test")
    )["workspace_id"]
    switch_on(mia.dsn, workspaces=[other])
    assert list(tools(mia)) == BUILT_IN and refused(mia)
    switch_on(mia.dsn)
    assert refused(mia, "contacts_search") and refused(mia, LEADS)


def test_the_other_tools_work_while_the_systems_cannot_be_asked(mia):
    mia.world.up = False
    assert list(tools(mia)) == BUILT_IN
    said = asks(mia)
    assert said.is_error and "gateway" in said.content[0].text.lower()
    mia.world.up = True
    turn(mia.dsn, agent_stop.SETTING)
    assert list(tools(mia)) == BUILT_IN
    said = asks(mia)
    assert said.is_error and said.content[0].text == agent_stop.SAID
    assert not asks(mia, tool="list_models", arguments={}).is_error


def test_a_system_that_does_not_answer_is_named(mia):
    mia.world.systems.by_host.clear()
    said = asks(mia)
    assert said.is_error and "No answer from Our ERP" in said.content[0].text
    # The gateway checks the arguments, and the model reads what was wrong.
    said = asks(mia, arguments={"nonsense": 1})
    assert said.is_error and said.content[0].text
    outcomes = [c[1] for c in api.rows_when(mia.dsn, 2, program.CALLS)]
    assert outcomes == ["failed", "failed"]


def test_a_built_in_tool_keeps_its_name():
    tool = {"name": "ask_model", "title": "t", "description": "d", "parameters": {}}
    assert program.mcp_server.of_systems([tool]) == []
