"""#945: training a model from the screen, for the Coordinator's administrator.

The program on the server is tested in test_training_console.py. Here: what may be
added as examples and what is never stored, which orders are taken and which are
refused with the reason, that the examples go with the order, who may see and who
may change, what is recorded, and that the administrators hear how it ended.
"""

from __future__ import annotations

import json

import pytest

import test_application_keys as keys
import training
from test_application_keys import execute, infra, rows, run, sign_in

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
MODEL = {"id": "small", "name": "Small", "card_gb": 2}


def line(question, answer="Yes."):
    said = [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]
    return json.dumps({"messages": said})


GOOD = [line(f"Question {i}?") for i in range(12)]


def one(name="mine", state="complete", **more):
    return {"name": name, "state": state, "offered": False, **more}


def come(dsn, **changed):
    """A visit of the server."""
    said = {"installed": True, "why_not": "", "models": [MODEL], "trainings": []}
    said |= {"work": None, "result": None}
    raw = training.read_report(json.dumps(said | changed).encode())
    return run(dsn, lambda p: training.exchange(p, raw))["order"]


@pytest.fixture
def console(coordinator):
    client, dsn = coordinator
    come(dsn)
    return client, dsn, sign_in(client, dsn, "ada", "admin")[0]


def add(console, lines=GOOD, name="help desk", workspace_id=None):
    client, _, admin = console
    body = {"name": name, "text": "\n".join(lines), "workspace_id": workspace_id}
    return client.post("/training/examples", headers=admin, json=body)


def order(console, what, **more):
    client, _, admin = console
    body = {"what": what, **more}
    return client.post("/training/orders", headers=admin, json=body)


def refused(console, what, status=409, **more):
    r = order(console, what, **more)
    assert r.status_code == status, r.text
    return r.json()["detail"]


def start(console, **more):
    key = add(console).json()["added"]["id"]
    return {"name": "mine", "model": "small", "examples": key, **more}


def test_from_the_examples_to_the_model(console):
    client, dsn, admin = console
    wanted = start(console, epochs=10, stop_model=True)
    r = order(console, "start", **wanted)
    assert r.status_code == 202, r.text
    assert r.json()["asked"]["name"] == "mine"
    assert "an order already" in refused(console, "start", **wanted)
    given = come(dsn)
    assert given["examples"] == "\n".join(GOOD)  # the text itself
    assert (given["epochs"], given["stop_model"]) == (10, True)
    assert "rank" not in given and "on_processor" not in given
    done = {"id": given["id"], "what": "start", "name": "mine", "ok": True}
    work = {"what": "train", "name": "mine"}
    assert come(dsn, result=done, work=work, trainings=[one(state="runs")]) is None
    seen = client.get("/training", headers=admin).json()
    assert seen["asked"] is None and seen["result"]["ok"]
    assert "at work already" in refused(console, "start", **wanted | {"name": "b"})
    come(dsn, trainings=[one()])
    assert order(console, "offer", name="mine").status_code == 202
    client.delete("/training/orders", headers=admin)
    assert order(console, "folder", name="mine").status_code == 202


def test_the_text_of_the_examples_is_never_shown(console):
    client, _, admin = console
    added = add(console)
    assert added.status_code == 201, added.text
    seen = client.get("/training", headers=admin)
    assert "Question" not in added.text + seen.text
    (file,) = seen.json()["examples"]
    assert (file["name"], file["good"]) == ("help desk", 12)


def test_what_seems_private_is_not_stored(console):
    _, dsn, _ = console
    secret = "password: hunter22"
    lines = [*GOOD, GOOD[0], line("Write to ada@example.org"), line("a", secret)]
    added = add(console, lines).json()["added"]
    assert (added["good"], added["twice"], added["private"]) == (12, 1, 2)
    (content,) = rows(dsn, "SELECT content FROM nettrades_training_examples")[0]
    assert "example.org" not in content and "hunter22" not in content


@pytest.mark.parametrize(
    "lines, why",
    [
        (GOOD[:3], "3 examples can be used, and at least 10"),
        ([*GOOD, "no JSON"], "Line 13"),
        ([line(f"a{i}@example.org") for i in range(12)], "12 seem to hold"),
    ],
)
def test_a_file_that_is_no_use(console, lines, why):
    r = add(console, lines)
    assert r.status_code == 422 and why in r.json()["detail"], r.text
    assert rows(console[1], "SELECT 1 FROM nettrades_training_examples") == []


def test_names_and_the_number_of_files(console, monkeypatch):
    assert add(console).status_code == 201
    assert "this name already" in add(console).json()["detail"]
    assert add(console, name="a\nb").status_code == 201  # one line: "a b"
    for name in ("  ", "x" * 101, "a\u202eb"):
        assert add(console, name=name).status_code == 422, name
    monkeypatch.setattr(training, "MAX_FILES", 2)
    assert "delete one first" in add(console, name="c").json()["detail"]


def test_a_file_goes_when_it_is_deleted(console):
    client, dsn, admin = console
    wanted = start(console)
    path = f"/training/examples/{wanted['examples']}"
    order(console, "start", **wanted)
    r = client.delete(path, headers=admin)
    assert r.status_code == 409 and "take the order back" in r.json()["detail"]
    assert client.delete("/training/orders", headers=admin).status_code == 200
    assert client.delete(path, headers=admin).json()["examples"] == []
    assert client.delete(path, headers=admin).status_code == 404
    assert refused(console, "start", 422, **wanted).startswith("there is no file")


@pytest.mark.parametrize(
    "what, report, why",
    [
        ("install", {}, "installed already"),
        ("install", {"installed": False, "why_not": "No room."}, "No room."),
        ("uninstall", {"installed": False}, "isn't installed"),
        ("stop", {}, "nothing is going on"),
        ("go_on", {"trainings": [one()]}, "complete already"),
        ("go_on", {"trainings": [one(state="failed")], "installed": False}, "isn't"),
        ("offer", {"trainings": [one(state="stopped")]}, "isn't complete"),
        ("offer", {"trainings": [one(offered=True)]}, "among the models already"),
        ("folder", {"trainings": [one(state="stopped")]}, "isn't complete"),
        ("folder", {"trainings": [one(folder=True)]}, "there already"),
        ("folder", {"trainings": [one()], "installed": False}, "isn't installed"),
        ("start", {"trainings": [one()]}, "this name already"),
    ],
)
def test_what_is_refused_with_a_reason(console, what, report, why):
    wanted = start(console) if what == "start" else {"name": "mine"}
    come(console[1], **report)
    assert why in refused(console, what, **wanted)


@pytest.mark.parametrize(
    "changed",
    [
        {"name": "../etc"},
        {"name": "models"},  # a folder beside those of the trainings
        {"name": None},
        {"model": "other"},
        {"epochs": 0},
        {"rank": 1000},
        {"length": 10},
        {"rate": 1},
        {"command": "rm"},
        {"examples": "trx_0000000000000000"},
    ],
)
def test_an_order_says_nothing_else(console, changed):
    assert order(console, "start", **start(console) | changed).status_code == 422
    assert come(console[1]) is None


def test_an_unknown_order(console):
    assert "must be one of" in refused(console, "format", 422)
    assert "no training" in refused(console, "delete", 422, name="other")


def test_before_the_first_visit(coordinator):
    client, dsn = coordinator
    admin = sign_in(client, dsn, "ada", "admin")[0]
    seen = client.get("/training", headers=admin).json()
    assert seen["server"] is False and seen["report"] is None
    assert "hasn't come yet" in refused((client, dsn, admin), "install")
    come(dsn)
    execute(dsn, "UPDATE nettrades_training SET reported_at = now() - interval '1 h'")
    assert client.get("/training", headers=admin).json()["silent"]


def test_who_may_look_and_who_may_change(console):
    client, dsn, _ = console
    body = {"name": "x", "text": "\n".join(GOOD)}
    for role in ("operator", "auditor", "member"):
        them = sign_in(client, dsn, f"some-{role}", role)[0]
        seen = client.get("/training", headers=them)
        assert seen.status_code == (403 if role == "member" else 200)
        if role != "member":
            assert seen.json()["may_change"] is False
        asked = client.post("/training/orders", headers=them, json={"what": "stop"})
        added = client.post("/training/examples", headers=them, json=body)
        gone = client.delete("/training/examples/trx_1", headers=them)
        taken = client.delete("/training/orders", headers=them)
        codes = {r.status_code for r in (asked, added, gone, taken)}
        assert codes == {403}, role
    assert client.get("/training").status_code == 401


def test_everything_is_recorded_without_the_text(console):
    _, dsn, _ = console
    order(console, "start", **start(console))
    found = rows(
        dsn,
        "SELECT action, target, detail FROM nettrades_audit"
        " WHERE domain = 'training' ORDER BY id",
    )
    assert [f[:2] for f in found] == [("add_examples", "help desk"), ("start", "mine")]
    assert found[1][2]["examples"] == "help desk" and found[1][2]["number"] == 12
    assert "Question" not in str(found)


@pytest.mark.parametrize("state", ["complete", "failed"])
def test_the_administrators_hear_how_it_ended(console, state):
    _, dsn, _ = console
    come(dsn, trainings=[one(state="runs")])
    for _ in range(2):  # and only once
        come(dsn, trainings=[one(state=state)])
    asked = "SELECT body FROM nettrades_notification WHERE kind = 'training'"
    assert rows(dsn, asked) == [("mine",)]


@pytest.mark.parametrize("raw", [b"", b"[]", b'{"installed": 1}', b"{}"])
def test_what_is_no_report(raw):
    with pytest.raises(training.Invalid):
        training.read_report(raw)
