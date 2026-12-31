"""#288, ADR-042 decision 5: a new version of an assistant is used only after it
has passed its checks. With a real database and the real app; the model is a
fake that says what a test wants."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

import assistant_checks as checks
import grounding
import test_assistants as base
from test_application_keys import rows
from test_assistants import TUTOR, ask, build, do, sent

before_the_app_starts = base.before_the_app_starts
coordinator, setup = base.coordinator, base.setup
model, mia, max_ = base.model, base.mia, base.max_

LOOP = {"question": "What is a loop?", "says": ["repeats | again"]}
KIND = {"question": "I don't get it.", "never": ["stupid"]}


@pytest.fixture
def says(model, monkeypatch):
    """What the model answers from now on."""
    import test_inference_api

    def now(text):
        monkeypatch.setattr(test_inference_api, "ANSWER", text)

    return now


def change(setup, who, one, version, **more):
    return do(setup, who, "PUT", f"/{one}", {**TUTOR, "version": version, **more})


def run(setup, who, one, version, number, status=200):
    path = f"/{one}/versions/{version}/checks/{number}"
    return do(setup, who, "POST", path, status=status)


# -----------------------------------------------------------------------------
# What is wrong with an answer
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "check, answer, wrong",
    [
        ({"says": ["three months | 3 months"]}, "It is 3\nMONTHS.", []),
        ({"says": ["a", "zebra"]}, "a", ["It doesn't say: zebra"]),
        ({"says": ["x | y"]}, "z", ["It doesn't say: x or y"]),
        ({"says": ["it's “sure”"]}, 'IT’S "sure"', []),
        ({"never": ["refund | money back"]}, "Refundable!", ["It says: refund"]),
        ({"never": ["refund"]}, "", ["There is no answer."]),
        ({"names_passage": True}, "So it is [2].", []),
        ({"names_passage": True}, "So [3] or [0].", ["It names no passage of a document."]),  # fmt: skip
    ],
)
def test_what_is_wrong_with_an_answer(check, answer, wrong):
    (kept,) = checks.checked([{"question": "?", **check}], True)
    assert checks.wrong_with(kept, answer, passages=2) == wrong


@pytest.mark.parametrize(
    "wrong",
    [
        {},
        {"question": " ", "says": ["a"]},
        {"question": "x" * 2001, "says": ["a"]},
        {"question": "?"},
        {"question": "?", "says": [" | "]},
        {"question": "?", "says": ["a"] * 11},
        {"question": "?", "says": ["a"], "judge": "kind"},
        {"question": "?", "names_passage": True},  # it has no documents
    ],
)
def test_a_check_that_is_not_valid_is_not_stored(setup, mia, wrong):
    build(setup, mia[0], status=422, checks=[wrong])
    build(setup, mia[0], status=422, checks=[LOOP] * 21)
    assert base.names(setup, mia[0]) == []


# -----------------------------------------------------------------------------
# A version waits for its checks
# -----------------------------------------------------------------------------
def test_a_version_is_used_when_all_its_checks_have_passed(setup, says, model, mia):
    who, _ = mia
    one = build(setup, who, checks=[LOOP])  # the first one replaces nothing
    done = change(setup, who, one, 1, instructions="Rhyme.", checks=[LOOP, KIND])
    assert (done["version"], done["in_use"]) == (2, 1)
    (listed,) = do(setup, who, "GET")["assistants"]
    assert (listed["version"], listed["latest"]) == (1, 2)
    says("It repeats.")
    first = run(setup, who, one, 2, 1)
    assert first == {"number": 1, "passed": True, "in_use": 1, "wrong": [], "answer": "It repeats."}  # fmt: skip
    # The version that waits was asked, evenly, and people still get the old one.
    asked = sent(model)
    assert [m["content"] for m in asked["messages"]] == ["Rhyme.", "What is a loop?"]
    assert asked["temperature"] == 0
    ask(setup, who, one)
    assert sent(model)["messages"][0]["content"] == TUTOR["instructions"]
    says("Don't be stupid.")
    second = run(setup, who, one, 2, 2)
    assert (second["passed"], second["in_use"]) == (False, 1)
    assert second["wrong"] == ["It says: stupid"]
    seen = do(setup, who, "GET", f"/{one}?version=2")
    assert [(o["number"], o["passed"], o["answer"]) for o in seen["outcomes"]] == [
        (1, True, "It repeats."),
        (2, False, "Don't be stupid."),
    ]
    assert (seen["latest"], seen["in_use"], seen["counts"]) == (2, 1, False)
    says("Let us look again.")
    assert run(setup, who, one, 2, 2)["in_use"] == 2
    ask(setup, who, one)
    assert sent(model)["messages"][0]["content"] == "Rhyme."
    done = "SELECT action, detail FROM nettrades_assistant_change ORDER BY id"
    record = [(a, {k: v for k, v in d.items() if k not in ("workspace_id", "shared")}) for a, d in rows(setup.dsn, done)]  # fmt: skip
    assert record == [
        ("create", {"version": 1}),
        ("change", {"version": 2, "waits_for_checks": 2}),
        ("pass_checks", {"version": 2, "checks": 2}),
    ]


def test_a_newer_version_takes_the_place_of_one_that_waits(setup, says, mia):
    who, _ = mia
    one = build(setup, who)
    change(setup, who, one, 1, checks=[LOOP])
    do(setup, who, "PUT", f"/{one}", {**TUTOR, "version": 1}, 409)  # an old page
    change(setup, who, one, 2, name="Coach", checks=[LOOP])
    says("again")
    assert run(setup, who, one, 2, 1)["in_use"] == 1  # it is not the last one
    assert run(setup, who, one, 3, 1)["in_use"] == 3
    # Without checks a version is used at once.
    assert change(setup, who, one, 3)["in_use"] == 4


def test_going_back_is_one_action_when_the_version_has_been_in_use(setup, says, mia):
    who, _ = mia
    one = build(setup, who, checks=[LOOP])
    change(setup, who, one, 1, checks=[LOOP])
    back = do(setup, who, "POST", f"/{one}/versions/1/restore", {"version": 2})
    assert (back["version"], back["in_use"]) == (3, 3)
    # Version 2 never passed, so what comes back from it waits.
    back = do(setup, who, "POST", f"/{one}/versions/2/restore", {"version": 3})
    assert (back["version"], back["in_use"]) == (4, 3)


def test_two_last_checks_at_the_same_time_make_it_used(setup, says, mia):
    who, _ = mia
    one = build(setup, who)
    change(setup, who, one, 1, checks=[LOOP] * 4)
    says("again")
    with ThreadPoolExecutor(4) as many:
        done = list(many.map(lambda n: run(setup, who, one, 2, n), range(1, 5)))
    assert sorted(d["in_use"] for d in done) == [1, 1, 1, 2]


def test_no_answer_says_nothing_about_the_assistant(setup, model, mia):
    who, _ = mia
    one = build(setup, who)
    change(setup, who, one, 1, checks=[LOOP])
    model.status = 500
    r = setup.client.post(f"{base.HERE}/{one}/versions/2/checks/1", headers=who)
    assert r.status_code >= 500 and "error" in r.json()
    assert do(setup, who, "GET", f"/{one}?version=2")["outcomes"] == []
    for version, number in ((2, 0), (2, 2), (3, 1), (1, 1)):
        run(setup, who, one, version, number, 404)


def test_only_the_owner_runs_them_and_sees_the_answers(setup, says, mia, max_):
    (hers, _), (his, _) = mia, max_
    one = build(setup, hers, shared="workspace", checks=[LOOP])
    says("again and again")
    run(setup, hers, one, 1, 1)
    run(setup, his, one, 1, 1, 403)
    seen = do(setup, his, "GET", f"/{one}")
    assert seen["checks"] and seen["outcomes"] == []
    kept = rows(setup.dsn, "SELECT outcome FROM nettrades_assistant_check")
    assert len(kept) == 1 and b"again" not in bytes(kept[0][0])


def test_an_answer_from_documents_names_the_passage(setup, says, mia, monkeypatch):
    who, _ = mia

    async def ground(pool, body, asked, workspace_id, **who_asks):
        return [{"n": 1}]

    monkeypatch.setattr(grounding, "ground", ground)
    named = {"question": "Who?", "names_passage": True}
    one = build(setup, who, documents={}, checks=[named])
    says("Ada")
    assert run(setup, who, one, 1, 1)["wrong"] == ["It names no passage of a document."]
    says("Ada [1]")
    assert run(setup, who, one, 1, 1)["passed"]
