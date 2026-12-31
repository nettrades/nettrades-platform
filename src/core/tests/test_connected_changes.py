"""#293: changes in business systems that a person approves, one by one.

The requests go through the real gateway code to a small Odoo
(gateway_world.py), so what counts is what arrived there.

  - nothing is changed before the person's yes, and exactly what they saw after
    it; no answer in time is a no;
  - a yes counts once, however many of them come at the same moment;
  - only the person it was proposed to can say it, also in the database;
  - what an administrator takes back in between counts: the switch, the tick,
    the address, the stop for all agents;
  - when nobody knows what became of it, that is what is said, and nothing is
    sent again;
  - the record of changes has who approved what, without the values."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

import agent_stop
import connected_changes
import connected_tools
import connections
import file_store
import files
import jobs
import tenancy
from test_application_keys import (
    SERVICE,
    bearer,
    execute,
    infra,
    new_key,
    rows,
    run,
    sign_in,
)
from test_connections import LEADS, add, base_coordinator, coordinator, use, world
from test_files import Vault

__all__ = ["base_coordinator", "coordinator", "infra", "world"]

UPDATE, CREATE = "crm.leads.update", "crm.leads.create"
TOOL = "crm_leads_update"
SWITCH = f"/settings/{connected_tools.ALLOWED}"
NEW_NAME = {"id": 7, "name": "New office"}
SECRET = "Muster-Umbau 4711"


@pytest.fixture
def mia(coordinator, tmp_path, monkeypatch):
    client, dsn, ada, world = coordinator
    # What is proposed is kept encrypted, with the keys of the file store.
    (tmp_path / "token").write_text("t")
    (tmp_path / "files").mkdir()
    vault = Vault()
    keyring = file_store.Transit(
        "http://bao", tmp_path / "token", transport=httpx.MockTransport(vault)
    )
    store = files.Files(file_store.LocalStore(tmp_path / "files"), keyring)
    monkeypatch.setattr(files, "_files", store)
    add(dsn)
    use(dsn, capabilities=[LEADS, UPDATE, CREATE])
    me, pid = sign_in(client, dsn, "mia", "member")
    assert client.put(SWITCH, headers=ada, json={"value": 1}).status_code == 200
    return client, dsn, ada, world, me, pid


def erp(world):
    return world.systems.by_host["erp.example.org"]


def propose(client, me, status=201, tool=TOOL, **args):
    r = client.post(
        "/connected-changes",
        headers=me,
        json={"tool": tool, "arguments": args or NEW_NAME},
    )
    assert r.status_code == status, r.text
    return r.json()


def answer(client, me, change, yes=True, status=200):
    way = "approve" if yes else "refuse"
    r = client.post(f"/connected-changes/{change['change_id']}/{way}", headers=me)
    assert r.status_code == status, r.text
    return r.json()


def states(dsn):
    return [
        s
        for s, in rows(
            dsn, "SELECT state FROM nettrades_connected_change ORDER BY change_id"
        )
    ]


def test_seen_approved_and_made_once(mia):
    client, dsn, _, world, me, pid = mia
    change = propose(client, me)
    assert (change["title"], change["system"], change["address"]) == (
        "Change a lead",
        "Our ERP",
        "erp.example.org",
    )
    assert change["record"] == {"id": 7, "name": "Office"}
    assert change["fields"] == [{"name": "name", "old": "Office", "new": "New office"}]
    assert change["state"] == "waiting" and erp(world).changes == []

    done = answer(client, me, change)
    assert (done["state"], done["record_id"], done["said"]) == ("done", "7", "")
    assert erp(world).records["crm.lead"][7]["name"] == "New office"
    for yes in (True, False):
        assert "isn't waiting" in answer(client, me, change, yes, 409)["detail"]
    assert len(erp(world).changes) == 1

    left = rows(
        dsn,
        "SELECT purpose, result, initiated_by, failed FROM nettrades_egress_audit"
        " WHERE purpose LIKE %s ORDER BY id",
        f"{UPDATE}%",
    )
    assert left == [(f"{UPDATE}.look", "ok", pid, False), (UPDATE, "ok", pid, False)]


def test_a_new_record_and_the_same_again_is_another_change(mia):
    client, _, _, world, me, _ = mia
    for n in (1, 2):
        change = propose(client, me, tool="crm_leads_create", name="Chairs")
        assert change["record"] is None
        assert answer(client, me, change)["record_id"] == str(7 + n)
    assert len(erp(world).changes) == 2


def test_no_and_no_answer_change_nothing(mia):
    client, dsn, _, world, me, _ = mia
    assert answer(client, me, propose(client, me), yes=False)["state"] == "refused"
    late = propose(client, me)
    execute(
        dsn,
        "UPDATE nettrades_connected_change SET until = now() WHERE change_id = %s",
        late["change_id"],
    )
    answer(client, me, late, status=409)
    found = client.get("/connected-changes", headers=me).json()["changes"]
    assert [c["state"] for c in found] == ["expired", "refused"]
    assert erp(world).changes == []


def test_many_answers_at_the_same_moment(mia):
    client, dsn, _, world, me, _ = mia
    change = propose(client, me)
    where = f"/connected-changes/{change['change_id']}/"

    def one(n):
        way = "approve" if n % 4 else "refuse"
        return client.post(where + way, headers=me).status_code

    with ThreadPoolExecutor(8) as many:
        said = list(many.map(one, range(16)))
    assert sorted(set(said)) == [200, 409] and said.count(200) == 1
    (state,) = states(dsn)
    assert len(erp(world).changes) == (state == "done")


def test_only_the_person_it_was_proposed_to(mia):
    client, dsn, ada, world, me, pid = mia
    change = propose(client, me)
    max_, other = sign_in(client, dsn, "max", "member")
    for who in (max_, ada):
        answer(client, who, change, status=409)
        answer(client, who, change, yes=False, status=409)
        assert client.get("/connected-changes", headers=who).json()["changes"] == []
    key = new_key(client, me, scopes=["agents", "models:read"])["key"]
    for headers, status in ((SERVICE, 403), (bearer(key), 403), ({}, 401)):
        answer(client, headers, change, status=status)
        assert client.get("/connected-changes", headers=headers).status_code == status
        r = client.post("/connected-changes", headers=headers, json={"tool": TOOL})
        assert r.status_code == status

    async def seen_as(pool, person):
        async with pool.connection() as conn, conn.transaction():
            async with tenancy.person_scope(conn, person):
                cur = await conn.execute(
                    "UPDATE nettrades_connected_change SET until = until"
                )
                return cur.rowcount

    assert run(dsn, lambda p: seen_as(p, other)) == 0
    assert run(dsn, lambda p: seen_as(p, pid)) == 1
    assert states(dsn) == ["waiting"] and erp(world).changes == []


def test_what_is_taken_back_in_between_counts(mia):
    client, dsn, ada, world, me, _ = mia
    ticked = [LEADS, UPDATE, CREATE]

    def switch(name, value):
        r = client.put(f"/settings/{name}", headers=ada, json={"value": value})
        assert r.status_code == 200

    change = propose(client, me)
    for off, on, status in (
        (lambda: use(dsn), lambda: use(dsn, capabilities=ticked), 422),
        (
            lambda: use(dsn, capabilities=ticked, enabled=False),
            lambda: use(dsn, capabilities=ticked),
            422,
        ),
        (
            lambda: switch(connected_tools.ALLOWED, 0),
            lambda: switch(connected_tools.ALLOWED, 1),
            403,
        ),
        (
            lambda: switch(agent_stop.SETTING, 1),
            lambda: switch(agent_stop.SETTING, 0),
            503,
        ),
        (
            lambda: execute(
                dsn, "UPDATE nettrades_connection SET endpoint = 'https://b.example'"
            ),
            lambda: execute(
                dsn,
                "UPDATE nettrades_connection SET endpoint = 'https://erp.example.org'",
            ),
            422,
        ),
    ):
        off()
        answer(client, me, change, status=status)
        on()
    assert erp(world).changes == [] and states(dsn) == ["waiting"]
    assert answer(client, me, change)["state"] == "done"


def test_somebody_else_changed_it_meanwhile(mia):
    client, _, _, world, me, _ = mia
    change = propose(client, me)
    erp(world).records["crm.lead"][7]["name"] = "Other"
    said = answer(client, me, change)
    assert said["state"] == "failed" and "nothing was done" in said["said"]
    assert erp(world).changes == []


@pytest.mark.parametrize("which", ("system", "gateway"))
def test_an_answer_that_gets_lost_is_said_and_not_sent_again(mia, which, monkeypatch):
    client, dsn, _, world, me, _ = mia
    change = propose(client, me)
    if which == "system":
        real, sent = erp(world), []

        def instead(r):
            if r.url.path.endswith("/write"):
                sent.append(1)
                raise httpx.ReadTimeout("no answer")
            real.instead = None
            try:
                return real(r)
            finally:
                real.instead = instead

        real.instead = instead
    else:

        async def lost(*a, **k):
            raise connections.NoAnswer("the Connector Gateway doesn't answer")

        monkeypatch.setattr(connections.Gateway, "change", lost)
    said = answer(client, me, change)
    assert said["state"] == "unknown" and "Look in the system" in said["said"]
    answer(client, me, change, status=409)
    (left,) = rows(
        dsn,
        "SELECT result FROM nettrades_egress_audit WHERE purpose = %s",
        UPDATE,
    )
    assert left == ("unknown",)
    assert which == "gateway" or sent == [1]


def test_a_server_that_stops_in_the_middle(mia):
    client, dsn, _, world, me, pid = mia
    change, young = propose(client, me), propose(client, me)
    execute(
        dsn,
        "UPDATE nettrades_connected_change SET state = 'doing',"
        " decided_at = now() - make_interval(mins => CASE change_id WHEN %s THEN 6"
        " ELSE 1 END)",
        change["change_id"],
    )
    for _ in range(2):
        run(dsn, lambda p: connected_changes._tidy(jobs.Work(p, 1, 1)))
    assert states(dsn) == ["unknown", "doing"]
    told = rows(
        dsn,
        "SELECT title FROM nettrades_notification WHERE principal_id = %s",
        pid,
    )
    assert len(told) == 1 and "Nobody knows" in told[0][0]
    answer(client, me, change, status=409)
    assert erp(world).changes == []


def test_the_record_has_who_and_what_and_no_values(mia):
    client, dsn, ada, _, me, pid = mia
    change = propose(client, me, id=7, name=SECRET, expected_revenue=5000)
    answer(client, me, change)
    found = client.get("/audit?domain=connection&limit=100", headers=ada).json()
    mine = [e for e in found["changes"] if e["action"].endswith("_change")]
    ended, approved = mine
    assert (approved["action"], approved["changed_by"]) == ("approved_change", pid)
    assert (ended["action"], ended["detail"]["result"]) == ("ended_change", "done")
    assert approved["detail"]["fields"] == ["name", "expected_revenue"]
    assert approved["detail"]["record"] == "7"
    kept = [
        str(r)
        for table in (
            "nettrades_connected_change",
            "nettrades_connection_change",
            "nettrades_egress_audit",
        )
        for r in rows(dsn, f"SELECT row_to_json(t)::text FROM {table} t")
    ]
    assert kept and SECRET not in str(kept) and "4711" not in str(kept)


def test_what_a_model_is_offered(mia):
    client, dsn, _, _, me, _ = mia

    def tools(more=""):
        found = client.get(f"/connected-tools{more}", headers=me).json()["tools"]
        return {t["name"]: t for t in found}

    # A Launcher that can't show a change isn't offered one, and can't ask so.
    assert set(tools()) == {"crm_leads_search"}
    r = client.post("/connected-tools", headers=me, json={"tool": TOOL})
    assert r.status_code == 404
    found = tools("?changes=true")
    assert set(found) == {"crm_leads_search", TOOL, "crm_leads_create"}
    tool = found[TOOL]
    assert tool["changes"] is True and "changes" not in found["crm_leads_search"]
    assert "has to allow it" in tool["description"]
    takes = tool["parameters"]
    assert takes["required"] == ["id"]
    assert takes["properties"]["deadline"] == {"type": "string", "format": "date"}
    assert takes["properties"]["system"]["enum"] == ["Our ERP"]
    assert "erp.example.org" not in json.dumps(found)
    # The questions of agents don't get to them either.
    assert set(run(dsn, lambda p: connections.offered(p, workspace_id=None))) == {LEADS}


def test_what_cannot_be_proposed(mia):
    client, dsn, ada, world, me, _ = mia
    for args, says in (
        ({"id": 999, "name": "x"}, "no record 999"),
        ({"id": 7, "name": "Office"}, "like that already"),
        ({"id": 7, "user": 1}, "doesn't take 'user'"),
        ({"id": 7, "name": "x", "system": "Another"}, "no such system"),
    ):
        assert says in propose(client, me, 422, **args)["detail"]
    propose(client, me, 404, tool="crm_leads_search")
    propose(client, me, 404, tool="projects_tasks_create")
    assert states(dsn) == []
    for _ in range(connected_changes.MOST_WAITING):
        change = propose(client, me)
    assert "waiting" in propose(client, me, 429)["detail"]
    answer(client, me, change, yes=False)
    propose(client, me)
    assert client.put(SWITCH, headers=ada, json={"value": 0}).status_code == 200
    propose(client, me, 403)


def test_two_systems_have_to_be_named(mia):
    client, dsn, _, world, me, _ = mia
    world.systems.by_host["b.example.org"] = type(erp(world))("19")
    add(dsn, name="erp2", title="Other ERP", endpoint="https://b.example.org")
    use(dsn, "erp2", title="Other ERP", capabilities=[UPDATE])
    assert "Other ERP, Our ERP" in propose(client, me, 422)["detail"]
    change = propose(client, me, **NEW_NAME, system="Our ERP")
    assert change["system"] == "Our ERP"


def test_pages_and_what_is_old(mia):
    client, dsn, _, _, me, _ = mia
    made = [propose(client, me)["change_id"] for _ in range(5)]
    seen, following = [], ""
    while following is not None:
        page = client.get(f"/connected-changes?limit=2{following}", headers=me).json()
        seen += [c["change_id"] for c in page["changes"]]
        following = page["next"] and f"&before={page['next']}"
    assert seen == made[::-1]
    assert client.get("/connected-changes?before=x", headers=me).status_code == 422
    execute(
        dsn,
        "UPDATE nettrades_connected_change SET asked_at = now() - interval '366 days'"
        " WHERE change_id = ANY(%s)",
        made[:2],
    )
    run(dsn, lambda p: connected_changes._tidy(jobs.Work(p, 1, 1)))
    assert len(states(dsn)) == 3
