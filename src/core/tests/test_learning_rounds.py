"""#239, ADR-039: the loop goes round by itself, up to where people decide.

With a real database and the real app. Here stand-ins are only the server's visits
and the clock: learning_rounds.py asks whether the working hours are over for some
time, and the test says for how long they are.
"""

from __future__ import annotations

import datetime as dt

import pytest

import jobs
import learning_rounds
import model_rules
import test_training as screen
import working_hours
from test_application_keys import execute, infra, rows, run
from test_comparison import GOOD
from test_learning import loop
from test_reviews import coordinator

__all__ = ["coordinator", "infra", "loop"]  # fixtures
NIGHT, MORNING, DAY = (dt.timedelta(hours=h) for h in (14, 0.1, -1))


class Rounds:
    """A server that does what it is asked, one visit after the other."""

    def __init__(self, loop, monkeypatch):
        self.loop, self.client, self.dsn = loop, loop.client, loop.dsn
        self.console = (loop.client, loop.dsn, loop.admin)
        self.free, self.there, self.work = NIGHT, {}, None

        async def free(pool, needed):
            return self.free >= needed

        self.real_free = learning_rounds._free
        monkeypatch.setattr(learning_rounds, "_free", free)
        self.set("learning.by_itself", 1)

    def set(self, key, value):
        r = self.client.put(
            f"/settings/{key}", headers=self.loop.admin, json={"value": value}
        )
        assert r.status_code == 200, r.text

    def step(self):
        async def go(pool):
            await learning_rounds.learn_due(jobs.Work(pool, 1, 1))

        run(self.dsn, go)

    def visit(self, **said):
        trainings = [screen.one(name, state) for name, state in self.there.items()]
        return screen.come(self.dsn, trainings=trainings, work=self.work, **said)

    def does(self, state="runs"):
        """The server comes, and does what it is asked. Returns the order."""
        order = self.visit()
        if order is None:
            return None
        what, name = order["what"], order.get("name")
        if what in ("start", "go_on"):
            self.there[name], self.work = state, {"what": "train", "name": name}
        elif what == "ask":
            self.work = {"what": "ask", "name": name}
        elif what == "stop":
            self.there[self.work["name"]], self.work = "stopped", None
        self.visit(result={"id": order["id"], "what": what, "name": name, "ok": True})
        return order

    def ends(self, name, state="complete"):
        self.there[name], self.work = state, None
        self.visit()

    def first(self, **more):
        """An administrator trains the first model of this workspace."""
        self.loop.answers()
        made = self.loop.add().json()["added"]
        said = {"name": "ours", "model": "small", "examples": made["id"], "epochs": 5}
        r = screen.order(self.console, "start", **said, **{"stop_model": True} | more)
        assert r.status_code == 202, r.text
        assert self.does()["epochs"] == 5
        self.ends("ours")

    def told(self):
        found = rows(
            self.dsn,
            "SELECT title, body FROM nettrades_notification WHERE kind = 'training'"
            " AND title NOT IN ('A model is trained', 'A training failed')"
            " ORDER BY created_at",
        )
        return [f"{title}: {body}" for title, body in found]

    def on_its_way(self):
        sql = "SELECT training FROM nettrades_learning_round WHERE training IS NOT NULL"
        return [name for (name,) in rows(self.dsn, sql)]


@pytest.fixture
def rounds(loop, monkeypatch):
    yield Rounds(loop, monkeypatch)
    model_rules.reset()


def test_the_administrators_hear_once_that_there_is_enough(rounds):
    rounds.loop.answers(99)
    rounds.step()
    assert rounds.told() == []
    rounds.loop.answers(1)
    for _ in range(3):
        rounds.step()
    (told,) = rounds.told()
    assert told.startswith("Your experts have written enough") and "100 new" in told
    # The first model of a workspace is a person's decision, whatever is turned on.
    assert rounds.visit() is None and rounds.on_its_way() == []


@pytest.mark.parametrize(
    "key, value", [("learning.enough", 0), ("learning.experts", 0)]
)
def test_nobody_wants_to_hear_it(rounds, key, value):
    rounds.loop.answers()
    rounds.set(key, value)
    rounds.step()
    assert rounds.told() == []


def test_only_what_is_new_counts(rounds):
    rounds.set("learning.by_itself", 0)
    rounds.first()
    rounds.loop.answers(99)
    rounds.step()
    assert rounds.told() == []
    rounds.loop.answers(1)
    rounds.step()
    assert len(rounds.told()) == 1 and rounds.visit() is None


def test_a_round_by_itself(rounds):
    """From new answers to the experts, over two nights."""
    rounds.first()
    rounds.loop.answers(120)
    rounds.free = MORNING
    rounds.step()
    assert rounds.visit() is None  # it isn't worth it any more
    rounds.free = NIGHT
    rounds.step()
    order = rounds.does()
    assert (order["what"], order["name"]) == ("start", "ours-2")
    assert (order["model"], order["epochs"], order["stop_model"]) == ("small", 5, True)
    assert len(order["examples"].split("\n")) > 150  # the older answers too
    rounds.step()
    assert rounds.visit() is None  # it learns

    rounds.free = MORNING  # people come soon
    rounds.step()
    assert rounds.does()["what"] == "stop"
    rounds.free = DAY
    rounds.step()
    assert rounds.visit() is None
    rounds.free = NIGHT
    rounds.step()
    order = rounds.does()
    assert (order["what"], order["name"]) == ("go_on", "ours-2")
    assert order["stop_model"] is True
    rounds.ends("ours-2")
    rounds.step()

    order = rounds.does()
    assert (order["what"], order["name"]) == ("ask", "ours-2")
    rounds.step()
    assert rounds.visit() is None
    rounds.work = None
    answers = {k: GOOD.get(q, "The new one.") for k, q in order["questions"].items()}
    rounds.visit(answers={"name": "ours-2", "answers": answers})
    rounds.step()
    assert rounds.on_its_way() == ["ours-2"]  # the model in use is asked now
    execute(rounds.dsn, "UPDATE nettrades_comparison SET state = 'experts'")
    rounds.step()
    assert rounds.on_its_way() == []
    # From here on people decide, and nothing begins again with the same answers.
    rounds.step()
    assert rounds.visit() is None and rounds.told() == []
    assert "haven't judged" in screen.refused(rounds.console, "offer", name="ours-2")
    # Its set is gone, that of the administrator isn't.
    assert rows(rounds.dsn, "SELECT name FROM nettrades_training_examples") == [
        ("experts",)
    ]
    done = rows(
        rounds.dsn,
        "SELECT DISTINCT action FROM nettrades_training_change"
        " WHERE changed_by = 'system'",
    )
    wanted = {"add_expert_answers", "start", "stop", "go_on", "ask", "delete_examples"}
    assert {a for (a,) in done} == wanted


def test_a_person_stops_it(rounds):
    rounds.first()
    rounds.loop.answers(120)
    rounds.step()
    rounds.does()
    assert screen.order(rounds.console, "stop").status_code == 202
    rounds.step()
    rounds.does()
    for _ in range(2):
        rounds.step()
        assert rounds.visit() is None
    assert rounds.on_its_way() == [] and rounds.told() == []


def test_somebody_turns_it_off_meanwhile(rounds):
    rounds.first()
    rounds.loop.answers(120)
    rounds.step()
    rounds.does()
    rounds.set("learning.by_itself", 0)
    rounds.free = MORNING
    rounds.step()
    assert rounds.does()["what"] == "stop"  # the model has to come back all the same
    rounds.free = NIGHT
    rounds.step()
    assert rounds.visit() is None and rounds.on_its_way() == []


def test_the_training_failed(rounds):
    rounds.first()
    rounds.loop.answers(120)
    rounds.step()
    rounds.does()
    rounds.ends("ours-2", "failed")
    rounds.step()
    assert rounds.on_its_way() == [] and rounds.visit() is None


def test_the_server_says_no(rounds):
    rounds.first()
    rounds.loop.answers(120)
    rounds.step()
    order = rounds.visit()
    why = "There isn't enough room on the disk."
    told = {"id": order["id"], "what": "start", "name": "ours-2"}
    rounds.visit(result={**told, "ok": False, "why": why})
    rounds.step()
    (told,) = rounds.told()
    assert why in told and rounds.on_its_way() == []


def test_it_cannot_begin(rounds):
    """The administrators hear why, and once."""
    rounds.first()
    rounds.loop.answers(120)
    rounds.visit(installed=False)
    for _ in range(2):
        rounds.step()
    (told,) = rounds.told()
    assert "couldn't begin" in told and "isn't installed" in told
    assert rounds.on_its_way() == []
    assert rows(rounds.dsn, "SELECT count(*) FROM nettrades_training_examples") == [
        (1,)
    ]


def test_it_waits_while_the_server_works(rounds):
    rounds.first()
    rounds.loop.answers(120)
    rounds.work = {"what": "folder", "name": "ours"}
    rounds.visit()
    rounds.step()
    assert rounds.visit() is None and rounds.told() == []


def test_it_takes_too_long(rounds):
    rounds.first()
    rounds.loop.answers(120)
    rounds.step()
    rounds.does("stopped")
    rounds.work = None
    rounds.visit()
    execute(
        rounds.dsn,
        "UPDATE nettrades_learning_round SET started_at = now() - interval '15 days'",
    )
    rounds.step()
    (told,) = rounds.told()
    assert "after 14 days" in told and rounds.on_its_way() == []


def test_without_working_hours_nothing_goes_by_itself(rounds):
    """Nobody has said when the model may stop."""

    def free(needed):
        return run(rounds.dsn, lambda pool: rounds.real_free(pool, needed))

    def hours(begin, end):
        """From so many hours from now on, every day, also over midnight."""
        now = dt.datetime.now(dt.timezone.utc)
        span = [(now + h * hour).strftime("%H:%M") for h in (begin, end)]
        value = {"time_zone": "UTC", "week": dict.fromkeys(working_hours.DAYS, [span])}
        value["closed"] = []
        run(
            rounds.dsn, lambda pool: working_hours.change(pool, value, changed_by="ada")
        )

    hour = dt.timedelta(hours=1)
    assert not free(0 * hour)
    hours(-1, 1)
    assert not free(0 * hour)
    hours(1, 3)
    assert free(hour / 2) and not free(2 * hour)


@pytest.mark.parametrize(
    "name, taken, new",
    [
        ("ours", set(), "ours-2"),
        ("ours-2", {"ours", "ours-2"}, "ours-3"),
        ("ours", {"ours-2", "ours-3"}, "ours-4"),
        ("x" * 63, set(), "x" * 50 + "-2"),
    ],
)
def test_the_next_name(name, taken, new):
    assert learning_rounds._next_name(name, taken) == new
