"""#945: the server's side of the page "Train a model", scripts/training-console.py.

It runs on a folder of its own. In place of scripts/train.py stands a program that
behaves as the test says, and in place of Docker Compose a list of what runs. So
nothing is installed or trained here. Tested:
  - each order, and that a name or a place from outside can't lead elsewhere;
  - the server's own model stops only when the order says so, and is started again
    after success, after a failure and after a restart of the server;
  - a training that was interrupted goes on by itself, three times at most;
  - a result isn't lost when the Coordinator is away.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from types import SimpleNamespace

import pytest

import training
from conftest import REPO

SCRIPTS = REPO / "scripts"
# What stands in for train.py. It says what it was asked, writes what a training
# writes, and ends as the file "ends" says: a number, or "waits" until Ctrl+C.
PROGRAM = """
import pathlib, sys, time
at = pathlib.Path(__file__).parents[1]
with open(at / "asked", "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
ends = (at / "ends").read_text()
if sys.argv[1] == "run":
    with open(at / "read", "a") as f:
        f.write(pathlib.Path(sys.argv[3]).read_text())
    out = at / "training" / sys.argv[2] / "out"
    out.mkdir(exist_ok=True)
    (out / "progress.json").write_text('{"step": 3, "steps": 12}')
try:
    if ends == "waits":
        time.sleep(60)
except KeyboardInterrupt:
    sys.exit(1)
if ends == "0" and sys.argv[1] == "run":
    (out / f"{sys.argv[2]}.gguf").write_bytes(b"GGUF")
if ends == "0" and sys.argv[1] == "folder":
    made = at / "training" / sys.argv[2] / "out" / sys.argv[2]
    made.mkdir()
    (made / "config.json").write_text("{}")
if sys.argv[1] == "ask":
    with open(at / "read", "a") as f:
        f.write(pathlib.Path(sys.argv[3]).read_text())
    out = at / "training" / sys.argv[2] / "out"
    (out / "asked.json").write_text('{"step": 1, "steps": 2}')
    if ends == "0":
        (out / "answers.json").write_text('{"a": "Yes."}')
if ends not in ("0", "waits"):
    print("first line\\nIt is too small.", file=sys.stderr)
    sys.exit(int(ends))
"""
ORDER = {
    "id": "1",
    "what": "start",
    "name": "mine",
    "model": "smollm2-135m",
    "examples": '{"messages": []}\n{"messages": []}',
    "epochs": 5,
}


def load(name):
    sys.path.insert(0, str(SCRIPTS))
    try:
        file = SCRIPTS / f"{name}.py"
        spec = importlib.util.spec_from_file_location(name.replace("-", "_"), file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


@pytest.fixture
def server(tmp_path, monkeypatch):
    """The program on its own folder: orders in, reports out."""
    monkeypatch.setenv("NETTRADES_TRAINING_DIR", str(tmp_path / "training"))
    program = load("training-console")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "train.py").write_text(PROGRAM)
    (tmp_path / "ends").write_text("0")
    (tmp_path / "state").mkdir()
    (tmp_path / "models").mkdir()
    monkeypatch.setattr(program, "ROOT", tmp_path)
    monkeypatch.setattr(program, "STATE", tmp_path / "state")
    monkeypatch.setattr(program, "MODELS", tmp_path / "models")
    monkeypatch.setattr(program, "VISIT_SECONDS", 0.05)
    monkeypatch.setattr(program.time, "sleep", lambda s: None)
    for name, value in {
        "right_computer": None,
        "installed": True,
        "needs_disk": None,
        "cards": [],
    }.items():
        monkeypatch.setattr(program.train, name, lambda *a, value=value: value)
    me = SimpleNamespace(
        program=program,
        at=tmp_path,
        running=["llama-cpp", "postgres"],
        did=[],  # with the engine
        orders=[],  # what each visit brings; after the last one, nothing
        reports=[],
        away=0,  # so many visits don't reach the Coordinator
        each=lambda report: None,
    )

    def compose(*args, given=None, **more):
        if args[0] == "ps":
            return "\n".join(me.running)
        if args[0] == "exec":
            report = json.loads(given)
            training.read_report(given.encode())  # the Coordinator understands it
            if me.away:
                me.away -= 1
                raise RuntimeError("exec: no such container")
            me.reports.append(report)
            me.each(report)
            order = me.orders.pop(0) if me.orders else None
            return json.dumps({"order": order})
        me.did.append(args[0])
        if args[0] == "stop":
            me.running = [name for name in me.running if name not in args[1:]]
        else:
            me.running += args[len(program.START) :]
        return ""

    monkeypatch.setattr(program, "compose", compose)
    me.asked = lambda: (
        (tmp_path / "asked").read_text().splitlines()
        if (tmp_path / "asked").exists()
        else []
    )
    return me


def last(server):
    return server.reports[-1]


def test_a_visit_without_an_order(server):
    assert server.program.at_work() == 0
    report = last(server)
    assert report["installed"] and report["work"] is None and report["trainings"] == []
    assert report["answering"] == ["llama-cpp"]
    assert "smollm2-135m" in [m["id"] for m in report["models"]]
    assert server.did == [] and server.asked() == []


def test_a_training_from_the_order_to_the_result(server):
    server.orders = [ORDER]
    assert server.program.at_work() == 0
    (asked,) = server.asked()
    home = server.at / "training" / "mine"
    assert asked == f"run mine {home}/given.jsonl --model smollm2-135m --epochs 5"
    assert (server.at / "read").read_text() == ORDER["examples"]
    # People wrote them, and nobody needs them any more.
    assert not (home / "given.jsonl").exists()
    (found,) = last(server)["trainings"]
    assert (found["state"], found["examples"], found["bytes"]) == ("complete", 2, 4)
    assert server.did == []  # nobody said that the model may stop
    told = [r["result"] for r in server.reports if r["result"]]
    assert [(t["id"], t["ok"]) for t in told] == [("1", True)]


@pytest.mark.parametrize("ends", ["0", "1"])
def test_the_model_makes_room_and_comes_back(server, ends):
    (server.at / "ends").write_text(ends)
    server.orders = [{**ORDER, "stop_model": True}]
    assert server.program.at_work() == 0
    assert server.did == ["stop", "up"]
    assert "llama-cpp" in server.running
    assert not (server.at / "state" / "stopped.json").exists()


def test_why_it_failed(server):
    (server.at / "ends").write_text("1")
    server.orders = [ORDER]
    server.program.at_work()
    (found,) = last(server)["trainings"]
    assert (found["state"], found["why"]) == ("failed", "It is too small.")
    (server.at / "ends").write_text("0")
    server.orders = [{"id": "2", "what": "go_on", "name": "mine"}]
    server.program.at_work()
    assert last(server)["trainings"][0]["state"] == "complete"
    assert server.asked()[0] == server.asked()[1]  # the same training


def test_it_is_stopped(server):
    (server.at / "ends").write_text("waits")
    server.orders = [{**ORDER, "stop_model": True}]
    file = server.at / "training" / "mine" / "out" / "progress.json"

    def when_it_trains(report):
        if file.exists() and not server.orders and report["work"]:
            server.orders = [{"id": "2", "what": "stop"}]

    server.each = when_it_trains
    assert server.program.at_work() == 0
    (found,) = last(server)["trainings"]
    assert (found["state"], found["why"]) == ("stopped", "")
    assert server.did == ["stop", "up"]


def test_after_a_restart_it_goes_on(server):
    """The server was switched off while it trained, with the model stopped."""
    home = server.at / "training" / "mine"
    home.mkdir(parents=True)
    (home / "given.jsonl").write_text("{}")
    (home / "order.json").write_text('{"model": "smollm2-135m"}')
    state = server.at / "state"
    doing = {"what": "train", "name": "mine", "stop_model": True, "tries": 1}
    (state / "doing.json").write_text(json.dumps(doing))
    (state / "stopped.json").write_text('["llama-cpp"]')
    server.running = ["postgres"]
    assert server.program.at_work() == 0
    assert len(server.asked()) == 1 and server.did == ["up"]
    assert last(server)["trainings"][0]["state"] == "complete"


def test_after_three_times_it_stops_trying(server):
    home = server.at / "training" / "mine"
    home.mkdir(parents=True)
    (home / "given.jsonl").write_text("{}")
    (home / "order.json").write_text('{"model": "smollm2-135m"}')
    doing = {"what": "train", "name": "mine", "tries": 3}
    (server.at / "state" / "doing.json").write_text(json.dumps(doing))
    (server.at / "state" / "stopped.json").write_text('["llama-cpp"]')
    server.running = []
    assert server.program.at_work() == 0
    assert server.asked() == [] and server.did == ["up"]
    (found,) = last(server)["trainings"]
    assert found["state"] == "failed" and "interrupted 3 times" in found["why"]


def test_the_coordinator_is_away(server):
    """A training goes on without it. What the order did is told when it is back,
    so the same order isn't done again."""
    server.orders = [ORDER]
    server.each = lambda report: setattr(server, "away", 100)
    assert server.program.at_work() == 1  # said in the log of the timer
    assert len(server.asked()) == 1
    server.each, server.away = lambda report: None, 0
    assert server.program.at_work() == 0  # a minute later
    assert server.reports[1]["result"]["id"] == "1"
    assert last(server)["trainings"][0]["state"] == "complete"
    assert len(server.asked()) == 1


@pytest.mark.parametrize("name", ["../other", "models", "", None, "A", "a/b"])
@pytest.mark.parametrize("what", ["start", "go_on", "delete", "offer", "folder"])
def test_a_name_leads_nowhere_else(server, what, name):
    other = server.at / "other"
    other.mkdir()
    (other / "order.json").write_text("{}")
    server.orders = [{**ORDER, "what": what, "name": name}]
    server.program.at_work()
    (told,) = [r["result"] for r in server.reports if r["result"]]
    assert told["ok"] is False and server.asked() == []
    assert (other / "order.json").exists()


def test_install_and_remove(server):
    server.orders = [
        {"id": "1", "what": "install"},
    ]
    server.program.at_work()
    (server.at / "ends").write_text("1")
    server.orders = [{"id": "2", "what": "uninstall"}]
    server.program.at_work()
    assert server.asked() == ["install", "remove"]
    assert last(server)["failed"]["why"] == "It is too small."


def test_the_result_among_the_models(server):
    server.orders = [ORDER]
    server.program.at_work()
    assert not last(server)["trainings"][0]["offered"]
    for ok in (True, False):  # the second time there is one already
        server.orders = [{"id": "2", "what": "offer", "name": "mine"}]
        server.program.at_work()
        assert last(server)["result"] is None or last(server)["result"]["ok"] is ok
    assert (server.at / "models" / "mine.gguf").read_bytes() == b"GGUF"
    server.orders = [{"id": "3", "what": "delete", "name": "mine"}]
    server.program.at_work()
    assert last(server)["trainings"] == []
    assert (server.at / "models" / "mine.gguf").exists()  # people may use it


def test_the_folder_for_a_data_centre(server):
    server.orders = [ORDER]
    server.program.at_work()
    order = {"id": "2", "what": "folder", "name": "mine"}
    (server.at / "ends").write_text("1")
    server.orders = [order]
    server.program.at_work()
    assert last(server)["failed"]["why"] == "It is too small."
    assert last(server)["trainings"][0]["state"] == "complete"  # it is as it was
    (server.at / "ends").write_text("0")
    for why in (None, "There is a model with this name already."):
        server.orders = [order]
        server.program.at_work()
        report = last(server)
        assert report["trainings"][0]["folder"]
        assert (report["failed"] and report["failed"]["why"]) == why
    assert (server.at / "models" / "mine" / "config.json").exists()
    # The training itself doesn't run again meanwhile, and nobody is told that it does.
    for what, state in (("folder", "complete"), ("train", "runs")):
        work = SimpleNamespace(doing={"what": what, "name": "mine"})
        assert server.program.trainings(work)[0]["state"] == state


def test_a_model_is_asked_questions(server):
    """For the comparison with the model in use (src/core/comparison.py)."""
    server.orders = [ORDER]
    server.program.at_work()
    texts = server.at / "state" / "questions.json"
    out = server.at / "training" / "mine" / "out"
    order = {"id": "2", "what": "ask", "name": "mine", "questions": {"a": "May we?"}}
    (server.at / "ends").write_text("1")
    server.orders = [order]
    server.reports.clear()
    server.program.at_work()
    failed = last(server)["failed"]
    assert (failed["what"], failed["why"]) == ("ask", "It is too small.")
    assert not any(r["answers"] for r in server.reports)
    (server.at / "ends").write_text("0")
    server.orders = [order]
    server.reports.clear()
    server.did.clear()
    server.program.at_work()
    assert server.asked()[-1] == f"ask mine {texts}"
    assert (server.at / "read").read_text().endswith('{"a": "May we?"}')
    # They arrive once, and only when the Coordinator has them they are forgotten.
    given = [r["answers"] for r in server.reports if r["answers"]]
    assert given == [{"name": "mine", "answers": {"a": "Yes."}}]
    assert last(server)["failed"] is None and last(server)["asked"] is None
    assert server.did == []  # the model that people use goes on
    for file in (texts, out / "answers.json", texts.with_name("answers.json")):
        assert not file.exists()
    work = SimpleNamespace(doing={"what": "ask", "name": "mine"})
    assert server.program.asked(work) == {"step": 1, "steps": 2}


def test_the_answers_wait_for_the_coordinator(server):
    server.orders = [ORDER]
    server.program.at_work()
    order = {"id": "2", "what": "ask", "name": "mine", "questions": {"a": "May we?"}}
    server.orders = [order]
    server.each = lambda report: setattr(server, "away", 0 if report["answers"] else 2)
    server.program.at_work()
    server.each = lambda report: None
    server.away = 0
    server.program.at_work()
    assert sum(bool(r["answers"]) for r in server.reports) == 1


def test_what_this_server_does_not_know(server):
    server.orders = [{"id": "9", "what": "format"}]
    server.program.at_work()
    (told,) = [r["result"] for r in server.reports if r["result"]]
    assert "Update it first" in told["why"]
