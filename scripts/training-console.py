#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/training-console.py
# PURPOSE:
#   The server's side of the page "Train a model" (#945). A timer starts it every
#   minute (deploy/systemd/nettrades-training-console.timer). It tells the
#   Coordinator whether this server can train a model, which trainings there are
#   and how far they are, takes at most one order with it, and does it:
#
#     install, uninstall   what trains models (scripts/train.py)
#     start                train a model with the examples that come with the order
#     stop                 end what is going on; the last checkpoint stays
#     go_on                go on with a training that was stopped or failed
#     delete               a training, with its examples and its result
#     ask                  ask the result the questions that come with the order;
#                          the next visit brings the answers (src/core/comparison.py)
#     offer                put the result among the models of this server
#     folder               the same as a folder, for NVIDIA Dynamo in a data centre
#
#   WHY THIS WAY. The Coordinator runs in a container and has no way to the
#   server, so this program comes to it, as the one for the models does
#   (model-console.py). An order names a model of deploy/training/catalogue.json
#   and a name for the training: never a command, an address or a place.
#
#   THE WORK is the command that a person would type, `train.py`, and this
#   program stays as long as it runs. After a restart of the server it goes on by
#   itself, from the last checkpoint, TRIES times at most.
#
#   THE SERVER'S OWN MODEL is stopped only when the order says so. Before it is
#   stopped, that is written down, so whatever happens (an error, a restart), the
#   next visit starts it again when nothing is being trained any more.
#
#   What it keeps: ~/.nettrades/training-console (what is going on, the last
#   result), and in the folder of each training order.json, given.jsonl and
#   said.txt.
#
# USAGE:   training-console.py            one visit, and the work it brings
#          training-console.py --show     print the report only
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""The server's side of the page "Train a model"."""

import argparse
import datetime as dt
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import train

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "deploy" / "docker" / "dynamo-data" / "models"
STATE = Path(os.environ.get("HOME", "/")) / ".nettrades" / "training-console"
# The services that hold a model on the graphics card and answer people.
ENGINES = ("llama-cpp", "dynamo")
# As it is on this server: nothing is downloaded, built or made new, and nothing
# else is started with it (as in service-console.py).
START = (
    *("up", "--detach", "--no-deps", "--no-build", "--no-recreate"),
    *("--pull", "never"),
)
NUMBERS = ("epochs", "batch", "rank", "length", "rate")
TRIES = 3  # how often a training is started again after a restart
ASK_SECONDS = 60
DO_SECONDS = 180
VISIT_SECONDS = 10  # between two visits while there is work
ROOM_SECONDS = 60  # until a stopped model has left the graphics card
SHOWN = 100  # trainings in the report


class Failed(Exception):
    """The text says what to do; the page shows it."""


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def kept(file, otherwise=None):
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return otherwise


def keep(file, value):
    """Writes it whole or not at all; None deletes it."""
    if value is None:
        file.unlink(missing_ok=True)
        return
    new = file.with_name(file.name + ".new")
    new.write_text(json.dumps(value), encoding="utf-8")
    new.replace(file)


def compose(*arguments, seconds=ASK_SECONDS, given=None):
    """scripts/compose.sh, which knows the files that count here."""
    done = subprocess.run(
        ["bash", str(ROOT / "scripts" / "compose.sh"), *arguments],
        input=given,
        capture_output=True,
        text=True,
        timeout=seconds,
    )
    if done.returncode:
        last = done.stderr.strip().splitlines()[-1:] or ["no reason given"]
        raise RuntimeError(f"{arguments[0]}: {last[0][:300]}")
    return done.stdout


# -----------------------------------------------------------------------------
# The server's own model
# -----------------------------------------------------------------------------
def answering():
    """The engines that run now."""
    running = compose("ps", "--services", "--status", "running").split()
    return [name for name in ENGINES if name in running]


def make_room():
    """Stops them, and waits until the card is free."""
    stopped = answering()
    if not stopped:
        return
    keep(STATE / "stopped.json", stopped)  # before it happens
    compose("stop", *stopped, seconds=DO_SECONDS)
    end = time.monotonic() + ROOM_SECONDS
    before = -1
    while time.monotonic() < end:
        free = sum(c["free"] for c in train.cards())
        if free == before:
            return
        before = free
        time.sleep(2)


def give_back():
    """Starts again what make_room() has stopped."""
    stopped = kept(STATE / "stopped.json")
    if stopped:
        compose(*START, *stopped, seconds=DO_SECONDS)
        keep(STATE / "stopped.json", None)


# -----------------------------------------------------------------------------
# The work
# -----------------------------------------------------------------------------
class Work:
    """One run of scripts/train.py."""

    def __init__(self, doing):
        self.doing, self.stopped = doing, False
        if doing["what"] == "train":
            self.home = train.folder() / doing["name"]
            command = command_of(doing["name"], kept(self.home / "order.json"))
            said = self.home / "said.txt"
        elif doing["what"] == "folder":
            command, said = ["folder", doing["name"]], STATE / "said.txt"
        elif doing["what"] == "ask":
            command = ["ask", doing["name"], str(STATE / "questions.json")]
            said = STATE / "said.txt"
        else:
            command = ["install" if doing["what"] == "install" else "remove"]
            said = STATE / "said.txt"
        self.errors = said
        with open(said, "wb") as f:
            self.running = subprocess.Popen(
                [sys.executable, str(ROOT / "scripts" / "train.py"), *command],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=f,
            )

    def stop(self):
        """As Ctrl+C: train.py ends its container, and keeps the checkpoint."""
        self.stopped = True
        self.running.send_signal(signal.SIGINT)

    def wait(self, seconds):
        try:
            self.running.wait(seconds)
        except subprocess.TimeoutExpired:
            return False
        return True

    def why(self):
        """The last words of train.py, or nothing when all went well."""
        if not self.running.returncode or self.stopped:
            return ""
        text = self.errors.read_text(encoding="utf-8", errors="replace").strip()
        return text.splitlines()[-1][:600] if text else "It didn't say why."


def command_of(name, order):
    home = train.folder() / name
    command = ["run", name, str(home / "given.jsonl"), "--model", order["model"]]
    for key in NUMBERS:
        if key in order:
            command += [f"--{key}", str(order[key])]
    if order.get("on_processor"):
        command.append("--on-processor")
    return command


def begin(doing):
    """Starts it, and writes down that it goes on."""
    doing = {**doing, "tries": doing.get("tries", 0) + 1}
    keep(STATE / "doing.json", doing)
    if doing.get("stop_model"):
        make_room()
    return Work(doing)


def ended(work):
    """What became of it."""
    why, doing = work.why(), work.doing
    keep(STATE / "doing.json", None)
    if doing["what"] == "train":
        if work.home.exists():
            keep(work.home / "failed.json", {"why": why, "at": now()} if why else None)
            if (work.home / "out" / f"{work.home.name}.gguf").exists():
                (work.home / "given.jsonl").unlink(missing_ok=True)
        return
    if doing["what"] == "folder" and not why and not work.stopped:
        try:
            offer(train.folder() / doing["name"] / "out" / doing["name"])
        except (Failed, train.Refused, OSError) as e:
            why = str(e)
    if doing["what"] == "ask":  # people wrote them: nothing of it stays here
        made = train.folder() / doing["name"] / "out" / "answers.json"
        if not why and not work.stopped:
            answers = {"name": doing["name"], "answers": kept(made)}
            keep(STATE / "answers.json", answers)
        for file in (made, STATE / "questions.json"):
            file.unlink(missing_ok=True)
    keep(STATE / "failed.json", {**doing, "why": why} if why else None)


def next_work():
    """What a restart of the server has interrupted."""
    doing = kept(STATE / "doing.json")
    if not doing:
        return None
    if doing["tries"] >= TRIES:
        keep(STATE / "doing.json", None)
        if doing["what"] == "train":
            why = f"It was interrupted {TRIES} times, so it isn't started again."
            keep(
                train.folder() / doing["name"] / "failed.json",
                {"why": why, "at": now()},
            )
        return None
    return begin(doing)


def training_named(name):
    home = train.folder() / name
    if not train.is_name(name) or not (home / "order.json").exists():
        raise Failed("There is no training with this name.")
    return home


def do(order, work):
    """Does what was ordered. Returns what came of it, and the work it brought."""
    what, name = order["what"], order.get("name")
    result = {"id": order["id"], "what": what, "name": name, "ok": True}
    try:
        if what == "stop":
            if not work:
                raise Failed("Nothing is going on any more.")
            work.stop()
        elif work:
            raise Failed("Something else is going on already.")
        elif what in ("install", "uninstall"):
            work = begin({"what": what})
        elif what == "start":
            home = train.folder() / name
            if not train.is_name(name) or home.exists():
                raise Failed("This name can't be used, or is taken.")
            home.mkdir(mode=0o700)
            (home / "given.jsonl").write_text(order["examples"], encoding="utf-8")
            left = ("id", "what", "name", "examples", "stop_model")
            chosen = {k: v for k, v in order.items() if k not in left}
            number = len(order["examples"].splitlines())
            keep(home / "order.json", {**chosen, "number": number, "at": now()})
            doing = {"what": "train", "name": name}
            work = begin({**doing, "stop_model": order.get("stop_model", False)})
        elif what == "go_on":
            training_named(name)
            doing = {"what": "train", "name": name}
            work = begin({**doing, "stop_model": order.get("stop_model", False)})
        elif what == "delete":
            shutil.rmtree(training_named(name))
        elif what == "ask":
            training_named(name)
            keep(STATE / "questions.json", order["questions"])
            work = begin({"what": "ask", "name": name})
        elif what == "folder":
            training_named(name)
            work = begin({"what": "folder", "name": name})
        elif what == "offer":
            offer(training_named(name) / "out" / f"{name}.gguf")
        else:
            raise Failed("This server doesn't know this order. Update it first.")
    except (Failed, train.Refused) as e:
        result |= {"ok": False, "why": str(e)}
    except Exception as e:  # the type only
        result |= {"ok": False, "why": f"It didn't work ({type(e).__name__})."}
    if not work:  # what didn't begin isn't begun after a restart either
        keep(STATE / "doing.json", None)
    return {**result, "at": now()}, work


def offer(made):
    """The file, or the folder, appears among the models, complete or not at all.
    A folder is moved: it is as large as the whole model, and nothing else uses it."""
    there, new = MODELS / made.name, MODELS / f"{made.name}.new"
    if there.exists():
        raise Failed("There is a model with this name already.")
    if made.is_dir():
        shutil.rmtree(new, ignore_errors=True)  # of a copy that was interrupted
        shutil.move(made, new)
    else:
        size = made.stat().st_size / train.GB
        train.needs_disk(MODELS, size + 5, "The model, with room for the databases,")
        shutil.copyfile(made, new)
    new.replace(there)


# -----------------------------------------------------------------------------
# The report
# -----------------------------------------------------------------------------
def phase(home):
    """What a training does at the moment."""
    if (home / "trained").exists():
        return "finishes"
    return "trains" if (home / "out" / "progress.json").exists() else "prepares"


def trainings(work):
    found = []
    for noted in train.folder().glob("*/order.json"):
        home, order = noted.parent, kept(noted, {})
        name, failed = home.name, kept(home / "failed.json")
        result = home / "out" / f"{name}.gguf"
        doing = work.doing if work is not None else {}
        runs = (doing.get("what"), doing.get("name")) == ("train", name)
        complete = result.exists()
        state = "runs" if runs else "complete" if complete else "stopped"
        if failed and state == "stopped":
            state = "failed"
        found.append(
            {
                "name": name,
                "model": order.get("model"),
                "examples": order.get("number"),
                "at": order.get("at"),
                "state": state,
                "phase": phase(home) if runs else None,
                "progress": kept(home / "out" / "progress.json"),
                "why": failed["why"] if state == "failed" else "",
                "bytes": result.stat().st_size if complete else 0,
                "offered": (MODELS / result.name).exists(),
                "folder": (MODELS / name).is_dir(),
            }
        )
    return sorted(found, key=lambda t: t["at"] or "", reverse=True)[:SHOWN]


def asked(work):
    """How many questions a model has answered: {"step", "steps"}."""
    if not work or work.doing["what"] != "ask":
        return None
    return kept(train.folder() / work.doing["name"] / "out" / "asked.json")


def _refusal(look, *about):
    """What train.py says against it, or nothing."""
    try:
        look(*about)
    except train.Refused as e:
        return str(e)
    return ""


def report(work=None, result=None):
    installed = not _refusal(train.right_computer) and train.installed()
    place, offered = train.folder(), ("id", "name", "licence", "card_gb", "memory_gb")
    room = train.DOWNLOAD_GB + train.DISK_GB
    why_not = _refusal(train.right_computer)
    if not installed and not why_not:
        why_not = _refusal(train.needs_disk, place, room, "What trains models")
    return {
        "installed": installed,
        "why_not": why_not,
        "download_gb": train.DOWNLOAD_GB,
        "kept_gb": train.KEPT_GB,
        "driver": train.DRIVER,
        "cards": [
            {k: c[k] for k in ("name", "total", "free", "driver")}
            for c in train.cards()
        ],
        "memory_gb": round(train.memory_gb(), 1),
        "free_bytes": shutil.disk_usage(place).free,
        # Which of them could make room, and which did.
        "answering": answering(),
        "stopped": kept(STATE / "stopped.json", []),
        "models": [
            {
                **{k: m[k] for k in offered},
                "bytes": sum(f["bytes"] for f in m["files"]),
                "here": all(
                    (place / "models" / m["id"] / f["file"]).exists()
                    for f in m["files"]
                ),
            }
            for m in train.catalogue()["models"]
        ],
        "trainings": trainings(work),
        "work": work and {k: work.doing.get(k) for k in ("what", "name")},
        "asked": asked(work),
        "failed": kept(STATE / "failed.json"),
        "result": result,
    }


def visit(work):
    """One visit to the Coordinator. Returns the work, and whether it ordered."""
    # What the last order did, if the Coordinator was away at its end. Else it
    # would give the same order again.
    said = report(work, kept(STATE / "result.json"))
    said = json.dumps({**said, "answers": kept(STATE / "answers.json")})
    program = ("langgraph-server", "python", "server_console.py", "training")
    order = json.loads(compose("exec", "-T", *program, given=said)).get("order")
    keep(STATE / "result.json", None)
    keep(STATE / "answers.json", None)
    if not order:
        return work, False
    result, work = do(order, work)
    keep(STATE / "result.json", result)
    return work, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true", help="print the report only")
    if parser.parse_args().show:
        print(json.dumps(report(), indent=2))
        return 0
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    with open(STATE / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0  # the last one is still at work
        return at_work()


def at_work():
    """Visits the Coordinator as long as there is something to do."""
    work, silent = None, None
    try:
        work = next_work()
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"training-console: {e}", file=sys.stderr)
    while True:
        try:
            work, again = visit(work)
            silent = None
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
            silent, again = e, False  # a training goes on without the Coordinator
        if work:
            if work.wait(1 if again else VISIT_SECONDS):
                ended(work)
                work, again = None, True  # and tell what became of it
        if not work:
            try:
                give_back()
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                silent = e  # the next visit tries again
                break
            if not again:
                break
    if silent:
        print(f"training-console: {silent}", file=sys.stderr)
    return 1 if silent else 0


if __name__ == "__main__":
    sys.exit(main())
