"""Reading other people's conversations (#622): conversation_access.py behind
its routes, with a real database and real encryption."""

import json

import psycopg
import pytest

import conversation_access
import test_conversation_rules as rules
import test_conversations
import test_files
from test_application_keys import SERVICE, execute, rows

coordinator = test_files.coordinator
setup = test_files.setup
before_the_app_starts = test_conversations.before_the_app_starts
model = test_conversations.model
mia, boss = rules.mia, rules.boss
ask, new, old = test_conversations.ask, test_conversations.new, rules.old
URL = "/conversation-access"


@pytest.fixture
def ann(setup):
    """Who reads: a member of no workspace, with no role of an administrator."""
    return setup.person("ann", None)


def give(setup, who, to, status=201, **more):
    body = {"reader": to[1], "reason": "Audit 2026", "days": 14} | more
    r = setup.client.post(URL, headers=who, json=body)
    assert r.status_code == status, r.text
    return r.json()["access"][0]["access_id"] if status == 201 else r.json()


def look(setup, who, access, path="/conversations", **params):
    return setup.client.get(f"{URL}/{access}{path}", headers=who, params=params)


def listed(setup, who, access):
    r = look(setup, who, access)
    assert r.status_code == 200, r.text
    return [c["conversation_id"] for c in r.json()["conversations"]]


def records(setup):
    return rows(
        setup.dsn,
        "SELECT action, target, detail, changed_by FROM nettrades_audit"
        " WHERE domain = 'conversation' AND action LIKE '%%access' ORDER BY entry",
    )


def test_the_reader_sees_every_message_and_every_look_is_recorded(
    setup, model, mia, boss, ann
):
    c = new(setup, mia[0])
    assert ask(setup, mia[0], c, "What is a hedge?", instructions="Be brief").is_success
    # The same question in other words: both stay.
    assert ask(setup, mia[0], c, "What is a hedgerow?").is_success
    access = give(setup, boss, ann, people=[mia[1]])

    r = look(setup, ann[0], access)
    (shown,) = r.json()["conversations"]
    assert (
        shown["title"] == "What is a hedge?" and shown["person"] and shown["workspace"]
    )
    assert not shown["taken_off"]
    r = look(setup, ann[0], access, f"/conversations/{mia[1]}/{c}")
    assert r.status_code == 200, r.text
    said = [m["content"] for m in r.json()["messages"]]
    assert said[0] == "What is a hedge?" and said[2] == "What is a hedgerow?"
    assert r.json()["messages"][0]["instructions"] == "Be brief"
    assert not r.json()["earlier"]

    given, first, second = records(setup)
    assert given[:2] == ("give_access", access) and given[2]["people"] == [mia[1]]
    assert first == ("list_access", access, {"conversations": [c]}, ann[1])
    detail = {"access": access, "person": mia[1], "messages": [1, 4]}
    # The chat shows the way to them only to who may read.
    for who, reads in ((ann, True), (mia, False)):
        r = setup.client.get("/conversations/rules", headers=who[0])
        assert r.json()["reads_others"] is reads
    assert second == ("read_access", c, detail, ann[1])
    # Neither the reason nor what was said is in the record.
    assert "Audit" not in str(records(setup)) and "hedge" not in str(records(setup))


def test_without_an_access_nobody_reads(setup, mia, boss, ann):
    c = old(setup, mia[0], 1)
    access = give(setup, boss, ann, people=[mia[1]])
    rob = setup.person("rob", setup.default)
    auditor = setup.person("eve", None, tenant_role="auditor")
    one = f"/conversations/{mia[1]}/{c}"
    # Also not the administrator who gave it, nor the person it is about.
    for who in (boss, rob[0], auditor[0], mia[0]):
        for path in ("/conversations", one, "/download"):
            assert look(setup, who, access, path).status_code == 404
        assert setup.client.get(URL + "/mine", headers=who).json() == {"access": []}
    for path in ("/conversations", one, "/download"):
        r = setup.client.get(f"{URL}/{access}{path}", headers=SERVICE)
        assert r.status_code == 403
        assert setup.client.get(f"{URL}/{access}{path}").status_code == 401
    assert [a for a, *_ in records(setup)] == ["give_access"]


def test_only_what_it_covers(setup, mia, boss, ann):
    research = setup.workspace()
    setup.join(mia[1], research)
    rob = setup.person("rob", research)
    here = old(setup, mia[0], 100)
    there = old(setup, mia[0], 10, workspace=research)
    robs = old(setup, rob[0], 5, workspace=research)

    def of(**scope):
        access = give(setup, boss, ann, **scope)
        found = listed(setup, ann[0], access)
        # What isn't in the list can't be opened either.
        for c, pid in ((here, mia[1]), (there, mia[1]), (robs, rob[1])):
            r = look(setup, ann[0], access, f"/conversations/{pid}/{c}")
            assert r.status_code == (200 if c in found else 404)
        # Nor with the ID of somebody else.
        assert look(setup, ann[0], access, f"/conversations/{rob[1]}/{here}").is_error
        return found

    assert of(people=[mia[1]]) == [there, here]
    assert of(workspaces=[research]) == [robs, there]
    assert of(people=[mia[1]], workspaces=[research]) == [there]
    (day,) = rows(setup.dsn, "SELECT ((now() AT TIME ZONE 'UTC')::date - 50)::text")[0]
    assert of(people=[mia[1]], last_day=day) == [here]
    assert of(workspaces=[research, setup.default], first_day=day) == [robs, there]


def test_it_ends_by_itself_and_when_an_administrator_ends_it(setup, mia, boss, ann):
    c = old(setup, mia[0], 1)
    first = give(setup, boss, ann, people=[mia[1]])
    second = give(setup, boss, ann, people=[mia[1]])
    r = setup.client.delete(f"{URL}/{first}", headers=boss)
    assert [a["access_id"] for a in r.json()["access"]] == [second]
    assert setup.client.delete(f"{URL}/{first}", headers=boss).status_code == 404
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation_access SET ends_at = now()"
        " WHERE access_id = %s",
        second,
    )
    for access in (first, second):
        for path in ("/conversations", f"/conversations/{mia[1]}/{c}", "/download"):
            assert look(setup, ann[0], access, path).status_code == 404
    mine = setup.client.get(URL + "/mine", headers=ann[0])
    assert mine.json() == {"access": []}


def test_a_closed_account_reads_nothing(setup, mia, boss, ann):
    old(setup, mia[0], 1)
    access = give(setup, boss, ann, people=[mia[1]])
    execute(
        setup.dsn,
        "UPDATE nettrades_principal SET disabled_at = now(), disabled_by = 't'"
        " WHERE principal_id = %s",
        ann[1],
    )
    assert look(setup, ann[0], access).status_code in (401, 403)
    assert "open account" in give(setup, boss, ann, 422, people=[mia[1]])["detail"]


def test_an_administrator_gives_it_to_somebody_else(setup, mia):
    ada = setup.person("ada", None, tenant_role="admin")
    # Alone there is nobody who could give it.
    execute(
        setup.dsn,
        "DELETE FROM nettrades_tenant_role WHERE role IN ('owner', 'admin')"
        " AND principal_id <> %s",
        ada[1],
    )
    give(setup, ada[0], ada, people=[mia[1]])
    setup.person("ben", None, tenant_role="admin")
    refused = give(setup, ada[0], ada, 422, people=[mia[1]])
    assert "another administrator" in refused["detail"]


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"first_day": "2026-01-01"},
        {"people": ["x"]},
        {"workspaces": ["wsp_" + "1" * 26] * 101},
        {"people": ["prn_" + "0" * 26]},
        {"workspaces": ["wsp_" + "1" * 26]},
        {"days": 0},
        {"days": 91},
        {"days": True},
        {"reason": " "},
        {"reader": "prn_" + "0" * 26},
        {"everything": True},
        {"first_day": "2026-02-01", "last_day": "2026-01-01"},
    ],
)
def test_what_is_not_valid(setup, mia, boss, ann, more):
    scope = {} if more in ({}, {"first_day": "2026-01-01"}) else {"people": [mia[1]]}
    give(setup, boss, ann, 422, **(scope | more))
    assert setup.client.get(URL, headers=boss).json()["access"] == []


def test_who_gives_and_who_sees_them(setup, mia, boss, ann):
    give(setup, boss, ann, people=[mia[1]])
    auditor = setup.person("eve", None, tenant_role="auditor")[0]
    found = setup.client.get(URL, headers=auditor).json()
    assert not found["may_change"] and found["access"][0]["reason"] == "Audit 2026"
    assert setup.client.get(URL, headers=boss).json()["may_change"]
    access = found["access"][0]["access_id"]
    for who in (auditor, mia[0], ann[0]):
        body = {"reader": ann[1], "reason": "x", "days": 1, "people": [mia[1]]}
        assert setup.client.post(URL, headers=who, json=body).status_code == 403
        assert setup.client.delete(f"{URL}/{access}", headers=who).status_code == 403
    assert setup.client.get(URL, headers=mia[0]).status_code == 403


def test_administrators_auditors_and_the_reader_are_told(setup, mia, boss, ann):
    give(setup, boss, ann, people=[mia[1]])
    told = rows(
        setup.dsn,
        "SELECT principal_id, roles, title, body, link FROM nettrades_notification"
        " WHERE kind = 'security' ORDER BY principal_id NULLS FIRST",
    )
    assert [t[0] for t in told] == [None, ann[1]]
    assert sorted(told[0][1]) == ["admin", "auditor"]
    assert told[1][4] == "/reading"
    assert "Audit" not in str(told) and mia[1] not in str(told)


def test_what_a_person_took_off_their_list_is_there_while_it_is_kept(
    setup, mia, boss, ann
):
    rules.choose(setup, boss, rules.rule(keep_days=30))
    kept, gone = old(setup, mia[0], 5), old(setup, mia[0], 40)
    for c in (kept, gone):
        assert setup.client.delete(f"/conversations/{c}", headers=mia[0]).is_success
    access = give(setup, boss, ann, people=[mia[1]])
    # The job hasn't removed the second one yet, and still nobody sees it.
    assert rules.stored(setup) == {kept, gone}
    r = look(setup, ann[0], access).json()["conversations"]
    assert [(c["conversation_id"], c["taken_off"]) for c in r] == [(kept, True)]
    one = f"/conversations/{mia[1]}/{gone}"
    assert look(setup, ann[0], access, one).status_code == 404
    # A hold keeps it, so it can be read.
    rules.hold(setup, boss, people=[mia[1]])
    assert listed(setup, ann[0], access) == [kept, gone]


def test_nothing_is_shown_that_cannot_be_recorded(setup, mia, boss, ann, monkeypatch):
    c = old(setup, mia[0], 1)
    access = give(setup, boss, ann, people=[mia[1]], may_download=True)

    async def broken(*_):
        raise psycopg.OperationalError("no room")

    monkeypatch.setattr(conversation_access, "_record", broken)
    for path in ("/conversations", f"/conversations/{mia[1]}/{c}", "/download"):
        r = look(setup, ann[0], access, path)
        assert r.status_code == 503 and "no room" not in r.text


def test_a_copy_only_when_it_is_allowed(setup, model, mia, boss, ann, monkeypatch):
    ids = [old(setup, mia[0], n) for n in range(1, 4)]
    no = give(setup, boss, ann, people=[mia[1]])
    assert look(setup, ann[0], no, "/download").status_code == 403
    access = give(setup, boss, ann, people=[mia[1]], may_download=True)
    r = look(setup, ann[0], access, "/download")
    assert r.status_code == 200 and r.headers["cache-control"] == "private, no-store"
    lines = [json.loads(x) for x in r.text.splitlines()]
    assert [x["conversation_id"] for x in lines] == ids
    assert lines[0]["messages"][0]["content"] == "x"
    assert records(setup)[-1] == (
        "download_access", access, {"conversations": ids}, ann[1],
    )  # fmt: skip


def test_the_lists_come_in_pages(setup, mia, boss, ann):
    ids = [old(setup, mia[0], n // 2, agents=n % 3 == 0) for n in range(7)]
    for scope in ({"people": [mia[1]]}, {"workspaces": [setup.default]}):
        access, seen, before = give(setup, boss, ann, **scope), [], None
        while True:
            params = {"limit": 2} | ({"before": before} if before else {})
            r = look(setup, ann[0], access, **params).json()
            seen += [c["conversation_id"] for c in r["conversations"]]
            before = r["next"]
            if not before:
                break
        assert len(seen) == 7 and set(seen) == set(ids)
    assert look(setup, ann[0], access, before="x").status_code == 422


def test_a_long_conversation_comes_in_parts(setup, mia, boss, ann, monkeypatch):
    messages = [
        {"role": ("user", "assistant")[n % 2], "content": f"m{n}"} for n in range(5)
    ]
    body = {"title": "t", "created_at": "2026-01-01T00:00:00Z", "messages": messages}
    there = {"X-NETTRADES-Workspace": setup.default}
    r = setup.client.post("/conversations/upload", headers=mia[0] | there, json=body)
    path = f"/conversations/{mia[1]}/{r.json()['conversation_id']}"
    access = give(setup, boss, ann, people=[mia[1]])
    monkeypatch.setattr(conversation_access, "MAX_MESSAGES", 3)
    last = look(setup, ann[0], access, path).json()
    assert [m["content"] for m in last["messages"]] == ["m2", "m3", "m4"]
    assert last["earlier"]
    first = look(setup, ann[0], access, path, before=3).json()
    assert [m["content"] for m in first["messages"]] == ["m0", "m1"]
    assert not first["earlier"]


def test_a_person_has_no_way_to_it_in_the_database(setup, mia):
    with psycopg.connect(setup.dsn) as c:
        c.execute("SET LOCAL ROLE nettrades_workspace_scope")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("SELECT * FROM nettrades_conversation_access")


def test_an_administrators_own_conversations_page_shows_only_theirs(setup, mia, boss):
    """The access changes nothing about /conversations."""
    c = old(setup, mia[0], 1)
    assert setup.client.get(f"/conversations/{c}", headers=boss).status_code == 404
