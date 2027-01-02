"""#239, ADR-039: a model that learned from experts against the one in use.

The whole circle, with a real database and the real app: questions and the answers
of experts, a training, the new model is asked what was kept back, the model in use
is asked the same, the experts judge without knowing which is which, and only a
better model may be offered. Stand-ins for the two models give the answers; the real
ones are asked in scripts/testing/train-for-real.py.
"""

from __future__ import annotations

import json

import pytest

import comparison
import jobs
import model_rules
import placement
import test_training as screen
from test_application_keys import execute, infra, rows, run
from test_learning import Loop, learns, loop
from test_reviews import coordinator

__all__ = ["coordinator", "infra", "loop"]  # fixtures
GOOD = {q: f"It is {right}." for q, right in comparison.GENERAL}


class Circle:
    def __init__(self, loop: Loop, monkeypatch):
        self.loop, self.client, self.dsn = loop, loop.client, loop.dsn
        self.console = (loop.client, loop.dsn, loop.admin)
        self.asked = []  # what the model in use was asked
        self.in_use = lambda question: GOOD.get(question, "The old one.")
        monkeypatch.setenv("NETTRADES_LOCAL_MODELS", "old")
        monkeypatch.setattr(placement, "ask", self._ask)
        loop.answers()
        assert loop.add().status_code == 201
        loop.start("new")
        self.complete = [screen.one("new")]
        self.comes()

    async def _ask(self, state, prompt, settings=None, *, checking=False):
        self.asked.append((state["model"], prompt))
        return self.in_use(prompt)

    def comes(self, **said):
        seen = self.client.get("/training", headers=self.loop.admin).json()
        if seen["asked"] and "result" not in said:
            key = rows(self.dsn, "SELECT asked->>'id' FROM nettrades_training")[0][0]
            said["result"] = {"id": key, "what": seen["asked"]["what"], "ok": True}
        return screen.come(self.dsn, trainings=self.complete, **said)

    def server_asks(self, general=GOOD):
        """The order, and the answers of the new model."""
        r = screen.order(self.console, "ask", name="new")
        assert r.status_code == 202, r.text
        questions = screen.come(self.dsn, trainings=self.complete)["questions"]
        work = {"what": "ask", "name": "new"}
        self.comes(work=work)
        answers = {k: general.get(q, "The new one.") for k, q in questions.items()}
        self.comes(answers={"name": "new", "answers": answers})
        return questions

    def job(self):
        async def go(pool):
            await comparison.compare_due(jobs.Work(pool, 1, 1))

        run(self.dsn, go)

    def pairs(self, who=None):
        r = self.client.get("/reviews/comparisons", headers=who or self.loop.rita)
        assert r.status_code == 200, r.text
        return r.json()

    def judge(self, pair, better, who=None):
        path = f"/reviews/comparisons/{pair['name']}/{pair['item_id']}"
        headers = who or self.loop.rita
        return self.client.post(path, headers=headers, json={"better": better})

    def judge_all(self, choose):
        """choose: says what the expert finds better, 'new' or 'old' or both/neither."""
        n = 0
        while pairs := self.pairs()["pairs"]:
            for pair in pairs:
                want = choose(n)
                texts = {"new": "The new one.", "old": "The old one."}
                if want in texts:
                    want = "a" if pair["a"] == texts[want] else "b"
                assert self.judge(pair, want).status_code == 204
                n += 1
        return n

    def now(self):
        seen = self.client.get("/training", headers=self.loop.admin).json()
        return seen["comparisons"].get("new")


@pytest.fixture
def circle(loop, monkeypatch):
    yield Circle(loop, monkeypatch)
    model_rules.reset()


def test_the_whole_circle(circle):
    """From the questions of people to a better model for them."""
    loop = circle.loop
    why = screen.refused(circle.console, "offer", name="new")
    assert why == "compare it with the model in use first"

    questions = circle.server_asks()
    asked = [q for k, q in questions.items() if not k.startswith("general")]
    assert 20 <= len(asked) <= comparison.MOST
    assert not any(map(learns, asked))  # only what it has never seen
    assert circle.now()["state"] == "coordinator"

    circle.job()
    assert {model for model, _ in circle.asked} == {"old"}
    assert sorted(q for _, q in circle.asked) == sorted(questions.values())
    assert circle.now()["state"] == "experts"
    (told,) = rows(
        circle.dsn,
        "SELECT principal_id, body FROM nettrades_notification WHERE title LIKE"
        " 'Which answer%%'",
    )
    assert told[0] == loop.rita_id and str(len(asked)) in told[1]
    why = screen.refused(circle.console, "offer", name="new")
    assert "haven't judged enough" in why

    # The expert sees their own answer and two others, and not whose they are.
    seen = circle.pairs()
    assert seen["left"] == len(asked)
    first = seen["pairs"][0]
    assert set(first) == {"name", "item_id", "question", "right", "a", "b"}
    assert first["right"] == "The expert's answer."
    assert {first["a"], first["b"]} == {"The new one.", "The old one."}
    assert circle.judge_all(lambda n: ("new", "new", "new", "old")[n % 4]) == len(asked)

    done = circle.now()
    assert done["verdict"] == "better" and done["counts"]["open"] == 0
    assert done["counts"]["trained"] > 2 * done["counts"]["in_use"]
    assert rows(
        circle.dsn,
        "SELECT count(*) FROM nettrades_notification"
        " WHERE title = 'The new model is better'",
    ) == [(1,)]
    # Nobody needs the texts any more.
    assert rows(
        circle.dsn,
        "SELECT DISTINCT trained, in_use FROM nettrades_comparison_answer",
    ) == [("", "")]
    assert screen.order(circle.console, "offer", name="new").status_code == 202


def test_which_answer_comes_first_is_by_chance(circle):
    circle.server_asks()
    first = rows(
        circle.dsn, "SELECT DISTINCT trained_first FROM nettrades_comparison_answer"
    )
    assert len(first) == 2


@pytest.mark.parametrize(
    "choose, why",
    [
        (lambda n: "old", "isn't clearly better"),
        (lambda n: ("new", "old")[n % 2], "isn't clearly better"),  # chance
        (lambda n: "both", "isn't clearly better"),
        (lambda n: "neither", "isn't clearly better"),
    ],
)
def test_a_model_that_is_not_better_is_not_offered(circle, choose, why):
    circle.server_asks()
    circle.job()
    circle.judge_all(choose)
    for what in ("offer", "folder"):
        assert why in screen.refused(circle.console, what, name="new")
    # And it isn't tried again until it ends well.
    assert "compared already" in screen.refused(circle.console, "ask", name="new")


def test_a_model_that_lost_what_it_knew(circle):
    circle.server_asks(general={})
    circle.job()
    circle.judge_all(lambda n: "new")
    assert circle.now()["verdict"] == "forgot"
    why = screen.refused(circle.console, "offer", name="new")
    assert why == "it has lost what it knew before"


@pytest.mark.parametrize(
    "counts, knew, knows, says",
    [
        ((15, 5, 0, 0, 0), 10, 10, "better"),
        ((15, 5, 0, 0, 0), 10, 9, "better"),
        ((15, 5, 0, 0, 0), 10, 8, "forgot"),
        ((17, 3, 0, 0, 9), 10, 10, "better"),  # it can't be chance any more
        ((15, 5, 0, 0, 9), 10, 10, "open"),  # it can: the others decide
        ((15, 0, 0, 0, 5), 10, 10, "open"),  # too few
        ((14, 6, 0, 0, 0), 10, 10, "not_better"),
        ((5, 0, 10, 5, 0), 10, 10, "better"),
        ((4, 0, 11, 5, 0), 10, 10, "not_better"),
        ((0, 0, 0, 0, 20), 0, 0, "open"),
        ((0, 0, 0, 0, 0), 0, 0, "not_better"),
    ],
)
def test_the_rule(counts, knew, knows, says):
    names = ("trained", "in_use", "both", "neither", "open")
    general = {
        "in_use": [True] * knew + [False] * (10 - knew),
        "trained": [True] * knows + [False] * (10 - knows),
    }
    assert comparison.verdict(dict(zip(names, counts, strict=True)), general) == says


@pytest.mark.parametrize("questions", [20, 40, 60])
def test_chance_rarely_wins(questions):
    """The rule is looked at after each answer. Two models that are equally good:
    how often is the new one called better at some point? Worked out, not tried."""
    at, wins = {0: 1.0}, 0.0  # how likely it is to be at so many better ones
    for n in range(1, questions + 1):
        after = {}
        for better, likely in at.items():
            for b in (better, better + 1):
                after[b] = after.get(b, 0) + likely / 2
        for b in list(after):
            counts = {"trained": b, "in_use": n - b, "both": 0, "neither": 0}
            counts["open"] = questions - n
            if comparison.verdict(counts, {}) == "better":
                wins += after.pop(b)
        at = after
    assert 0.01 < wins < 0.055


def test_the_general_questions_are_judged_by_their_words():
    assert comparison._knows(list(GOOD.values())) == [True] * len(GOOD)
    assert not any(comparison._knows(["I don't know."] * len(GOOD)))


def test_who_judges(circle):
    circle.server_asks()
    circle.job()
    pair, *_ = circle.pairs()["pairs"]
    for who in (circle.loop.asker, circle.loop.admin):
        assert circle.pairs(who) == {"left": 0, "pairs": []}
        assert circle.judge(pair, "a", who).status_code == 409
    assert circle.judge(pair, "trained").status_code == 422
    assert circle.judge(pair, "both").status_code == 204
    assert circle.judge(pair, "a").status_code == 409  # once


def test_what_is_taken_back_meanwhile_is_judged_by_nobody(circle):
    circle.server_asks()
    circle.job()
    pair, *_ = circle.pairs()["pairs"]
    before = circle.pairs()["left"]
    execute(
        circle.dsn,
        "UPDATE nettrades_review_item SET training_consent = false WHERE item_id = %s",
        pair["item_id"],
    )
    assert circle.pairs()["left"] == before - 1
    assert circle.judge(pair, "a").status_code == 409
    assert circle.now()["counts"]["open"] == before - 1
    circle.job()  # and its texts go
    left = "SELECT count(*) FROM nettrades_comparison_answer WHERE item_id = %s"
    assert rows(circle.dsn, left, pair["item_id"]) == [(0,)]


def test_it_failed_on_the_server(circle):
    screen.order(circle.console, "ask", name="new")
    circle.comes(work={"what": "ask", "name": "new"})
    assert circle.now()["state"] == "server"
    circle.comes(failed={"what": "ask", "why": "No memory."})
    assert (circle.now()["state"], circle.now()["why"]) == ("failed", "No memory.")
    circle.server_asks()  # once more
    assert circle.now()["state"] == "coordinator"


@pytest.mark.parametrize("model", ["new", ""])
def test_without_a_model_to_compare_with(circle, monkeypatch, model):
    circle.server_asks()
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", model or "one,two")
    circle.job()
    now = circle.now()
    assert now["state"] == "failed"
    assert "already" in now["why"] if model else "No single model" in now["why"]
    assert circle.asked == []


def test_the_model_in_use_gives_no_answer(circle):
    def broken(question):
        raise RuntimeError("secret address")

    circle.server_asks()
    circle.in_use = broken
    circle.job()
    assert circle.now()["why"] == "The comparison stopped: RuntimeError."


def test_answers_that_nobody_asked_for(circle):
    for said in ({"name": "new", "answers": {}}, {"name": "x"}, ["a"], "text"):
        circle.comes(answers=said)
    assert circle.now() is None
    circle.server_asks()
    circle.comes(answers={"name": "new", "answers": {}})
    assert circle.now()["state"] == "coordinator"


def test_too_few_questions_are_left(circle):
    execute(
        circle.dsn,
        "UPDATE nettrades_review_item SET training_consent = false WHERE item_id IN"
        " (SELECT item_id FROM nettrades_learned_item WHERE NOT learned LIMIT 20)",
    )
    why = screen.refused(circle.console, "ask", name="new")
    assert "train with more answers" in why
    assert circle.now() is None


def test_a_model_trained_with_a_file_is_not_compared_here(circle):
    """Nobody rated what it learned from, also when it is only for one workspace."""
    circle.complete = [*circle.complete, screen.one("file")]
    circle.comes()
    execute(
        circle.dsn,
        "INSERT INTO nettrades_learned_model (name, workspace_id, experts)"
        " SELECT 'file', workspace_id, false FROM nettrades_workspace LIMIT 1",
    )
    why = screen.refused(circle.console, "ask", 422, name="file")
    assert "learned from your experts" in why
    assert screen.order(circle.console, "offer", name="file").status_code == 202


def test_a_report_with_many_answers_is_read():
    answers = {str(n): "ö" * 3000 for n in range(70)}
    said = {
        "installed": True,
        "why_not": "",
        "models": [],
        "trainings": [],
        "work": None,
    }
    raw = json.dumps({**said, "answers": {"name": "new", "answers": answers}}).encode()
    assert screen.training.read_report(raw)["answers"]["answers"] == answers
