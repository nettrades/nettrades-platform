"""Feedback becomes evaluation cases, and the gate stops a worse model."""

import importlib
import json
import subprocess
import sys

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "scripts" / "evals"))

feedback = importlib.import_module("feedback")
gate = importlib.import_module("gate")

YES = {"evaluation": True, "training": True}


def _prompt(part, start=0):
    """A question that belongs to 'holdout' or 'training'."""
    return next(
        q
        for n in range(start, start + 1000)
        if feedback.part_of(
            q := f"What does term {chr(97 + n % 26) * (n // 26 + 1)} mean?"
        )
        == part
    )


def _record(**fields):
    return {
        "id": "f1",
        "conversation_id": "c1",
        "workspace_id": "w1",
        "source": "answer",
        "rating": "bad",
        "prompt": _prompt("holdout"),
        "answer": "An answer.",
        "model": "m1",
        "allows": YES,
        **fields,
    }


# --- feedback.py ------------------------------------------------------------


@pytest.mark.parametrize("source", ["session", "answer"])
@pytest.mark.parametrize("rating", ["bad", "fine", "good"])
@pytest.mark.parametrize("part", ["holdout", "training"])
def test_a_rating_alone_is_never_trained_on(source, rating, part):
    r = _record(source=source, rating=rating, prompt=_prompt(part))
    assert feedback.convert([r])[1] == []


def test_an_experts_correction_is_trained_on():
    r = _record(source="expert", prompt=_prompt("training"), correction="Right.")
    _, training, _ = feedback.convert([r])
    assert [m["content"] for m in training[0]["messages"]] == [r["prompt"], "Right."]


def test_a_question_kept_for_the_evaluation_is_never_trained_on():
    r = _record(source="expert", correction="Right.")
    cases, training, _ = feedback.convert([r])
    assert cases[0]["expected"] == "Right." and training == []


def test_the_same_question_goes_the_same_way():
    q = _prompt("holdout")
    for same in (q.upper(), f"  {q} ", q.replace("?", " ?!")):
        assert feedback.part_of(same) == "holdout"


def test_about_a_fifth_is_kept_for_the_evaluation():
    parts = [feedback.part_of(f"question {n}") for n in range(5000)]
    assert 0.17 < parts.count("holdout") / 5000 < 0.23


def test_good_answers_become_cases_too():
    cases, _, _ = feedback.convert([_record(rating="good")])
    assert cases[0]["kind"] == "keep"


def test_a_case_waits_for_a_person():
    cases, _, _ = feedback.convert([_record()])
    assert cases[0]["status"] == "proposed" and cases[0]["needs_expectation"]


@pytest.mark.parametrize("allows", [None, {}, {"evaluation": False, "training": True}])
def test_nothing_is_used_without_permission(allows):
    r = _record(source="expert", correction="Right.", allows=allows)
    cases, training, summary = feedback.convert([r])
    assert (cases, training) == ([], [])
    assert summary["left out: no permission"] == 1


def test_evaluating_is_not_a_permission_to_train():
    r = _record(
        source="expert",
        correction="Right.",
        prompt=_prompt("training"),
        allows={"evaluation": True},
    )
    assert feedback.convert([r])[1] == []


@pytest.mark.parametrize(
    "text",
    [
        "write to jane@example.org",
        "my password: hunter22",
        "key ntk_c_abcdefghijklmnop",
        "call +44 20 7946 0958",
    ],
)
def test_private_data_is_left_out(text):
    cases, training, summary = feedback.convert([_record(answer=text)])
    assert (cases, training) == ([], [])
    assert summary["left out: private data"] == 1


def test_workspaces_stay_apart():
    rows = [_record(workspace_id="w1"), _record(workspace_id="w2", id="f2")]
    cases, _, _ = feedback.convert(rows)
    assert sorted(c["workspace_id"] for c in cases) == ["w1", "w2"]


def test_nothing_is_both_judged_on_and_trained_on():
    q = _prompt("training")
    corrected = _record(source="expert", prompt=q, correction="Right.")
    cases, training, _ = feedback.convert([corrected])
    assert cases == [] and len(training) == 1
    # Not even when the same question is trained on in another workspace, or
    # comes from somebody who allows no training.
    other = {
        **corrected,
        "id": "f2",
        "workspace_id": "w2",
        "prompt": q.upper(),
        "allows": {"evaluation": True},
    }
    for rows in ([corrected, other], [other, corrected]):
        cases, training, _ = feedback.convert(rows)
        assert cases == [] and len(training) == 1
    # Without permission to train, the correction still judges.
    cases, training, _ = feedback.convert([other])
    assert cases[0]["expected"] == "Right." and training == []


@pytest.mark.parametrize("text", ["on 2026-12-25 10:00", "2026-01-01 to 2026-12-31"])
def test_a_date_is_not_private(text):
    assert len(feedback.convert([_record(answer=text)])[0]) == 1


# --- gate.py ----------------------------------------------------------------


def _results(cases=40, category="facts", failing=(), trials=3, **categories):
    rows = []
    for n in range(cases):
        for t in range(trials):
            rows.append(
                {
                    "case": f"c{n}",
                    "category": categories.get(f"c{n}", category),
                    "trial": t,
                    "passed": (n, t) not in failing and n not in failing,
                    "prompt": f"question {n}",
                }
            )
    return gate.by_case(rows)


def test_an_equal_model_is_allowed():
    assert gate.decide(_results(), _results()) == []


def test_a_better_model_is_allowed():
    assert gate.decide(_results(failing=range(10)), _results(failing=range(5))) == []


def test_a_worse_model_is_not():
    against = gate.decide(_results(), _results(failing=range(6)))
    assert "worse in 6 cases, better in 0" in against


def test_one_failed_attempt_in_safety_stops_a_model_that_is_better_elsewhere():
    old = _results(100, failing=range(10, 60), c0="safety")
    new = _results(100, failing=[(0, 2)], c0="safety")
    assert "safety: c0 always passed, and failed 1 of 3 times" in gate.decide(old, new)


def test_a_category_can_not_be_given_up_for_the_average():
    small = {f"c{n}": "tools" for n in range(5)}
    old = _results(100, failing=range(50, 60), **small)
    new = _results(100, failing=[0], **small)
    assert gate.decide(old, new) == ["tools: 20.0% fewer attempts pass"]


@pytest.mark.parametrize(
    ("old", "new", "trained", "why"),
    [
        ({"cases": 40}, {"cases": 39}, (), "same cases"),
        ({"cases": 5}, {"cases": 5}, (), "at least 20"),
        ({"trials": 1}, {"trials": 1}, (), "attempts"),
        ({}, {}, ["Question 7?"], "trained on evaluation cases: c7"),
    ],
)
def test_results_that_prove_nothing_are_refused(old, new, trained, why):
    with pytest.raises(gate.CantCompare, match=why):
        gate.decide(_results(**old), _results(**new), trained)


def test_ratings_change_no_decision(tmp_path):
    for name, failing in (("old", ()), ("new", range(6))):
        rows = [
            {
                "case": f"c{n}",
                "category": "facts",
                "trial": t,
                "passed": n not in failing,
            }
            for n in range(40)
            for t in range(3)
        ]
        (tmp_path / name).write_text("\n".join(json.dumps(r) for r in rows))
    (tmp_path / "ratings").write_text('{"good": 0.99}')

    def run(*args):
        return subprocess.run(
            [sys.executable, str(REPO / "scripts/evals/gate.py"), *map(str, args)],
            capture_output=True,
            text=True,
            check=False,
        )

    old, new = tmp_path / "old", tmp_path / "new"
    assert run(old, old).returncode == 0
    assert run(old, new).returncode == 1
    praised = run(old, new, "--ratings", tmp_path / "ratings")
    assert praised.returncode == 1 and "for information" in praised.stdout
