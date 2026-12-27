"""How long conversations are kept, who may delete them, and holds (#622):
conversation_rules.py and what conversations.py deletes, behind the routes,
with a real database."""

import datetime as dt

import psycopg
import pytest

import conversation_rules as cr
import conversations
import test_conversations
import test_files
from routes import threads
from test_application_keys import execute, rows

coordinator = test_files.coordinator
setup = test_files.setup
before_the_app_starts = test_conversations.before_the_app_starts
new = test_conversations.new
model = test_conversations.model
run = test_files.run
URL = "/conversation-rules"
W = "wsp_" + "0" * 26


def rule(**more):
    return {name: more.get(name) for name in cr._RULE}


# -----------------------------------------------------------------------------
# What the rules mean
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "rules, workspace, kind, visible, hidden",
    [
        ([], W, "models", None, 0),
        ([rule(keep_days=30)], W, "models", None, 30),
        ([rule(delete_days=90)], W, "agents", 90, 0),
        ([rule(delete_days=90, people_delete="list")], W, "models", 90, 90),
        ([rule(delete_days=90, people_delete="no")], W, "models", 90, 90),
        ([rule(people_delete="list")], W, "models", None, None),
        (
            [rule(delete_days=90), rule(workspace_id=W, delete_days=0)],
            W,
            "models",
            None,
            0,
        ),
        (
            [rule(delete_days=90), rule(workspace_id=W, delete_days=0)],
            None,
            "models",
            90,
            0,
        ),
        (
            [rule(delete_days=90), rule(kind="agents", delete_days=10)],
            W,
            "agents",
            10,
            0,
        ),
        (
            [rule(kind="agents", delete_days=10), rule(workspace_id=W, delete_days=20)],
            W,
            "agents",
            20,
            0,
        ),
        # The longest keeping counts, and comes before deleting.
        (
            [rule(keep_days=365), rule(workspace_id=W, delete_days=20)],
            W,
            "models",
            365,
            365,
        ),
        (
            [rule(keep_days=365), rule(workspace_id=W, keep_days=5)],
            W,
            "models",
            None,
            365,
        ),
    ],
)
def test_what_a_set_of_rules_says(rules, workspace, kind, visible, hidden):
    s = cr.said(cr.checked(rules), workspace, kind)
    assert (s.visible, s.hidden) == (visible, hidden)


@pytest.mark.parametrize(
    "old, new, more",
    [
        ([], [rule(delete_days=0)], False),
        ([], [rule(delete_days=3650)], True),
        ([rule(delete_days=90)], [rule(delete_days=91)], False),
        ([rule(delete_days=90)], [rule(delete_days=89)], True),
        ([rule(keep_days=30)], [], True),
        ([rule(people_delete="no")], [rule(people_delete="list")], False),
        ([rule(people_delete="list")], [rule(people_delete="yes")], True),
        (
            [rule(workspace_id=W, delete_days=0), rule(delete_days=9)],
            [rule(delete_days=9)],
            True,
        ),
        (
            [rule(delete_days=9)],
            [rule(delete_days=9), rule(kind="agents", delete_days=5)],
            True,
        ),
        (
            [rule(delete_days=9)],
            [rule(delete_days=9), rule(kind="agents", keep_days=50)],
            False,
        ),
    ],
)
def test_what_deletes_more(old, new, more):
    assert cr.deletes_more(cr.checked(new), cr.checked(old)) is more


@pytest.mark.parametrize(
    "rules",
    [
        {},
        [{"delete": 3}],
        [rule(delete_days=-1)],
        [rule(delete_days=True)],
        [rule(delete_days=1.5)],
        [rule(delete_days=cr.MAX_DAYS + 1)],
        [rule(keep_days=90, delete_days=30)],
        [rule(kind="other", delete_days=3)],
        [rule(people_delete="maybe")],
        [rule(unrecorded=1)],
        [rule(unrecorded="yes")],
        [rule(workspace_id="x", delete_days=3)],
        [rule(delete_days=3), rule(delete_days=4)],
        [rule()] * (cr.MAX_RULES + 1),
    ],
)
def test_rules_that_are_not_valid(rules):
    with pytest.raises(cr.Invalid):
        cr.checked(rules)


# -----------------------------------------------------------------------------
# With a database
# -----------------------------------------------------------------------------
@pytest.fixture
def mia(setup):
    return setup.person("mia", setup.default)


@pytest.fixture
def boss(setup):
    return setup.person("boss", None, tenant_role="admin")[0]


def old(setup, who, days, *, agents=False, workspace=None):
    """A conversation whose last message is so many days old."""
    there = {"X-NETTRADES-Workspace": workspace or setup.default}
    body = {
        "title": "x",
        "created_at": "2026-01-01T00:00:00Z",
        "messages": [{"role": "user", "content": "x"}],
    }
    r = setup.client.post("/conversations/upload", headers=who | there, json=body)
    assert r.status_code == 201, r.text
    c = r.json()["conversation_id"]
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation SET agents = %s, created_at = now()"
        " - make_interval(days => %s), changed_at = now()"
        " - make_interval(days => %s) WHERE conversation_id = %s",
        agents,
        days,
        days,
        c,
    )
    return c


def stored(setup):
    found = {
        c
        for (c,) in rows(
            setup.dsn, "SELECT conversation_id FROM nettrades_conversation"
        )
    }
    # No message is left of one that is gone.
    messages = rows(setup.dsn, "SELECT conversation_id FROM nettrades_message")
    assert {c for (c,) in messages} <= found
    return found


def read(setup, who):
    r = setup.client.get(URL, headers=who)
    assert r.status_code == 200, r.text
    return r.json()


def choose(setup, who, *rules, status=200):
    body = {"version": read(setup, who)["version"], "rules": list(rules)}
    r = setup.client.put(URL, headers=who, json=body)
    assert r.status_code == status, r.text
    return r.json()


def the_days_pass(setup):
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation_rules SET counts_from = now()"
        " WHERE counts_from > now()",
    )
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation_hold SET ends_at = now()"
        " WHERE ends_at IS NOT NULL",
    )


def all_jobs(setup):
    return run(setup.dsn, conversations.clean) + run(setup.dsn, conversations.expire)


def test_nothing_is_deleted_until_an_administrator_chooses(setup, mia, boss):
    c = old(setup, mia[0], 30000)
    assert all_jobs(setup) == 0 and stored(setup) == {c}
    found = read(setup, boss)
    assert not found["decided"] and found["rules"] == [] and found["may_change"]
    # To keep them for ever is a decision too, and it counts at once.
    found = choose(setup, boss, rule(delete_days=0))
    assert found["decided"] and found["waits_until"] is None
    assert all_jobs(setup) == 0


def test_a_rule_that_deletes_waits_seven_days(setup, mia, boss):
    c, young = old(setup, mia[0], 100), old(setup, mia[0], 5)
    look = {"rules": [rule(delete_days=30)]}
    r = setup.client.post(URL + "/preview", headers=boss, json=look)
    assert r.json() == {"conversations": 1, "more": False}
    found = choose(setup, boss, rule(delete_days=30))
    wait = dt.datetime.fromisoformat(found["waits_until"]) - dt.datetime.now(
        dt.timezone.utc
    )
    assert 6.9 < wait.total_seconds() / 86400 <= 7 and found["until_then"] == []
    assert all_jobs(setup) == 0 and stored(setup) == {c, young}
    told = setup.client.get("/notifications", headers=boss).json()["notifications"]
    assert told[0]["kind"] == "conversation_rules" and told[0]["link"] == cr.LINK
    the_days_pass(setup)
    assert all_jobs(setup) == 1 and stored(setup) == {young}
    ((target, by, detail),) = rows(
        setup.dsn,
        "SELECT target, changed_by, detail FROM nettrades_audit WHERE action = 'expire'",
    )
    assert (target, by) == (setup.default, "system")
    assert detail == {"conversations": 1, "kind": "models"}


def test_a_change_is_taken_back_and_then_nothing_was_deleted(setup, mia, boss):
    c = old(setup, mia[0], 100)
    choose(setup, boss, rule(delete_days=0))
    choose(setup, boss, rule(delete_days=30))
    assert choose(setup, boss, rule(delete_days=0))["waits_until"] is None
    the_days_pass(setup)
    assert all_jobs(setup) == 0 and stored(setup) == {c}


def test_a_change_that_deletes_less_than_one_that_waits_keeps_its_day(setup, boss):
    first = choose(setup, boss, rule(delete_days=30))["waits_until"]
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation_rules SET counts_from = counts_from"
        " - interval '3 days'",
    )
    sooner = read(setup, boss)["waits_until"]
    assert sooner < first
    assert choose(setup, boss, rule(delete_days=60))["waits_until"] == sooner
    assert choose(setup, boss, rule(delete_days=20))["waits_until"] > sooner


def test_to_keep_longer_counts_at_once(setup, mia, boss):
    c = old(setup, mia[0], 100)
    choose(setup, boss, rule(delete_days=30))
    the_days_pass(setup)
    assert choose(setup, boss, rule(delete_days=30, keep_days=0), status=200)
    choose(setup, boss, rule(delete_days=200))
    assert all_jobs(setup) == 0 and stored(setup) == {c}


def test_workspaces_and_kinds_have_rules_of_their_own(setup, mia, boss):
    research = setup.workspace()
    setup.join(mia[1], research)
    kept = [
        old(setup, mia[0], 100, workspace=research),
        old(setup, mia[0], 20),
        old(setup, mia[0], 40, agents=True, workspace=research),
    ]
    old(setup, mia[0], 40)
    old(setup, mia[0], 20, agents=True)
    old(setup, mia[0], 60, agents=True, workspace=research)
    choose(
        setup,
        boss,
        rule(delete_days=30),
        rule(kind="agents", delete_days=10),
        rule(workspace_id=research, delete_days=0),
        rule(workspace_id=research, kind="agents", delete_days=50),
    )
    the_days_pass(setup)
    assert all_jobs(setup) == 3 and stored(setup) == set(kept)


def test_what_a_person_deletes_is_kept_as_long_as_the_rule_says(setup, mia, boss):
    who = mia[0]
    a, b = old(setup, who, 10), old(setup, who, 100)
    choose(setup, boss, rule(keep_days=30))
    for c in (a, b):
        assert (
            setup.client.delete(f"/conversations/{c}", headers=who).status_code == 204
        )
        assert setup.client.get(f"/conversations/{c}", headers=who).status_code == 404
    assert run(setup.dsn, conversations.clean) == 1 and stored(setup) == {a}
    # Only from their own list: kept as any other.
    choose(setup, boss, rule(keep_days=30, delete_days=365, people_delete="list"))
    the_days_pass(setup)
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation SET changed_at = now() - interval '200 days'",
    )
    assert all_jobs(setup) == 0 and stored(setup) == {a}
    execute(
        setup.dsn,
        "UPDATE nettrades_conversation SET changed_at = now() - interval '366 days'",
    )
    assert all_jobs(setup) == 1 and stored(setup) == set()


def test_people_who_may_not_delete(setup, mia, boss):
    who = mia[0]
    models, agents = old(setup, who, 1), old(setup, who, 1, agents=True)
    choose(setup, boss, rule(kind="models", people_delete="no"))
    r = setup.client.delete(f"/conversations/{models}", headers=who)
    assert r.status_code == 403 and "your organisation keeps" in r.json()["detail"]
    r = setup.client.delete("/conversations?all=true", headers=who)
    assert r.json() == {"deleted": 1}
    all_jobs(setup)
    assert stored(setup) == {models}
    told = setup.client.get("/conversations/rules", headers=who).json()["workspaces"]
    assert told == [
        {
            "workspace_id": setup.default,
            "models": {
                "keep_days": 0,
                "delete_days": None,
                "people_delete": "no",
                "unrecorded": False,
            },
            "agents": {
                "keep_days": 0,
                "delete_days": None,
                "people_delete": "yes",
                "unrecorded": False,
            },
        }
    ]
    # Somebody else's isn't there at all, whatever the rules say.
    rob = setup.person("rob", setup.default)[0]
    assert (
        setup.client.delete(f"/conversations/{models}", headers=rob).status_code == 404
    )


# -----------------------------------------------------------------------------
# Holds
# -----------------------------------------------------------------------------
def hold(setup, who, status=201, **more):
    body = {"name": "Case 7", "reason": "A claim is expected"} | more
    r = setup.client.post(URL + "/holds", headers=who, json=body)
    assert r.status_code == status, r.text
    return r.json()["holds"][0]["hold_id"] if status == 201 else r.json()


def test_a_hold_comes_before_every_rule_and_a_persons_delete(setup, mia, boss):
    who, pid = mia
    research = setup.workspace()
    setup.join(pid, research)
    a, b = old(setup, who, 100), old(setup, who, 100, workspace=research)
    rob = setup.person("rob", setup.default)[0]
    old(setup, rob, 100)
    choose(setup, boss, rule(delete_days=30))
    the_days_pass(setup)
    held = hold(setup, boss, people=[pid])
    assert setup.client.delete(f"/conversations/{a}", headers=who).status_code == 204
    # Nothing tells the person of it.
    assert "hold" not in setup.client.get("/conversations/rules", headers=who).text
    # Neither closing the account nor archiving the workspace lets it go.
    execute(
        setup.dsn,
        "UPDATE nettrades_principal SET disabled_at = now() WHERE principal_id = %s",
        pid,
    )
    execute(
        setup.dsn,
        "UPDATE nettrades_workspace SET archived_at = now() WHERE NOT is_default",
    )
    assert all_jobs(setup) == 1 and stored(setup) == {a, b}

    one = f"{URL}/holds/{held}"
    why = {"reason": "The claim is settled"}
    for wrong in ({}, {"reason": " "}):
        r = setup.client.post(one + "/end", headers=boss, json=wrong)
        assert r.status_code == 422
    assert read(setup, boss)["holds"][0]["ends_at"] is None
    ended = setup.client.post(one + "/end", headers=boss, json=why).json()["holds"][0]
    assert ended["ends_at"] is not None
    assert ended["end_reason"] == "The claim is settled"
    assert setup.client.post(one + "/end", headers=boss, json=why).status_code == 404
    assert all_jobs(setup) == 0  # it goes on for seven days
    again = setup.client.post(one + "/go-on", headers=boss)
    assert again.json()["holds"][0]["ends_at"] is None
    assert again.json()["holds"][0]["end_reason"] is None
    the_days_pass(setup)
    assert all_jobs(setup) == 0
    setup.client.post(one + "/end", headers=boss, json=why)
    the_days_pass(setup)
    found = read(setup, boss)
    assert found["holds"] == []
    # Who ended it and why can still be read.
    assert found["past_holds"][0]["hold_id"] == held
    assert found["past_holds"][0]["end_reason"] == "The claim is settled"
    assert all_jobs(setup) == 2 and stored(setup) == set()


def test_a_hold_of_a_time_and_a_workspace(setup, mia, boss):
    who, pid = mia
    research = setup.workspace()
    setup.join(pid, research)
    inside = old(setup, who, 100, workspace=research)
    old(setup, who, 100)
    old(setup, who, 200, workspace=research)
    old(setup, who, 50, workspace=research)
    choose(setup, boss, rule(delete_days=30))
    the_days_pass(setup)
    today = dt.datetime.now(dt.timezone.utc).date()
    first, last = (today - dt.timedelta(days=d) for d in (120, 80))
    hold(setup, boss, workspaces=[research], first_day=str(first), last_day=str(last))
    shown = read(setup, boss)["holds"][0]
    assert shown["workspaces"] == ["Research"] and shown["people"] == []
    # The preview leaves out what is held.
    look = {"rules": [rule(delete_days=10)]}
    r = setup.client.post(URL + "/preview", headers=boss, json=look)
    assert r.json()["conversations"] == 0
    assert all_jobs(setup) == 3 and stored(setup) == {inside}


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"name": " ", "everything": True},
        {"reason": "", "everything": True},
        {"people": ["prn_" + "0" * 26]},
        {"people": ["mia"]},
        {"workspaces": [W]},
        {"first_day": "2026-02-02", "last_day": "2026-02-01"},
        {"first_day": "2026-02-02", "everything": True},
    ],
)
def test_holds_that_are_not_valid(setup, boss, more):
    hold(setup, boss, status=422, **more)
    assert read(setup, boss)["holds"] == []


# -----------------------------------------------------------------------------
# Safe while it changes, and when something is wrong
# -----------------------------------------------------------------------------
def test_a_rule_and_a_hold_that_come_while_the_job_runs(setup, mia, boss, monkeypatch):
    who, pid = mia
    made = {old(setup, who, 100 + n) for n in range(6)}
    choose(setup, boss, rule(delete_days=30))
    the_days_pass(setup)
    monkeypatch.setattr(conversations, "BATCH", 2)
    loads = []
    load = cr.load

    async def then_a_hold(cur):
        loads.append(1)
        if len(loads) == 3:  # the job's own look, one batch, and now the second
            with psycopg.connect(setup.dsn, autocommit=True) as c:
                c.execute(
                    "INSERT INTO nettrades_conversation_hold (hold_id, name, reason,"
                    " people, created_by) VALUES (%s, 'n', 'r', %s, 'x')",
                    ("hld_" + "0" * 26, [pid]),
                )
        return await load(cur)

    monkeypatch.setattr(cr, "load", then_a_hold)
    assert run(setup.dsn, conversations.expire) == 2
    assert len(stored(setup) & made) == 4


def test_a_change_waits_for_what_is_being_deleted(setup, boss):
    """So a hold that was accepted can't be too late for a portion."""
    with psycopg.connect(setup.dsn) as c:
        c.execute(cr._LOCK.format("_shared"))
        with psycopg.connect(setup.dsn) as other:
            other.execute(cr._LOCK.format("_shared"))  # several jobs at a time
            other.rollback()
            other.execute("SET lock_timeout = '100ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                other.execute(cr._LOCK.format(""))


@pytest.mark.parametrize("wrong", ['[{"keep_years": 3}]', '["x"]'])
def test_rules_that_cannot_be_read_delete_nothing(setup, mia, boss, wrong):
    c = old(setup, mia[0], 100)
    choose(setup, boss, rule(delete_days=30))
    the_days_pass(setup)
    execute(
        setup.dsn, "UPDATE nettrades_conversation_rules SET rules = %s::jsonb", wrong
    )
    for job in (conversations.clean, conversations.expire):
        with pytest.raises(cr.Invalid):
            run(setup.dsn, job)
    r = setup.client.delete(f"/conversations/{c}", headers=mia[0])
    assert r.status_code == 503
    assert stored(setup) == {c}


def test_two_administrators_do_not_overwrite_each_other(setup, boss):
    choose(setup, boss, rule(delete_days=0))
    body = {"version": 0, "rules": []}
    r = setup.client.put(URL, headers=boss, json=body)
    assert r.status_code == 409 and "somebody else" in r.json()["detail"]


def test_chats_without_a_record_are_for_who_allows_them(
    setup, model, mia, boss, monkeypatch
):
    """Not until an administrator allows it, and then only there."""
    question = {
        "model": test_conversations.MODEL,
        "messages": [{"role": "user", "content": "Hello?"}],
    }
    asked, removed = [], []

    class Memory:
        async def adelete_thread(self, thread_id):
            removed.append(thread_id)

    class Graph:
        checkpointer = Memory()

    async def supervisor(graph, state, config=None):
        asked.append(state["thread_id"])
        return {"analysis": "Done."}

    monkeypatch.setattr(threads, "invoke_supervisor_with_retry", supervisor)
    monkeypatch.setattr(threads, "get_graph", lambda app: Graph())

    def ask():
        paths = "/v1/chat/completions", "/runs"
        answers = [setup.client.post(p, headers=mia[0], json=question) for p in paths]
        return [a.status_code for a in answers], answers

    codes, answers = ask()
    assert codes == [403, 403] and model.requests == [] and asked == []
    why = "your organisation doesn't allow chats without a record"
    assert answers[0].json()["error"]["message"] == why
    assert answers[1].json()["detail"] == why
    told = setup.client.get("/conversations/rules", headers=mia[0]).json()[
        "workspaces"
    ][0]
    assert not told["models"]["unrecorded"] and not told["agents"]["unrecorded"]

    allow = [rule(unrecorded=False), rule(kind="models", unrecorded=True)]
    assert choose(setup, boss, *allow)["waits_until"] is None
    assert ask()[0] == [200, 403] and len(model.requests) == 1
    choose(setup, boss, rule(unrecorded=True))
    assert ask()[0] == [200, 200]
    # What the agents remembered meanwhile is gone, and no text is stored.
    assert removed == asked and len(asked) == 1
    for table in ("nettrades_conversation", "nettrades_message"):
        assert rows(setup.dsn, f"SELECT count(*) FROM {table}") == [(0,)]
    # Taking it away counts at once, also while another change waits.
    assert choose(setup, boss, rule(unrecorded=False, delete_days=30))["waits_until"]
    assert ask()[0] == [403, 403]


def test_who_reads_and_who_changes(setup, mia, boss):
    auditor = setup.person("ada", None, tenant_role="auditor")[0]
    held = hold(setup, boss, everything=True)
    found = read(setup, auditor)
    assert found["may_change"] is False and found["holds"][0]["name"] == "Case 7"
    body = {"version": 0, "rules": []}
    calls = [
        ("PUT", URL, body),
        ("POST", URL + "/preview", {"rules": []}),
        ("POST", URL + "/holds", {"name": "a", "reason": "b", "everything": True}),
        ("POST", f"{URL}/holds/{held}/end", {"reason": "b"}),
        ("POST", f"{URL}/holds/{held}/go-on", None),
    ]
    operator = setup.person("olga", None, tenant_role="operator")[0]
    for who in (auditor, operator, mia[0]):
        for method, path, sent in calls:
            r = setup.client.request(method, path, headers=who, json=sent)
            assert r.status_code == 403, (method, path)
    for who in (operator, mia[0]):
        assert setup.client.get(URL, headers=who).status_code == 403


def test_every_change_is_recorded(setup, boss):
    choose(setup, boss, rule(delete_days=0))
    held = hold(setup, boss, everything=True)
    why = {"reason": "The claim is settled"}
    setup.client.post(f"{URL}/holds/{held}/end", headers=boss, json=why)
    setup.client.post(f"{URL}/holds/{held}/go-on", headers=boss)
    found = rows(
        setup.dsn,
        "SELECT action, target, detail, changed_by FROM nettrades_audit"
        " WHERE domain = 'conversation' ORDER BY entry",
    )
    assert [f[0] for f in found] == ["rules", "hold", "end_hold", "hold_goes_on"]
    assert found[0][2]["now"] == [rule(delete_days=0)]
    assert {f[1] for f in found[1:]} == {held}
    assert "system" not in {f[3] for f in found}
    # The reasons stay with the hold: they can name a legal matter.
    assert "laim" not in str(found)


def test_a_person_has_no_way_to_the_rules_in_the_database(setup, mia):
    for table in ("nettrades_conversation_rules", "nettrades_conversation_hold"):
        with psycopg.connect(setup.dsn) as c:
            c.execute("SET LOCAL ROLE nettrades_workspace_scope")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(f"SELECT * FROM {table}")


# -----------------------------------------------------------------------------
# The chats on NODEs (#644)
# -----------------------------------------------------------------------------
def test_what_nodes_are_told(setup, mia, boss):
    def told():
        return run(setup.dsn, cr.for_nodes)

    free = {
        "keep_days": 0,
        "delete_days": 0,
        "people_delete": "yes",
        "unrecorded": False,
        "hold": False,
    }
    assert told() == free
    # A rule of a workspace or for agents isn't theirs. One for chats with
    # models comes before the one for everything.
    research = setup.workspace()
    more = (
        rule(delete_days=90, people_delete="no"),
        rule(kind="models", keep_days=10, delete_days=30, people_delete="list"),
        rule(kind="agents", delete_days=5),
        rule(workspace_id=research, delete_days=1, unrecorded=True),
    )
    choose(setup, boss, *more)
    # What deletes more waits seven days for NODEs too, the rest counts now.
    assert told() == free | {"keep_days": 10, "people_delete": "list"}
    the_days_pass(setup)
    now = free | {"keep_days": 10, "delete_days": 30, "people_delete": "list"}
    assert told() == now

    # A NODE can't know whom or which workspace a hold names.
    hold(setup, boss, people=[mia[1]])
    hold(setup, boss, workspaces=[research])
    assert told() == now
    held = hold(setup, boss, everything=True)
    assert told() == now | {"hold": True}
    why = {"reason": "The claim is settled"}
    setup.client.post(f"{URL}/holds/{held}/end", headers=boss, json=why)
    assert told() == now | {"hold": True}  # it goes on for seven days
    the_days_pass(setup)
    assert told() == now
