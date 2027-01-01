"""#609: a rated answer that its person lets administrators read.

Covered here, with a real database, real encryption and the real app:
  - without the person's tick nothing of a question or an answer is given out,
    and the tick is for one answer, which has to be the rated one and theirs;
  - it ends when the person takes it away, takes back the rating, deletes the
    conversation or leaves the workspace, and when the organisation says so;
  - only administrators read the examples, with a recent sign-in, and it is on
    record before they see anything;
  - what comes out has no person in it, and scripts/evals/feedback.py takes it.
"""

import json
import sys
from pathlib import Path

import pytest

import test_conversations
from test_application_keys import SERVICE, execute, rows, sign_in
from test_conversations import ANSWER, ask, get, new

coordinator, setup = test_conversations.coordinator, test_conversations.setup
model, mia = test_conversations.model, test_conversations.mia
before_the_app_starts = test_conversations.before_the_app_starts
QUESTION = "How much is the rent?"


@pytest.fixture
def ada(setup):
    return sign_in(setup.client, setup.dsn, "ada", "admin")[0]


def rated(setup, who, question=QUESTION, conversation=None, parent=0, **body):
    """Asks, rates the answer, and returns (conversation, request, status)."""
    c = conversation or new(setup, who)
    r = ask(setup, who, c, question, parent=parent)
    assert r.status_code == 200, r.text
    number = r.json()["nettrades"]["conversation"]["answer"]
    request = r.headers["x-request-id"]
    return c, request, rate(setup, who, request, (c, number), **body)


def rate(setup, who, request, example=None, helpful=False, **body):
    body = {"helpful": helpful, **body}
    if example:
        body["example"] = {"conversation_id": example[0], "number": example[1]}
    r = setup.client.put(f"/ratings/answers/{request}", headers=who, json=body)
    return r.status_code


def read(setup, who, **params):
    return setup.client.get("/ratings/examples", headers=who, params=params)


def texts(setup, who, **params):
    r = read(setup, who, **params)
    assert r.status_code == 200, r.text
    return [e["prompt"] for e in r.json()["examples"]]


def records(setup):
    return rows(
        setup.dsn,
        "SELECT target, detail->>'examples', changed_by FROM"
        " nettrades_conversation_change WHERE action = 'read_examples' ORDER BY id",
    )


def test_only_what_the_person_allows_is_read(setup, model, mia, ada):
    c, request, status = rated(setup, mia, reason="wrong")
    assert status == 204
    # A second answer in the same conversation, rated without the tick.
    r = ask(setup, mia, c, "And the deposit?", parent=2)
    assert rate(setup, mia, r.headers["x-request-id"]) == 204

    r = read(setup, ada)
    assert r.headers["cache-control"] == "private, no-store"
    found = r.json()
    assert (len(found["examples"]), found["left_out"], found["next"]) == (1, 0, None)
    example = found["examples"][0]
    assert example["prompt"] == QUESTION and example["answer"] == ANSWER
    assert (example["rating"], example["reason"]) == ("bad", "wrong")
    assert example["workspace_id"] == setup.default
    assert (example["files"], example["follows"]) == (0, False)
    assert example["allows"] == {"evaluation": True, "training": False}
    # Nothing that leads to the person or to the rest of the conversation.
    pid = setup.client.get("/identity/me", headers=mia).json()["principal_id"]
    assert not [x for x in (pid, c, request, "mia", "deposit") if x in r.text]


def test_reading_is_on_record_and_only_for_administrators(setup, model, mia, ada):
    assert read(setup, ada).status_code == 200
    assert records(setup) == []  # there was nothing to see
    rated(setup, mia)
    assert read(setup, mia).status_code == 403
    assert read(setup, SERVICE).status_code == 403
    assert setup.client.get("/ratings/examples").status_code == 401
    assert records(setup) == []
    assert texts(setup, ada) == [QUESTION]
    assert texts(setup, ada, workspace_id=setup.default) == [QUESTION]
    who = setup.client.get("/identity/me", headers=ada).json()["principal_id"]
    assert records(setup) == [("all", "1", who), (setup.default, "1", who)]
    assert texts(setup, ada, workspace_id="wsp_" + "0" * 26) == []


def test_nothing_is_shown_when_it_cannot_be_recorded(setup, model, mia, ada):
    rated(setup, mia)
    execute(
        setup.dsn,
        "ALTER TABLE nettrades_conversation_change ADD CONSTRAINT full_up"
        " CHECK (action <> 'read_examples') NOT VALID",
    )
    r = read(setup, ada)
    assert r.status_code == 500
    assert QUESTION not in r.text and ANSWER not in r.text


def test_it_has_to_be_the_rated_answer_of_this_person(setup, model, mia, ada):
    c, request, _ = rated(setup, mia)
    max_, _ = setup.person("max", setup.default)
    d, theirs, _ = rated(setup, max_, "What does Max ask?")
    execute(setup.dsn, "DELETE FROM nettrades_answer_rating")
    for who, about, example in (
        (mia, request, (d, 2)),  # somebody else's conversation
        (max_, theirs, (c, 2)),
        (mia, request, (c, 1)),  # the question
        (mia, request, (c, 9)),
        (mia, request, ("cnv_" + "0" * 26, 2)),
        (mia, theirs, (c, 2)),  # another answer than the rated one
    ):
        assert rate(setup, who, about, example) == 404
    assert rate(setup, mia, request, (c, 0)) == 422
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_answer_rating") == [(0,)]
    assert texts(setup, ada) == []


def test_the_permission_ends(setup, model, mia, ada):
    c, request, _ = rated(setup, mia)
    assert texts(setup, ada) == [QUESTION]
    # The tick is taken away; the rating stays.
    assert rate(setup, mia, request) == 204
    assert texts(setup, ada) == []
    assert rows(setup.dsn, "SELECT helpful FROM nettrades_answer_rating") == [(False,)]
    # The rating is taken back.
    assert rate(setup, mia, request, (c, 2)) == 204
    assert texts(setup, ada) == [QUESTION]
    assert rate(setup, mia, request, (c, 2), helpful=None) == 204
    assert texts(setup, ada) == []
    # The conversation is deleted.
    assert rate(setup, mia, request, (c, 2)) == 204
    assert setup.client.delete(f"/conversations/{c}", headers=mia).status_code == 204
    found = read(setup, ada).json()
    assert (found["examples"], found["left_out"]) == ([], 1)


def test_who_left_the_workspace_is_left_out(setup, model, mia, ada):
    rated(setup, mia)
    pid = setup.client.get("/identity/me", headers=mia).json()["principal_id"]
    execute(
        setup.dsn,
        "DELETE FROM nettrades_workspace_membership WHERE principal_id = %s",
        pid,
    )
    found = read(setup, ada).json()
    assert (found["examples"], found["left_out"]) == ([], 1)


def test_the_organisation_can_turn_it_off(setup, model, mia, ada):
    c, request, _ = rated(setup, mia)

    def offered():
        r = setup.client.get("/ratings/session", headers=mia)
        return r.json()["examples"]

    assert offered() is True
    r = setup.client.put("/settings/feedback.examples", headers=ada, json={"value": 0})
    assert r.status_code == 200, r.text
    assert offered() is False
    assert rate(setup, mia, request, (c, 2)) == 403
    assert rate(setup, mia, request) == 204  # the rating itself still works
    r = read(setup, ada)
    assert r.status_code == 403 and QUESTION not in r.text


def test_a_long_list_comes_in_pages(setup, model, mia, ada):
    c = new(setup, mia)
    for i in range(5):
        rated(setup, mia, f"Question {i}?", c, parent=2 * i)
    seen, before = [], None
    while True:
        params = {"limit": 2} | ({"before": before} if before else {})
        r = read(setup, ada, **params).json()
        seen.append([(e["prompt"], e["follows"]) for e in r["examples"]])
        before = r["next"]
        if not before:
            break
    assert seen == [
        [("Question 4?", True), ("Question 3?", True)],
        [("Question 2?", True), ("Question 1?", True)],
        [("Question 0?", False)],
    ]
    assert read(setup, ada, before="nonsense").status_code == 422
    execute(
        setup.dsn,
        "UPDATE nettrades_answer_rating SET rated_at = now() - interval '91 days'",
    )
    assert texts(setup, ada) == []
    assert len(texts(setup, ada, days=100)) == 5


def test_the_tick_is_noted_in_the_conversation(setup, model, mia):
    c, _, _ = rated(setup, mia)
    path = f"/conversations/{c}/messages/2/marks"
    for value, expected in ((True, True), (None, None)):
        r = setup.client.put(path, headers=mia, json={"example": value})
        assert r.status_code == 204, r.text
        assert get(setup, mia, c)["messages"][1].get("example") is expected


def test_the_evaluation_takes_the_examples(setup, model, mia, ada, monkeypatch):
    scripts = Path(__file__).resolve().parents[3] / "scripts" / "evals"
    monkeypatch.syspath_prepend(str(scripts))
    monkeypatch.delitem(sys.modules, "feedback", raising=False)
    import feedback

    c = new(setup, mia)
    for i in range(12):
        rated(setup, mia, f"Is number {i} right?", c, parent=2 * i)
    lines = [json.dumps(e) for e in read(setup, ada).json()["examples"]]
    cases, training, _ = feedback.convert(json.loads(x) for x in lines)
    wanted = [
        f"Is number {i} right?"
        for i in range(12)
        if feedback.part_of(f"Is number {i} right?") == "holdout"
    ]
    assert wanted and sorted(x["prompt"] for x in cases) == sorted(wanted)
    assert {x["status"] for x in cases} == {"proposed"}
    assert training == []
