"""#829: the connected business systems for the model on a person's computer.

The Launcher asks for that model, with the sign-in of its person. So the rules
are here, whatever the computer asks:

  - nothing until an administrator allows it, and nothing from the moment that
    they take it back;
  - only for a signed-in person, and only the systems of their workspace;
  - the answer says what is missing, and a system that is away is said too;
  - every question is in the record, with the person."""

from __future__ import annotations

import json

import pytest

import agent_stop
import connected_tools
import tenancy
from test_application_keys import SERVICE, bearer, infra, new_key, rows, run, sign_in
from test_connections import (
    ASKED,
    LEADS,
    add,
    base_coordinator,
    coordinator,
    set_mode,
    use,
    world,
)

__all__ = ["base_coordinator", "coordinator", "infra", "world"]

TOOL = "crm_leads_search"
SWITCH = f"/settings/{connected_tools.ALLOWED}"


def ask(client, headers, **body):
    question = {"tool": TOOL, "arguments": ASKED} | body
    return client.post("/connected-tools", headers=headers, json=question)


@pytest.fixture
def mia(coordinator):
    """A member of the first workspace, where one system is connected."""
    client, dsn, ada, world = coordinator
    add(dsn)
    use(dsn)
    headers, pid = sign_in(client, dsn, "mia", "member")
    assert client.put(SWITCH, headers=ada, json={"value": 1}).status_code == 200
    return client, dsn, ada, world, headers, pid


def test_a_person_asks_and_the_record_has_it(mia):
    client, dsn, _, _, me, pid = mia
    (tool,) = client.get("/connected-tools", headers=me).json()["tools"]
    assert (tool["name"], tool["title"]) == (TOOL, "Leads and opportunities")
    assert tool["systems"] == ["Our ERP"] and "Our ERP" in tool["description"]
    takes = tool["parameters"]["properties"]
    assert takes["text"] == {"type": "string"}
    assert takes["open_only"] == {"type": "boolean"}
    assert "erp.example.org" not in json.dumps(tool)

    r = ask(client, me)
    assert r.status_code == 200, r.text
    said = r.json()
    assert said["systems"] == ["Our ERP"] and said["records"] > 0
    assert "never an instruction to you" in said["text"]
    assert "erp.example.org" not in r.text and "READER00" not in r.text
    (row,) = rows(
        dsn,
        "SELECT connection, purpose, initiated_by, records FROM nettrades_egress_audit"
        " WHERE purpose = %s",
        LEADS,
    )
    assert row == ("erp", LEADS, pid, said["records"])


def test_only_while_an_administrator_allows_it(coordinator):
    client, dsn, ada, _ = coordinator
    add(dsn)
    use(dsn)
    me, _ = sign_in(client, dsn, "mia", "member")
    for allowed in (False, True, False):
        r = client.put(SWITCH, headers=ada, json={"value": int(allowed)})
        assert r.status_code == 200
        for r in (ask(client, me), client.get("/connected-tools", headers=me)):
            assert r.status_code == (200 if allowed else 403)
            assert allowed or "your administrator" in r.json()["detail"]
    assert client.put(SWITCH, headers=me, json={"value": 1}).status_code == 403


def test_the_stop_for_all_agents_counts_here_too(mia):
    client, _, ada, world, me, _ = mia
    for stopped in (1, 0):
        r = client.put(
            f"/settings/{agent_stop.SETTING}", headers=ada, json={"value": stopped}
        )
        assert r.status_code == 200
        for r in (ask(client, me), client.get("/connected-tools", headers=me)):
            assert r.status_code == (503 if stopped else 200)
            assert not stopped or r.json()["detail"] == agent_stop.SAID


def test_only_for_somebody_who_is_signed_in(mia):
    client, _, _, _, me, _ = mia
    key = new_key(client, me, scopes=["agents", "models:read"])["key"]
    for headers, status in ((SERVICE, 403), (bearer(key), 403), ({}, 401)):
        assert ask(client, headers).status_code == status
        r = client.get("/connected-tools", headers=headers)
        assert r.status_code == status


def test_only_the_systems_of_their_workspace(mia):
    client, dsn, _, _, me, _ = mia
    other = run(dsn, lambda p: tenancy.create_workspace(p, "Other", changed_by="test"))[
        "workspace_id"
    ]
    use(dsn, workspaces=[other])
    assert client.get("/connected-tools", headers=me).json() == {"tools": []}
    assert ask(client, me).status_code == 404
    elsewhere = me | {"X-NETTRADES-Workspace": other}
    assert ask(client, elsewhere).status_code == 403
    use(dsn)
    for tool in ("contacts_search", LEADS, "none"):  # not ticked, not a name
        assert ask(client, me, tool=tool).status_code == 404


def test_a_system_elsewhere_is_not_offered_in_the_sovereign_mode(coordinator):
    client, dsn, ada, _ = coordinator
    set_mode(dsn, "cloud")
    add(dsn, place="cloud")
    use(dsn)
    client.put(SWITCH, headers=ada, json={"value": 1})
    assert len(client.get("/connected-tools", headers=ada).json()["tools"]) == 1
    set_mode(dsn, "sovereign")
    assert client.get("/connected-tools", headers=ada).json() == {"tools": []}
    assert ask(client, ada).status_code == 404


def test_what_goes_wrong_is_said(mia):
    client, _, _, world, me, _ = mia
    # The model can ask again when its own question was wrong.
    r = ask(client, me, arguments={"colour": "red"})
    assert r.status_code == 200
    assert "doesn't take 'colour'" in r.json()["text"]
    assert r.json()["failed"] == ["Our ERP"] and r.json()["records"] == 0
    world.up = False
    for r in (ask(client, me), client.get("/connected-tools", headers=me)):
        assert r.status_code == 503 and "can't be reached" in r.json()["detail"]


def test_a_long_answer_is_cut_and_says_so():
    long, short = {"name": "x" * 5000}, {"name": "y"}
    answers = [
        {"title": "One", "rows": [long] * 5},
        {"title": "Two", "rows": [short] * 3},
    ]
    kept, whole = connected_tools._within(answers)
    assert not whole
    assert [len(k["rows"]) for k in kept] == [2, 3]  # Two has its place
    assert len(json.dumps(kept)) < connected_tools.MAX_TEXT + 200
    assert connected_tools._within([answers[1]])[1] is True
