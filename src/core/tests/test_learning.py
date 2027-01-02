"""#239: a model learns from the answers of the organisation's experts.

With a real database and the real app, along the whole way: a question is asked
about an answer of the AI, an expert corrects it, who asked allows learning from it,
it becomes an example, and the training gets it. Then everything that must NOT get
there: without permission, objected to, sensitive, private, asked too early, of
another workspace, deleted or taken back, before and after the training.
"""

from __future__ import annotations

import json

import pytest

import learning
import model_rules
import node_models
import placement
import test_training as screen
import training_examples
from test_application_keys import execute, infra, rows, run, sign_in
from test_reviews import Setup, coordinator

__all__ = ["coordinator", "infra"]  # fixtures


class Loop(Setup):
    """An organisation with one expert, and a server that can train."""

    def __init__(self, client, dsn):
        super().__init__(client, dsn)
        self.rita, self.rita_id = self.reviewer("rita")
        self.set("learning.wait_days", 0)  # the answers here are new
        screen.come(dsn)
        ((self.workspace,),) = rows(
            dsn, "SELECT workspace_id FROM nettrades_workspace WHERE is_default"
        )

    def set(self, key, value):
        r = self.client.put(
            f"/settings/{key}", headers=self.admin, json={"value": value}
        )
        assert r.status_code == 200, r.text

    def turn(self, on):
        self.set("learning.experts", int(on))

    def answers(self, number=150, *, say="Question {}?", **column):
        """Answered questions of two people, all allowed, as the database has them."""
        made = {
            "workspace_id": self.workspace,
            "ai_answer": "",
            "verdict": "answer",
            "answer": "The expert's answer.",
            "training_consent": True,
            "special_category": False,
            "created_at": "now",
            "answered_at": "now",
            "route_at": None,
        } | column
        first = rows(self.dsn, "SELECT count(*) FROM nettrades_review_item")[0][0]
        ids = [f"rev_{n:026d}" for n in range(first, first + number)]
        asked = [say.format(n) for n in range(first, first + number)]
        execute(
            self.dsn,
            "INSERT INTO nettrades_review_item (item_id, question, field_id,"
            f" data_class, state, answered_by, asked_by, {', '.join(made)})"
            " SELECT i, q, %s, 'internal', 'answered', %s,"
            " CASE WHEN right(i, 1)::int %% 2 = 0 THEN %s ELSE %s END"
            f"{', %s' * len(made)} FROM unnest(%s::text[], %s::text[]) AS x (i, q)",
            self.field,
            self.rita_id,
            self.asker_id,
            self.admin_id,
            *made.values(),
            ids,
            asked,
        )

    def found(self):
        """Where there is something to learn from; None when it is turned off."""
        r = self.client.get("/training/experts", headers=self.admin)
        assert r.status_code == 200, r.text
        got = r.json()
        names = ("workspace_id", "name", "answers")
        return (
            [tuple(map(w.get, names)) for w in got["workspaces"]] if got["on"] else None
        )

    def add(self, *about, **more):
        if about:  # a reviewer of a subject
            return super().add(*about)
        body = {"workspace_id": self.workspace, "name": "experts", "agreed": True}
        return self.client.post(
            "/training/experts", headers=self.admin, json=body | more
        )

    def start(self, name="ours"):
        """Orders a training with the newest set, and what the server gets."""
        seen = self.client.get("/training", headers=self.admin).json()
        console = (self.client, self.dsn, self.admin)
        r = screen.order(
            console,
            "start",
            name=name,
            model="small",
            examples=seen["examples"][0]["id"],
        )
        assert r.status_code == 202, r.text
        return screen.come(self.dsn)

    def gets(self):
        return [json.loads(x)["messages"] for x in self.start()["examples"].split("\n")]


@pytest.fixture
def loop(coordinator):
    made = Loop(*coordinator)
    made.turn(True)
    return made


def learns(question):
    return training_examples.part_of(question) == "training"


def test_from_the_question_to_the_training(loop):
    question = next(
        q for q in map("May I send it back, {}?".format, range(99)) if learns(q)
    )
    item = loop.asked(question=question, ai_answer="Within 14 days.")
    r = loop.do(loop.rita, item, "answer", verdict="correct", answer="Within 30 days.")
    assert r.status_code == 200, r.text
    loop.answers()
    path = f"/reviews/{item['item_id']}/training"
    loop.client.put(path, headers=loop.asker, json={"consent": True})
    ((_, _, number),) = loop.found()
    assert number == 151
    added = loop.add()
    assert added.status_code == 201, added.text
    got = added.json()["added"]
    assert got["good"] + got["kept_back"] == 151 and got["kept_back"] >= 20
    assert "Within" not in added.text  # numbers only, also for administrators
    pairs = {q["content"]: a["content"] for q, a in loop.gets()}
    assert len(pairs) == got["good"]
    assert pairs[question] == "Within 30 days."  # the expert's, not the AI's
    assert all(map(learns, pairs))  # what is kept back to ask isn't learned


def test_people_have_time_to_think_again(loop):
    loop.answers()
    loop.set("learning.wait_days", 7)
    assert loop.found() == []
    assert loop.add().status_code == 409
    execute(
        loop.dsn,
        "UPDATE nettrades_review_item SET answered_at = now() - interval '8 days'"
        " WHERE right(item_id, 1) <> '0'",
    )
    ((_, _, number),) = loop.found()
    assert number == 135 and loop.add().status_code == 201


def test_an_approved_answer_is_learned_with_what_the_expert_adds(loop):
    loop.answers(ai_answer="Yes.", verdict="approve", answer="Bring the receipt.")
    loop.answers(9, ai_answer="No.", verdict="approve", answer="", say="Other {}?")
    assert loop.add().status_code == 201
    said = {a["content"] for _, a in loop.gets()}
    assert said == {"Yes.\n\nBring the receipt.", "No."}


@pytest.mark.parametrize(
    "column",
    [
        {"training_consent": None},
        {"training_consent": False},
        {"special_category": True},
        {"created_at": "yesterday"},  # before it was turned on
        {"objected_at": "now"},
        {"expert_objected_at": "now"},
    ],
)
def test_what_nobody_may_learn_from(loop, column):
    loop.answers(**column)
    assert loop.found() == []
    r = loop.add()
    assert r.status_code == 409 and r.json()["detail"].startswith("0 answers")


def test_what_is_left_out(loop, monkeypatch):
    loop.answers()
    loop.answers(5, say="Call me at 020 7946 0958, please, {}")
    loop.answers(3, answer="password: hunter22", say="What is it, {}?")
    loop.answers(4, say="The same question?")
    loop.answers(1, answer="x" * 30_000, say="Long {}?")
    left = loop.add().json()["added"]["left_out"]
    assert left == {"private": 8, "twice": 3, "long": 1}
    monkeypatch.setattr(learning, "MOST_OF_ONE", 70)
    added = loop.add(name="fewer").json()["added"]
    assert added["good"] + added["kept_back"] == 140
    assert added["left_out"]["one_person"] == 11


def test_a_question_is_never_learned_and_asked():
    def item(n, question):
        said = {"ai_answer": "", "answer": "Yes.", "verdict": "answer"}
        return {"item_id": n, "asked_by": n, "question": question, **said}

    asked = [item(2 * n, f"May I, {n}?") for n in range(300)]
    again = [item(2 * n + 1, f"  MAY i {n} ") for n in range(300)]
    one = learning.choose(asked)
    other = learning.choose(again)
    assert [n + 1 for n in one.learn] == other.learn
    assert 30 < len(one.keep_back) < 90
    assert learning.choose(asked + again).left_out == {"twice": 300}


def test_what_is_taken_back_is_gone_from_the_next_training(loop):
    loop.answers()
    loop.add()
    gone = (
        "UPDATE nettrades_review_item SET training_consent = false WHERE question = %s"
    )
    first = next(q for q in map("Question {}?".format, range(150)) if learns(q))
    execute(loop.dsn, gone, first)
    asked = {q["content"] for q, _ in loop.gets()}
    assert asked and first not in asked


@pytest.mark.parametrize("how", ["consent", "deleted", "expert"])
def test_a_model_that_learned_what_is_taken_back(loop, how):
    loop.answers()
    loop.add()
    given = loop.start()
    done = {"id": given["id"], "what": "start", "name": "ours", "ok": True}
    complete = screen.one("ours")
    screen.come(loop.dsn, result=done, trainings=[complete])
    learned = {
        json.loads(x)["messages"][0]["content"] for x in given["examples"].split("\n")
    }
    item = rows(
        loop.dsn,
        "SELECT min(item_id) FROM nettrades_review_item WHERE question = ANY(%s)"
        " AND asked_by = %s",
        list(learned),
        loop.asker_id,
    )[0][0]
    path = f"/reviews/{item}"
    if how == "deleted":
        r = loop.client.delete(path, headers=loop.asker)
    else:
        who = loop.asker if how == "consent" else loop.rita
        body = {"consent": how != "consent", "objects": how == "expert"}
        r = loop.client.put(f"{path}/training", headers=who, json=body)
    assert r.status_code < 300, r.text
    seen = loop.client.get("/training", headers=loop.admin).json()
    assert seen["learned"] == {"ours": 1}
    console = (loop.client, loop.dsn, loop.admin)
    for what in ("offer", "folder"):
        why = screen.refused(console, what, name="ours")
        assert why.startswith("1 of the answers"), why
    # Deleted. Its model can still be somewhere, so the name isn't given again.
    assert screen.order(console, "delete", name="ours").status_code == 202
    given = screen.come(loop.dsn)
    done = {"id": given["id"], "what": "delete", "name": "ours", "ok": True}
    screen.come(loop.dsn, result=done)
    key = seen["examples"][0]["id"]
    why = screen.refused(console, "start", name="ours", model="small", examples=key)
    assert "belongs to a workspace already" in why
    loop.start("newer")
    seen = loop.client.get("/training", headers=loop.admin).json()
    assert seen["learned"] == {"ours": 1, "newer": 0}


def test_only_its_workspace_can_ask_a_model_that_learned(loop, monkeypatch):
    """ADR-039: checked by the Coordinator, whatever the model itself would say."""
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", "ours")
    loop.answers()
    loop.add()
    loop.start()
    try:
        run(loop.dsn, model_rules.refresh)
        assert "ours" in placement.allowed_models(loop.workspace)
        assert placement.default_for(loop.workspace) == "ours"
        for other in ("wsp_other", None):
            now = placement.situation(other)
            assert placement.allowed_models(other) == set()
            assert placement.default_for(other) is None
            # By its name, as a file of the server, and when no model is named.
            for model in ("ours", "models/ours.gguf", None):
                with pytest.raises(model_rules.NotAllowed):
                    placement.plan(model=model, data_class=None, now=now)
        now = placement.situation(loop.workspace)
        assert placement.plan(model="ours", data_class=None, now=now).placements
        assert "ours" not in placement.own_models()
        assert model_rules.learned("ours.gguf") and not model_rules.learned("other")
    finally:
        model_rules.reset()


def test_a_file_says_who_may_use_what_learns_from_it(loop):
    """A model can repeat its examples, so the file says whose they are, and a model
    of a workspace is closed to all others, as with the answers of experts."""
    console = (loop.client, loop.dsn, loop.admin)
    seen = loop.client.get("/training", headers=loop.admin).json()
    assert loop.workspace in [w["workspace_id"] for w in seen["workspaces"]]
    assert screen.add(console, workspace_id="wsp_none").status_code == 422
    body = {"name": "nobody said it", "text": "\n".join(screen.GOOD)}
    r = loop.client.post("/training/examples", headers=loop.admin, json=body)
    assert r.status_code == 422 and "workspace_id" in r.text
    for name, whose in (("ours", loop.workspace), ("everybodys", None)):
        assert screen.add(console, name=name, workspace_id=whose).status_code == 201
        order = loop.start(name)
        assert len(order["examples"].split("\n")) == len(screen.GOOD)
        screen.come(loop.dsn, result={"id": order["id"], "ok": True, "why": ""})
    # Neither learned from the experts, so nothing that is for those holds for them.
    seen = loop.client.get("/training", headers=loop.admin).json()
    assert seen["learned"] == {}
    assert [f["experts"] for f in seen["examples"]] == [False, False]
    try:
        run(loop.dsn, model_rules.refresh)
        assert model_rules.learned("ours") and not model_rules.learned("everybodys")
        with pytest.raises(model_rules.NotAllowed):
            now = placement.situation("wsp_other")
            placement.plan(model="ours", data_class=None, now=now)
    finally:
        model_rules.reset()


def test_who_may_only_look_gets_no_list_of_workspaces(loop):
    them = sign_in(loop.client, loop.dsn, "otto", "auditor")[0]
    assert loop.client.get("/training", headers=them).json()["workspaces"] == []


def test_no_computer_gets_a_model_that_learned(loop, monkeypatch):
    shelf = node_models.Shelf()

    async def all_models(pool):
        return [{"file": "ours.gguf"}, {"file": "other.gguf"}]

    async def rule():
        return {"own_models": {"choice": "any"}}

    monkeypatch.setattr(shelf, "_all", all_models)
    monkeypatch.setattr(node_models.node_policy, "for_nodes", rule)
    monkeypatch.setitem(model_rules._learned, "ours", loop.workspace)
    assert run(loop.dsn, shelf.offered) == [{"file": "other.gguf"}]


@pytest.mark.parametrize("how", ["turned off", "taken back"])
def test_an_order_that_cannot_be_done_any_more(loop, how):
    loop.answers()
    loop.add()
    console = (loop.client, loop.dsn, loop.admin)
    key = loop.client.get("/training", headers=loop.admin).json()["examples"][0]["id"]
    screen.order(console, "start", name="ours", model="small", examples=key)
    if how == "turned off":
        loop.turn(False)
    else:
        execute(loop.dsn, "UPDATE nettrades_review_item SET training_consent = false")
    assert screen.come(loop.dsn) is None
    seen = loop.client.get("/training", headers=loop.admin).json()
    assert seen["asked"] is None and not seen["result"]["ok"]
    assert "taken back" in seen["result"]["why"]


def test_it_is_off_until_somebody_turns_it_on(loop):
    loop.turn(False)
    loop.answers()
    assert loop.found() is None
    assert "turned off" in loop.add().json()["detail"]
    loop.turn(True)  # and from now on: not what was asked while it was off
    assert loop.found() == []
    loop.answers(say="Later {}?")
    assert loop.found()[0][2] == 150


def test_each_workspace_by_itself_and_what_is_refused(loop):
    body = {"name": "Second"}
    r = loop.client.post("/workspaces", headers=loop.admin, json=body)
    assert r.status_code == 201, r.text
    other = r.json()["workspace_id"]
    loop.answers(say="Here {}?")
    loop.answers(140, say="There {}?", workspace_id=other)
    assert [(name, n) for _, name, n in loop.found()][1:] == [("Second", 140)]
    assert loop.add(workspace_id=other).status_code == 201
    assert all(q["content"].startswith("There") for q, _ in loop.gets())
    assert "may know these answers" in loop.add(agreed=False).json()["detail"]
    assert loop.add(workspace_id="wsp_none", name="b").status_code == 422
    assert "this name already" in loop.add().json()["detail"]


def test_who_may_see_and_who_may_add(loop):
    for who in (loop.asker, loop.rita):
        assert loop.client.get("/training/experts", headers=who).status_code == 403
        r = loop.client.post(
            "/training/experts",
            headers=who,
            json={"workspace_id": loop.workspace, "name": "x", "agreed": True},
        )
        assert r.status_code == 403


def test_what_is_recorded_has_no_texts(loop):
    loop.answers()
    loop.add()
    action, detail = rows(
        loop.dsn,
        "SELECT action, detail FROM nettrades_audit WHERE domain = 'training'"
        " ORDER BY entry DESC LIMIT 1",
    )[0]
    assert action == "add_expert_answers"
    assert set(detail) == {"workspace_id", "examples"}
    ((content,),) = rows(loop.dsn, "SELECT content FROM nettrades_training_examples")
    assert content == ""
