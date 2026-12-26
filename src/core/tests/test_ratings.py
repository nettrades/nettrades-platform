"""#238: whether an answer helped.

Covered here, with a real database and the real app:
  - an answer of a model is rated only by the person who got it, and the
    rating names the model that really answered (test_chat_as_person.py rates
    a real answer);
  - an answer of an expert is rated by who asked and by who can find it, not
    by the expert; changing a rating or taking it back leaves no trace in the
    sums, also when several come at the same moment;
  - ratings age, and few of them change little;
  - they shift who is asked, unless the setting says no; room comes first;
  - who sees which numbers.
"""

from __future__ import annotations

import asyncio

import pytest

import jobs
import ratings
import test_reviews
from test_application_keys import SERVICE, execute, rows, run, sign_in

coordinator, setup = test_reviews.coordinator, test_reviews.setup
ITEM = {"question": "Can we cancel the supplier contract early?", "share": True}
REQUEST = "req_" + "a" * 32


def put(setup, who, path, **body):
    return setup.client.put(f"/ratings/{path}", headers=who, json=body).status_code


def answered(setup, expert, **more):
    item = setup.asked(**ITEM | more)
    assert item["assigned_to"], "nobody was asked"
    who = setup.people[item["assigned_to"]]
    assert expert is None or who is expert
    r = setup.do(who, item, "answer", verdict="answer", answer="Yes.")
    assert r.status_code == 200, r.text
    return item["item_id"]


def sums(setup):
    """good and bad of each reputation, without the seconds since."""
    return rows(
        setup.dsn,
        "SELECT round(good::numeric, 3)::float, round(bad::numeric, 3)::float"
        " FROM nettrades_reputation ORDER BY 1, 2",
    )


# -----------------------------------------------------------------------------
# Answers of a model
# -----------------------------------------------------------------------------
def requested(setup, request_id=REQUEST, model="auto", served="qwen", key=None):
    execute(
        setup.dsn,
        "INSERT INTO nettrades_inference_request (request_id, route, principal_id,"
        " key_id, model, served_model, data_class, stream, status, http_status,"
        " duration_ms) VALUES (%s, 'chat.completions', %s, %s, %s, %s, 'network',"
        " true, 'ok', 200, 5)",
        request_id, setup.asker_id, key, model, served,
    )  # fmt: skip


def test_an_answer_is_rated_by_who_got_it(setup):
    requested(setup)
    path = f"answers/{REQUEST}"
    max_, _ = sign_in(setup.client, setup.dsn, "max", "member")
    for who, status in ((max_, 404), (setup.admin, 404), (SERVICE, 403)):
        assert put(setup, who, path, helpful=False) == status
    assert put(setup, setup.asker, "answers/req_" + "b" * 32, helpful=True) == 404
    assert put(setup, setup.asker, path, helpful=False, reason="rude") == 422

    def stored():
        return rows(
            setup.dsn, "SELECT model, helpful, reason FROM nettrades_answer_rating"
        )

    for body, expected in (
        ({"helpful": False}, [("qwen", False, None)]),
        ({"helpful": False, "reason": "outdated"}, [("qwen", False, "outdated")]),
        ({"helpful": True, "reason": "outdated"}, [("qwen", True, None)]),
        ({"helpful": None}, []),
        ({"helpful": True}, [("qwen", True, None)]),
    ):
        assert put(setup, setup.asker, path, **body) == 204
        assert stored() == expected
    # Somebody else can't take it back either, and isn't told that it exists.
    put(setup, max_, path, helpful=None)
    assert stored() == [("qwen", True, None)]


def test_the_numbers_for_each_model(setup):
    for i, (served, helpful, reason) in enumerate(
        [("a", True, None), ("a", False, "wrong"), ("a", False, "wrong"),
         ("a", False, None), ("b", True, None)]
    ):  # fmt: skip
        request_id = f"req_{i:032x}"
        requested(setup, request_id, served=served)
        body = {"helpful": helpful, "reason": reason}
        assert put(setup, setup.asker, f"answers/{request_id}", **body) == 204
    execute(
        setup.dsn,
        "UPDATE nettrades_answer_rating SET rated_at = now() - interval '40 days'"
        " WHERE model = 'b'",
    )
    get = setup.client.get
    assert get("/ratings/models", headers=setup.asker).status_code == 403
    a = {"model": "a", "rated": 4, "helpful": 1, "reasons": {"wrong": 2}}
    b = {"model": "b", "rated": 1, "helpful": 1, "reasons": {}}
    assert get("/ratings/models", headers=setup.admin).json() == {"models": [a]}
    r = get("/ratings/models?days=90", headers=setup.admin)
    assert r.json() == {"models": [a, b]}


# -----------------------------------------------------------------------------
# Answers of an expert
# -----------------------------------------------------------------------------
def test_who_can_rate_an_expert(setup):
    rita, _ = setup.reviewer("rita")
    max_, _ = sign_in(setup.client, setup.dsn, "max", "member")
    shared, private = answered(setup, rita), answered(setup, rita, share=False)
    waiting = setup.asked()["item_id"]
    for who, item, status in (
        (setup.asker, shared, 204),
        (max_, shared, 204),
        (rita, shared, 404),
        (setup.asker, private, 204),
        (max_, private, 404),
        (setup.asker, waiting, 404),
        (setup.asker, "nonsense", 404),
        (SERVICE, shared, 403),
    ):
        assert put(setup, who, f"reviews/{item}", helpful=True) == status, item
    assert sums(setup) == [(3, 0)]
    # Each person gets their own rating back, and only that.
    see = setup.client.get(f"/reviews/{shared}", headers=setup.asker).json()
    assert see["my_rating"] is True
    body = {"question": ITEM["question"]}
    for who, mine, rated in ((max_, False, True), (rita, True, None)):
        r = setup.client.post("/knowledge/search", headers=who, json=body)
        (found,) = r.json()["found"]
        assert (found["mine"], found["my_rating"]) == (mine, rated)
        assert found["source_id"] == shared


def test_a_changed_rating_leaves_no_trace(setup):
    rita, _ = setup.reviewer("rita")
    path = f"reviews/{answered(setup, rita)}"
    for helpful, expected in (
        (True, (1, 0)), (True, (1, 0)), (False, (0, 1)), (None, (0, 0)),
        (None, (0, 0)), (False, (0, 1)),
    ):  # fmt: skip
        assert put(setup, setup.asker, path, helpful=helpful) == 204
        assert sums(setup) == [expected]
    # Also a year later: what is taken back is what was left of it.
    for table, column in (("reputation", "as_of"), ("review_rating", "rated_at")):
        execute(
            setup.dsn,
            f"UPDATE nettrades_{table} SET {column} = {column} - interval '365 days'",
        )
    put(setup, setup.asker, path, helpful=True)
    assert sums(setup) == [(1, 0)]


def test_ratings_at_the_same_moment_all_count(setup):
    rita, _ = setup.reviewer("rita")
    item = answered(setup, rita)
    people = [sign_in(setup.client, setup.dsn, f"p{i}", "member")[1] for i in range(8)]

    async def rush(pool):
        await asyncio.gather(
            *(ratings.rate_expert(pool, p, item, True) for p in people * 3)
        )

    run(setup.dsn, rush, max_size=8)
    assert sums(setup) == [(8, 0)]


def reputation(setup, good, bad, days):
    execute(setup.dsn, "DELETE FROM nettrades_reputation")
    execute(
        setup.dsn,
        "INSERT INTO nettrades_reputation SELECT field_id, principal_id, %s, %s,"
        " now() - make_interval(days => %s) FROM nettrades_field_reviewer LIMIT 1",
        good, bad, days,
    )  # fmt: skip
    got = rows(
        setup.dsn, f"SELECT {ratings.REPUTATION}::float FROM nettrades_reputation r"
    )
    return round(got[0][0], 2)


def test_few_ratings_say_little_and_old_ones_less(setup):
    setup.reviewer("rita")
    assert reputation(setup, 0, 0, 0) == 0.75
    assert reputation(setup, 0, 1, 0) == 0.67
    assert reputation(setup, 100, 0, 0) == 0.98
    assert reputation(setup, 0, 100, 0) == 0.06
    assert reputation(setup, 0, 8, 0) == 0.38
    assert reputation(setup, 0, 8, 365) == 0.5  # as if there had been 4


def test_ratings_shift_who_is_asked(setup):
    _, good = setup.reviewer("a")
    _, poor = setup.reviewer("b")
    execute(
        setup.dsn,
        "INSERT INTO nettrades_reputation VALUES (%s, %s, 50, 0), (%s, %s, 0, 8)",
        setup.field, good, setup.field, poor,
    )  # fmt: skip
    got = [setup.asked()["assigned_to"] for _ in range(6)]
    # The better one more often, but not everything: room still counts.
    assert got[0] == good and 1 <= got.count(poor) < got.count(good)
    execute(setup.dsn, "UPDATE nettrades_reviewer SET capacity = 100")
    r = setup.client.put(
        "/settings/reviews.use_ratings", headers=setup.admin, json={"value": 0}
    )
    assert r.status_code == 200, r.text
    for _ in range(8):
        setup.asked()
    now = {
        p: len(setup.list(h, "assigned")["reviews"]) for p, h in setup.people.items()
    }
    assert abs(now[good] - now[poor]) <= 1, now


def test_who_sees_the_numbers(setup):
    rita, rita_id = setup.reviewer("rita")
    path = f"/review-fields/{setup.field}/reviewers"
    for i in range(5):
        who, _ = sign_in(setup.client, setup.dsn, f"p{i}", "member")
        item = item if i else answered(setup, rita)
        assert put(setup, who, f"reviews/{item}", helpful=i > 0) == 204
        (mine,) = setup.client.get("/reviews/me", headers=rita).json()["fields"]
        # Fewer than 5: no share, because it could say who it was.
        expected = (i + 1, 80 if i == 4 else None)
        assert (mine["ratings"], mine["helpful_percent"]) == expected
    (seen,) = setup.client.get(path, headers=setup.admin).json()["reviewers"]
    assert "ratings" not in seen and "helpful_percent" not in seen
    r = setup.client.put(
        "/settings/reviews.show_ratings", headers=setup.admin, json={"value": 1}
    )
    shown = {s["key"]: s["type"] for s in r.json()["settings"]}
    assert shown["reviews.show_ratings"] == "yes_no"
    assert shown["reviews.answer_minutes"] == "integer"
    (seen,) = setup.client.get(path, headers=setup.admin).json()["reviewers"]
    assert (seen["ratings"], seen["helpful_percent"]) == (5, 80)
    assert seen["principal_id"] == rita_id


@pytest.mark.parametrize("days,left", [(364, 1), (366, 0)])
def test_old_ratings_of_models_go_with_the_requests(setup, days, left):
    requested(setup)
    put(setup, setup.asker, f"answers/{REQUEST}", helpful=True)
    execute(
        setup.dsn,
        "UPDATE nettrades_answer_rating SET rated_at = now() - make_interval(days => %s)",
        days,
    )

    run(setup.dsn, lambda pool: ratings._prune(jobs.Work(pool, 1, 1)))
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_answer_rating") == [(left,)]
