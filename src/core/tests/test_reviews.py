"""#238: ask an expert in the organisation.

Covered here, with a real database and the real app:
  - who is asked: a reviewer of the subject with the most room; never who
    asked, nobody twice, nobody who is away, full, disabled or without the
    role;
  - who sees an item, in every state, and that everybody else, also an
    administrator, is told that it isn't there;
  - an answer in time, too late, passed on, withdrawn, deleted; one holder
    also when several people or replicas act at the same moment;
  - nobody left: the administrators are told once, and a new reviewer is
    asked;
  - records and notifications have none of the texts;
  - consent and objection to training;
  - the time that routing takes with many reviewers and items.
"""

from __future__ import annotations

import asyncio
import json
import time

import psycopg
import pytest

import reviews
import tenancy
import test_application_keys as keys
from test_application_keys import SERVICE, execute, new_key, rows, run, sign_in

coordinator = keys.coordinator
SECRET = "the zebra is purple"


class Setup:
    def __init__(self, client, dsn):
        self.client, self.dsn = client, dsn
        self.admin, self.admin_id = sign_in(client, dsn, "ada", "admin")
        self.asker, self.asker_id = sign_in(client, dsn, "mia", "member")
        self.people = {}
        self.field = self.new_field("Contracts")

    def new_field(self, name):
        r = self.client.post("/review-fields", headers=self.admin, json={"name": name})
        assert r.status_code == 201, r.text
        return r.json()["field_id"]

    def reviewer(self, name, field=None):
        headers, pid = sign_in(self.client, self.dsn, name, "member")
        self.people[pid] = headers
        self.add(pid, field)
        return headers, pid

    def add(self, pid, field=None):
        path = f"/review-fields/{field or self.field}/reviewers/{pid}"
        r = self.client.put(path, headers=self.admin)
        assert r.status_code == 204, r.text

    def ask(self, headers=None, **more):
        body = {"field_id": self.field, "question": SECRET, "note": SECRET, **more}
        return self.client.post("/reviews", headers=headers or self.asker, json=body)

    def asked(self, **more):
        r = self.ask(**more)
        assert r.status_code == 201, r.text
        return r.json()

    def do(self, headers, item, what, **body):
        return self.client.post(
            f"/reviews/{item['item_id']}/{what}", headers=headers, json=body
        )

    def see(self, headers, item):
        return self.client.get(f"/reviews/{item['item_id']}", headers=headers)

    def list(self, headers, which, **more):
        r = self.client.get("/reviews", headers=headers, params={"list": which, **more})
        assert r.status_code == 200, r.text
        return r.json()

    def state(self, item):
        return rows(
            self.dsn,
            "SELECT state, assigned_to FROM nettrades_review_item WHERE item_id = %s",
            item["item_id"],
        )[0]

    def late(self, item):
        execute(
            self.dsn,
            "UPDATE nettrades_review_item SET due_at = now() - interval '1 second'"
            " WHERE item_id = %s",
            item["item_id"],
        )

    def again(self):
        """As if the next look at every waiting item were due."""
        execute(
            self.dsn,
            "UPDATE nettrades_review_item SET route_at = now() - interval '1 second'"
            " WHERE state = 'waiting' AND route_at IS NOT NULL",
        )
        return self.route()

    def route(self):
        return run(self.dsn, reviews.route_due)

    def told(self, kind):
        return rows(
            self.dsn,
            "SELECT title, body FROM nettrades_notification WHERE kind = %s",
            kind,
        )

    def records(self):
        return rows(
            self.dsn,
            "SELECT action, target, detail, changed_by FROM nettrades_audit"
            " WHERE domain = 'review' ORDER BY entry",
        )


@pytest.fixture
def setup(coordinator):
    return Setup(*coordinator)


def test_a_question_goes_to_an_expert_and_the_answer_comes_back(setup):
    rita, rita_id = setup.reviewer("rita")
    item = setup.asked(ai_answer="Yes.", model="qwen", data_class="organisation")
    assert (item["state"], item["assigned_to"]) == ("asked", rita_id)
    assert item["data_class"] == "organisation"
    assert item["seen_by"] == f"you and {item['assigned_to_name']}"
    todo = setup.list(rita, "assigned")["reviews"]
    assert [t["question"] for t in todo] == [SECRET]
    assert todo[0]["seen_by"] is None

    r = setup.do(rita, item, "answer", verdict="correct", answer="No, never.")
    assert r.status_code == 200, r.text
    mine = setup.see(setup.asker, item).json()
    assert (mine["state"], mine["verdict"]) == ("answered", "correct")
    assert (mine["answer"], mine["answered_by"]) == ("No, never.", rita_id)
    assert setup.list(rita, "assigned")["reviews"] == []
    assert len(setup.list(rita, "answered")["reviews"]) == 1
    assert len(setup.told("review_asked")) == len(setup.told("review_answered")) == 1

    # The reviewer role came with the subject, and has its own record.
    got = rows(
        setup.dsn,
        "SELECT count(*) FROM nettrades_tenancy_change WHERE action = 'grant_role'"
        " AND target = %s AND detail->>'role' = 'reviewer'",
        rita_id,
    )
    assert got == [(1,)]


def test_the_verdict_fits_the_question(setup):
    rita, _ = setup.reviewer("rita")
    with_ai, without = setup.asked(ai_answer="Yes."), setup.asked()
    for item, body, status in (
        (with_ai, {"verdict": "answer", "answer": "x"}, 422),
        (with_ai, {"verdict": "correct", "answer": "  "}, 422),
        (without, {"verdict": "approve"}, 422),
        (without, {"verdict": "maybe"}, 422),
        (with_ai, {"verdict": "approve"}, 200),
        (without, {"verdict": "answer", "answer": "x"}, 200),
        (without, {"verdict": "answer", "answer": "y"}, 409),
    ):
        assert setup.do(rita, item, "answer", **body).status_code == status, body


def test_who_has_the_most_room_is_asked(setup):
    a, a_id = setup.reviewer("a")
    b, b_id = setup.reviewer("b")
    r = setup.client.put("/reviews/me", headers=a, json={"capacity": 2})
    assert r.json()["capacity"] == 2
    setup.client.put("/reviews/me", headers=b, json={"capacity": 4})
    got = [setup.asked()["assigned_to"] for _ in range(7)]
    assert (got.count(a_id), got.count(b_id), got.count(None)) == (2, 4, 1)
    # Never more of a's room used than of b's, by more than one question.
    assert got[:3].count(a_id) == 1


@pytest.mark.parametrize("why", ["away", "no_room", "disabled", "no_role", "not_field"])
def test_who_is_not_asked(setup, why):
    rita, rita_id = setup.reviewer("rita")
    if why == "away":
        body = {"capacity": 5, "away_until": "2999-01-01T00:00:00Z"}
        assert (
            setup.client.put("/reviews/me", headers=rita, json=body).status_code == 200
        )
    elif why == "no_room":
        setup.client.put("/reviews/me", headers=rita, json={"capacity": 0})
    elif why == "disabled":
        execute(
            setup.dsn,
            "UPDATE nettrades_principal SET disabled_at = now()"
            " WHERE principal_id = %s",
            rita_id,
        )
    elif why == "no_role":
        execute(
            setup.dsn,
            "DELETE FROM nettrades_tenant_role WHERE principal_id = %s"
            " AND role = 'reviewer'",
            rita_id,
        )
    else:
        path = f"/review-fields/{setup.field}/reviewers/{rita_id}"
        assert setup.client.delete(path, headers=setup.admin).status_code == 204
    item = setup.asked()
    assert setup.state(item) == ("waiting", None)
    # In the list: who is away or full may take it, who has no right doesn't
    # see it.
    if why in ("away", "no_room"):
        assert setup.do(rita, item, "claim").status_code == 200
    elif why != "disabled":
        assert setup.see(rita, item).status_code == 404
        assert setup.list(rita, "waiting")["reviews"] == []


def test_an_unknown_data_class_is_the_strictest(setup):
    assert setup.asked(data_class="whatever")["data_class"] == "network"
    assert setup.asked()["data_class"] == "network"


def test_nobody_answers_their_own_question(setup):
    setup.add(setup.asker_id)
    item = setup.asked()
    assert setup.state(item) == ("waiting", None)
    assert setup.list(setup.asker, "waiting")["reviews"] == []
    assert setup.do(setup.asker, item, "claim").status_code == 409


def test_who_sees_an_item(setup):
    rita, rita_id = setup.reviewer("rita")
    ben, _ = setup.reviewer("ben")
    other, _ = setup.reviewer("otto", setup.new_field("Taxes"))
    member, _ = sign_in(setup.client, setup.dsn, "max", "member")
    item = setup.asked()
    first, second = (
        (rita, ben) if item["assigned_to"] == rita_id else (ben, rita)
    )  # fmt: skip

    def seen():
        people = (setup.asker, first, second, other, member, setup.admin)
        return [setup.see(p, item).status_code == 200 for p in people]

    nobody_else = [False] * 3
    assert seen() == [True, True, False] + nobody_else
    setup.do(first, item, "pass")
    assert seen() == [True, False, True] + nobody_else
    setup.do(second, item, "pass")
    assert setup.state(item)[0] == "waiting"
    assert seen() == [True, True, True] + nobody_else
    setup.do(first, item, "claim")
    setup.do(first, item, "answer", verdict="answer", answer="42")
    assert seen() == [True, True, False] + nobody_else
    # What can't be seen can't be acted on either.
    for who in (second, other, member, setup.admin):
        assert setup.do(who, item, "answer", verdict="approve").status_code == 404
        assert setup.do(who, item, "withdraw").status_code == 404
        path = f"/reviews/{item['item_id']}"
        assert setup.client.delete(path, headers=who).status_code == 404
        body = {"consent": True}
        r = setup.client.put(f"{path}/training", headers=who, json=body)
        assert r.status_code == 404


def test_too_late_and_the_next_one_is_asked(setup):
    people = dict(p[::-1] for p in (setup.reviewer("rita"), setup.reviewer("ben")))
    item = setup.asked()
    first = item["assigned_to"]
    assert setup.route() == 0  # nothing is due yet
    setup.late(item)
    assert setup.route() == 1
    state, second = setup.state(item)
    assert state == "asked" and second == (set(people) - {first}).pop()
    r = setup.do(people[first], item, "answer", verdict="answer", answer="late")
    assert r.status_code == 404
    r = setup.do(people[second], item, "answer", verdict="answer", answer="ok")
    assert r.status_code == 200
    got = rows(
        setup.dsn, "SELECT principal_id, outcome FROM nettrades_review_ask ORDER BY 2"
    )
    assert got == [(second, "answered"), (first, "timed_out")]


def test_nobody_is_left_and_somebody_new_comes(setup):
    rita, rita_id = setup.reviewer("rita")
    item = setup.asked()
    assert setup.do(rita, item, "pass").status_code == 204
    assert setup.state(item) == ("waiting", None)
    assert setup.again() == 0  # everybody was asked: nothing to look at
    told = setup.told("review_unanswered")
    assert len(told) == 1 and item["item_id"] in told[0][1]
    _, ben_id = setup.reviewer("ben")
    assert setup.route() == 1
    assert setup.state(item) == ("asked", ben_id)
    assert len(setup.told("review_unanswered")) == 1


def test_when_everybody_is_full_it_is_tried_again(setup):
    rita, rita_id = setup.reviewer("rita")
    setup.client.put("/reviews/me", headers=rita, json={"capacity": 1})
    first, second = setup.asked(), setup.asked()
    assert setup.state(second) == ("waiting", None)
    assert setup.told("review_unanswered") == []  # she'll have time again
    setup.do(rita, first, "answer", verdict="answer", answer="x")
    assert setup.again() == 1
    assert setup.state(second) == ("asked", rita_id)


def test_waiting_too_long_is_told_once(setup):
    rita, _ = setup.reviewer("rita")
    setup.client.put("/reviews/me", headers=rita, json={"capacity": 1})
    setup.asked(), setup.asked()
    execute(
        setup.dsn,
        "UPDATE nettrades_review_item SET created_at = now() - interval '1 day'",
    )
    for _ in range(3):
        assert setup.again() == 1
    assert len(setup.told("review_unanswered")) == 1


def test_withdraw_and_delete(setup):
    rita, _ = setup.reviewer("rita")
    item, kept = setup.asked(ai_answer=SECRET, model=SECRET), setup.asked()
    assert setup.do(setup.asker, item, "withdraw").status_code == 204
    assert setup.see(rita, item).status_code == 404
    assert setup.do(setup.asker, item, "withdraw").status_code == 409
    assert setup.see(setup.asker, item).json()["question"] == SECRET
    # Also one that is being answered.
    for i in (item, kept):
        path = f"/reviews/{i['item_id']}"
        assert setup.client.delete(path, headers=setup.asker).status_code == 204
        assert setup.client.delete(path, headers=setup.asker).status_code == 404
        assert setup.see(setup.asker, i).status_code == 404
    assert setup.list(setup.asker, "asked")["reviews"] == []
    left = rows(setup.dsn, "SELECT to_jsonb(i)::text FROM nettrades_review_item i")
    assert len(left) == 2 and SECRET not in str(left)
    assert (
        setup.do(rita, kept, "answer", verdict="answer", answer="x").status_code == 404
    )


def test_records_and_notifications_have_no_texts(setup):
    rita, _ = setup.reviewer("rita")
    item = setup.asked(ai_answer=SECRET)
    setup.do(rita, item, "pass")
    setup.do(rita, item, "claim")
    setup.do(rita, item, "answer", verdict="correct", answer=SECRET)
    setup.client.delete(f"/reviews/{item['item_id']}", headers=setup.asker)
    records = setup.records()
    actions = [r[0] for r in records if r[1] == item["item_id"]]
    assert actions == [
        "ask", "ask_reviewer", "pass", "nobody_left", "ask_reviewer", "answer", "delete",
    ]  # fmt: skip
    told = rows(setup.dsn, "SELECT to_jsonb(n)::text FROM nettrades_notification n")
    assert SECRET not in json.dumps([records, told], default=str)


def test_consent_and_objection(setup):
    rita, _ = setup.reviewer("rita")
    item = setup.asked()
    assert item["training_consent"] is None
    setup.do(rita, item, "answer", verdict="answer", answer="x")

    def say(who, **body):
        path = f"/reviews/{item['item_id']}/training"
        r = setup.client.put(path, headers=who, json=body)
        return r.status_code, r.json()

    assert say(rita, consent=True)[0] == 422  # not theirs to give
    status, got = say(setup.asker, consent=True)
    assert (status, got["training_consent"], got["objected_at"]) == (200, True, None)
    status, got = say(rita, consent=True, objects=True)
    assert status == 200 and got["expert_objected_at"] and not got["objected_at"]
    # Each has an objection of their own, and nobody takes the other's back.
    _, got = say(setup.asker, consent=True, objects=True)
    assert got["expert_objected_at"] and got["objected_at"]
    _, got = say(rita, consent=True, objects=False)
    assert not got["expert_objected_at"] and got["objected_at"]
    say(rita, consent=True, objects=True)
    _, got = say(setup.asker, consent=False, objects=False)
    assert got["training_consent"] is False
    assert got["expert_objected_at"] and not got["objected_at"]


def test_who_may_do_what(setup):
    rita, rita_id = setup.reviewer("rita")
    field = f"/review-fields/{setup.field}"
    for method, path in (
        ("POST", "/review-fields"),
        ("PUT", field),
        ("DELETE", field),
        ("GET", "/review-fields/overview"),
        ("GET", f"{field}/reviewers"),
        ("PUT", f"{field}/reviewers/{rita_id}"),
        ("DELETE", f"{field}/reviewers/{rita_id}"),
    ):
        body = {"json": {"name": "x"}} if method in ("POST", "PUT") else {}
        r = setup.client.request(method, path, headers=rita, **body)
        assert r.status_code == 403, path
    assert setup.ask(SERVICE).status_code == 403
    key = new_key(setup.client, setup.asker)["key"]
    assert setup.ask({"Authorization": f"Bearer {key}"}).status_code == 403
    assert setup.ask({"Authorization": ""}).status_code == 401
    assert setup.client.get("/reviews/me", headers=setup.asker).status_code == 404
    # Not in the name of a workspace that isn't theirs.
    ws = run(
        setup.dsn, lambda p: tenancy.create_workspace(p, "Board", changed_by="t")
    )  # fmt: skip
    there = setup.asker | {"X-NETTRADES-Workspace": ws["workspace_id"]}
    assert setup.ask(there).status_code == 403


def test_subjects(setup):
    client, admin = setup.client, setup.admin
    _, rita_id = setup.reviewer("rita")
    for name, status in (("contracts ", 409), ("  ", 422), ("x" * 101, 422)):
        r = client.post("/review-fields", headers=admin, json={"name": name})
        assert r.status_code == status, name
    item, field = setup.asked(), f"/review-fields/{setup.field}"
    body = {"name": "Agreements", "about": "Not taxes"}
    assert client.put(field, headers=admin, json=body).status_code == 204
    got = client.get("/review-fields/overview", headers=admin).json()["fields"]
    assert [(f["name"], f["reviewers"], f["waiting"]) for f in got] == [
        ("Agreements", 1, 0)
    ]
    got = client.get(f"{field}/reviewers", headers=admin).json()["reviewers"]
    assert [(r["principal_id"], r["open"]) for r in got] == [(rita_id, 1)]
    assert client.delete(field, headers=admin).status_code == 204
    assert client.get("/review-fields", headers=setup.asker).json() == {"fields": []}
    assert setup.ask().status_code == 404
    r = setup.do(setup.people[rita_id], item, "answer", verdict="answer", answer="x")
    assert r.status_code == 200  # open ones are still answered
    setup.new_field("Agreements")  # the name is free again


def test_one_person_has_only_so_many_open_questions(setup, monkeypatch):
    monkeypatch.setattr(reviews, "MAX_OPEN", 2)
    first = setup.asked()
    setup.asked()
    assert setup.ask().status_code == 409
    setup.do(setup.asker, first, "withdraw")
    assert setup.ask().status_code == 201


def test_pages(setup):
    made = [setup.asked()["item_id"] for _ in range(5)]
    rita, _ = setup.reviewer("rita")
    for who, which, expected in (
        (setup.asker, "asked", sorted(made, reverse=True)),
        (rita, "waiting", sorted(made)),
    ):
        got, after = [], None
        while True:
            page = setup.list(
                who, which, limit=2, **({"after": after} if after else {})
            )  # fmt: skip
            got += [i["item_id"] for i in page["reviews"]]
            after = page["next"]
            if after is None:
                break
        assert got == expected


def test_one_holder_when_everybody_acts_at_once(setup):
    people = [setup.reviewer(f"r{i}")[1] for i in range(6)]
    execute(setup.dsn, "UPDATE nettrades_reviewer SET capacity = 0")
    item = setup.asked()

    async def rush(pool):
        return await asyncio.gather(
            *(reviews.claim(pool, p, item["item_id"]) for p in people),
            return_exceptions=True,
        )

    got = run(setup.dsn, rush, max_size=6)
    assert sum(isinstance(g, dict) for g in got) == 1
    assert sum(isinstance(g, reviews.NotNow) for g in got) == 5


def test_replicas_route_each_item_once_and_nobody_gets_too_much(setup):
    for i in range(4):
        setup.reviewer(f"r{i}")
    execute(setup.dsn, "UPDATE nettrades_reviewer SET capacity = 0")
    for _ in range(30):
        setup.asked()
    execute(setup.dsn, "UPDATE nettrades_reviewer SET capacity = 5")
    execute(setup.dsn, "UPDATE nettrades_review_item SET route_at = now()")

    async def replicas(pool):
        return await asyncio.gather(*(reviews.route_due(pool) for _ in range(5)))

    assert sum(run(setup.dsn, replicas, max_size=5)) == 30
    got = rows(
        setup.dsn,
        "SELECT count(*) FROM nettrades_review_item WHERE state = 'asked'"
        " GROUP BY assigned_to",
    )
    assert got == [(5,)] * 4
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_review_ask") == [(20,)]


def test_an_item_that_fails_does_not_hold_up_the_others(setup, monkeypatch):
    setup.reviewer("rita")
    first, second = setup.asked(), setup.asked()
    setup.late(first), setup.late(second)
    whole = reviews._route

    async def broken(cur, item_id, minutes):
        if item_id == first["item_id"]:
            await cur.execute("SELECT 1/0")
        return await whole(cur, item_id, minutes)

    monkeypatch.setattr(reviews, "_route", broken)
    with pytest.raises(psycopg.Error):
        setup.route()
    assert setup.state(first)[0] == "asked"  # as it was
    assert setup.state(second)[0] == "waiting"


def test_other_roles_of_the_database_see_nothing(setup):
    setup.asked()
    with psycopg.connect(setup.dsn) as conn:
        conn.execute("SET ROLE nettrades_workspace_scope")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM nettrades_review_item")


def test_it_stays_quick_with_many_people_and_items(setup):
    """20,000 reviewers, 2,000 of them for one subject, and 200,000 items."""
    execute(
        setup.dsn,
        """
        WITH p AS (INSERT INTO nettrades_principal
            (principal_id, tenant_id, kind, display_name)
            SELECT 'prn_' || lpad(n::text, 26, '0'),
                   (SELECT tenant_id FROM nettrades_tenant), 'user', 'Person ' || n
              FROM generate_series(1, 20000) n RETURNING principal_id),
        t AS (INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)
            SELECT principal_id, 'reviewer', 'test' FROM p)
        INSERT INTO nettrades_reviewer (principal_id, capacity)
            SELECT principal_id, 10 FROM p
        """,
    )
    execute(
        setup.dsn,
        "INSERT INTO nettrades_field_reviewer (field_id, principal_id, added_by)"
        " SELECT %s, 'prn_' || lpad(n::text, 26, '0'), 'test'"
        " FROM generate_series(1, 2000) n",
        setup.field,
    )
    execute(
        setup.dsn,
        """
        INSERT INTO nettrades_review_item (item_id, workspace_id, field_id, asked_by,
            question, data_class, state, assigned_to, due_at, route_at, verdict,
            answered_by, answered_at)
        SELECT 'rev_' || lpad(n::text, 26, '0'),
               (SELECT min(workspace_id) FROM nettrades_workspace), %s, %s,
               repeat('q', 200), 'internal',
               CASE WHEN n %% 20 = 0 THEN 'asked' ELSE 'answered' END,
               CASE WHEN n %% 20 = 0
                    THEN 'prn_' || lpad((n / 20 %% 2000 + 1)::text, 26, '0') END,
               CASE WHEN n %% 20 = 0 THEN now() + interval '1 hour' END, NULL,
               CASE WHEN n %% 20 > 0 THEN 'answer' END,
               CASE WHEN n %% 20 > 0
                    THEN 'prn_' || lpad((n %% 2000 + 1)::text, 26, '0') END,
               CASE WHEN n %% 20 > 0 THEN now() END
          FROM generate_series(1, 200000) n
        """,
        setup.field,
        setup.admin_id,
    )
    with psycopg.connect(setup.dsn, autocommit=True) as conn:
        conn.execute("ANALYZE")
    workspace = setup.asked()["workspace_id"]

    async def many(pool):
        start = time.perf_counter()
        for _ in range(40):
            await reviews.ask(
                pool, setup.asker_id, workspace, field_id=setup.field, question="q"
            )
        asked = (time.perf_counter() - start) / 40
        start = time.perf_counter()
        for _ in range(20):
            await reviews.page(pool, "prn_" + "7".zfill(26), "assigned")
            await reviews.page(pool, "prn_" + "7".zfill(26), "answered")
            await reviews.page(pool, setup.admin_id, "asked")
            await reviews.page(pool, "prn_" + "7".zfill(26), "waiting")
        return asked, (time.perf_counter() - start) / 80

    asked, page = run(setup.dsn, many)
    print(f"ask and route: {asked * 1000:.1f} ms; a page: {page * 1000:.1f} ms")
    assert asked < 0.25 and page < 0.1
