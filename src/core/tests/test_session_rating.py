"""#609: how a session went: bad, fine or good.

With a real database and the real app: when somebody is asked, and that they
can turn it off; that only who was asked answers, once, about their own
answers; what is kept, and for how long; and that nobody can see from the
numbers who said what.
"""

from __future__ import annotations

import pytest

import jobs
import ratings
import test_ratings
from test_application_keys import SERVICE, execute, rows, run, sign_in

coordinator, setup = test_ratings.coordinator, test_ratings.setup


def answers(setup, *served, who=None, first=1):
    """The IDs of answers that a person got."""
    ids = []
    for i, model in enumerate(served, first):
        ids.append(f"req_{i:032x}")
        test_ratings.requested(setup, ids[-1], served=model)
        if who:
            execute(
                setup.dsn,
                "UPDATE nettrades_inference_request SET principal_id = %s"
                " WHERE request_id = %s",
                who,
                ids[-1],
            )
    return ids


def may_ask(setup, who):
    r = setup.client.post("/ratings/session/ask", headers=who)
    assert r.status_code == 200, r.text
    return r.json()["ask"]


def rate(setup, who, rating, requests):
    body = {"rating": rating, "requests": requests}
    return setup.client.post("/ratings/sessions", headers=who, json=body).status_code


def numbers(setup, more=""):
    r = setup.client.get(f"/ratings/sessions?days=90{more}", headers=setup.admin)
    assert r.status_code == 200, r.text
    return [(s["model"], s["version"], s["said"]) for s in r.json()["sessions"]]


def let_days_pass(setup, days):
    execute(
        setup.dsn,
        "UPDATE nettrades_session_ask SET asked_at = asked_at - make_interval(days => %s)",
        days,
    )


def set_days(setup, days):
    r = setup.client.put(
        "/settings/feedback.ask_days", headers=setup.admin, json={"value": days}
    )
    assert r.status_code == 200, r.text


def test_a_person_is_asked_now_and_then(setup):
    me = setup.asker
    assert may_ask(setup, me)
    assert not may_ask(setup, me)  # another window
    let_days_pass(setup, 13)
    assert not may_ask(setup, me)
    let_days_pass(setup, 2)
    assert may_ask(setup, me)
    # Somebody else has their own time.
    assert may_ask(setup, sign_in(setup.client, setup.dsn, "max", "member")[0])
    # The administrator changes how often, and turns it off for all.
    let_days_pass(setup, 3)
    set_days(setup, 2)
    assert may_ask(setup, me)
    let_days_pass(setup, 400)
    set_days(setup, 0)
    assert not may_ask(setup, me)


def test_a_person_turns_it_off_and_on(setup):
    def choice(**body):
        call = setup.client.put if body else setup.client.get
        r = call("/ratings/session", headers=setup.asker, **({"json": body} if body else {}))  # fmt: skip
        assert r.status_code == 200, r.text
        return r.json()

    assert choice() == {"wanted": True, "ask_days": 14, "examples": True}
    assert may_ask(setup, setup.asker)
    assert choice(wanted=False) == {
        "wanted": False,
        "ask_days": 14,
        "examples": True,
    }
    assert rate(setup, setup.asker, "bad", answers(setup, "a")) == 404
    let_days_pass(setup, 100)
    assert not may_ask(setup, setup.asker)
    choice(wanted=True)
    assert choice()["wanted"] and may_ask(setup, setup.asker)


def test_only_who_was_asked_answers_once_about_their_own(setup):
    mine = answers(setup, "qwen", "gemma", "qwen")
    assert rate(setup, setup.asker, "good", mine) == 404  # nobody asked
    max_, max_id = sign_in(setup.client, setup.dsn, "max", "member")
    others = answers(setup, "secret-model", who=max_id, first=9)
    assert may_ask(setup, setup.asker) and may_ask(setup, max_)
    # Somebody else's answers don't count, and don't use the question up.
    assert rate(setup, max_, "bad", mine) == 404
    assert rate(setup, max_, "bad", ["req_" + "f" * 32]) == 404
    assert rate(setup, setup.asker, "good", mine + others) == 204
    assert rate(setup, setup.asker, "good", mine) == 404
    kept = rows(
        setup.dsn, "SELECT rating, models, version FROM nettrades_session_rating"
    )
    assert [tuple(r) for r in kept] == [("good", ["gemma", "qwen"], "")]
    assert rate(setup, max_, "bad", others) == 204


@pytest.mark.parametrize(
    "body",
    [
        {"rating": "great", "requests": ["req_" + "a" * 32]},
        {"rating": "good", "requests": []},
        {"rating": "good", "requests": ["req_" + "a" * 32] * 51},
        {"rating": "good", "requests": ["x"]},
        {"rating": "good"},
        {"requests": ["req_" + "a" * 32]},
    ],
)
def test_what_is_no_rating(setup, body):
    assert may_ask(setup, setup.asker)
    r = setup.client.post("/ratings/sessions", headers=setup.asker, json=body)
    assert r.status_code == 422


def test_the_version_is_kept_and_nobody_sees_who_said_what(setup):
    execute(setup.dsn, "INSERT INTO nettrades_update DEFAULT VALUES ON CONFLICT DO NOTHING")  # fmt: skip
    execute(
        setup.dsn,
        "UPDATE nettrades_update SET reported_at = now(),"
        """ report = '{"installed": "1.4.0"}'""",
    )
    people = [sign_in(setup.client, setup.dsn, f"p{i}", "member") for i in range(5)]
    said = ("good", "good", "bad", "fine", "good")
    for i, ((who, pid), rating) in enumerate(zip(people, said)):
        assert numbers(setup) == ([("a", "1.4.0", None)] if i else [])
        ids = answers(setup, "a", who=pid, first=100 + i)
        assert may_ask(setup, who) and rate(setup, who, rating, ids) == 204
    all_of_a = ("a", "1.4.0", {"bad": 1, "fine": 1, "good": 3})
    assert numbers(setup) == [all_of_a]
    # The same person many times isn't many people.
    execute(setup.dsn, """UPDATE nettrades_update SET report = '{"installed": "1.5.0"}'""")  # fmt: skip
    who, pid = people[0]
    for i in range(6):
        let_days_pass(setup, 15)
        ids = answers(setup, "a", who=pid, first=200 + i)
        assert may_ask(setup, who) and rate(setup, who, "bad", ids) == 204
    assert numbers(setup) == [("a", "1.5.0", None), all_of_a]  # the newest first
    assert numbers(setup, "&workspace_id=wsp_none") == []


def test_who_may_see_the_numbers(setup):
    get = setup.client.get
    assert get("/ratings/sessions", headers=setup.asker).status_code == 403
    assert get("/ratings/sessions").status_code == 401
    # A program isn't a person: it isn't asked, and rates nothing.
    assert setup.client.post("/ratings/session/ask", headers=SERVICE).status_code == 403
    assert rate(setup, SERVICE, "good", ["req_" + "a" * 32]) == 403


def test_a_rating_goes_with_the_records_of_the_requests(setup):
    for i, days in enumerate((364, 366)):
        let_days_pass(setup, 15)
        ids = answers(setup, "a", first=1 + i)
        assert may_ask(setup, setup.asker)
        assert rate(setup, setup.asker, "good", ids) == 204
        execute(
            setup.dsn,
            "UPDATE nettrades_session_rating SET rated_at = now() - make_interval(days => %s)"
            " WHERE id = (SELECT max(id) FROM nettrades_session_rating)",
            days,
        )
    run(setup.dsn, lambda pool: ratings._prune(jobs.Work(pool, 1, 1)))
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_session_rating")[0][0] == 1
