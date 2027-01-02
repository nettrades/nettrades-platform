#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/service-console.py
# PURPOSE:
#   The server's side of the page "Services" (#778). A timer starts it every
#   minute (deploy/systemd/nettrades-service-console.timer). It tells the
#   Coordinator how each of its services is, takes at most one order with it,
#   and starts, stops or restarts the service that the order names.
#
#   WHY THIS WAY. Who can speak to Docker can do everything on the server, so
#   neither the web interface nor the Coordinator has a way to it. This program
#   comes to them, as those for backups and models do. An order names one of
#   three things to do and a service of docker-compose.yaml, and both are looked
#   up here again: nothing of an order becomes a command.
#
#   WHAT CAN'T BE STOPPED. Without one of STAYS nobody could reach the page to
#   start it again. These can only be restarted.
#
#   THE CHECKS OF THE INSTALLATION (#891) are those of verify-deployment.sh,
#   which `nettrades doctor` runs too. They only read. This program runs them
#   every six hours, and when somebody presses "Check now" on the page
#   Diagnosis, and brings what they found with each report.
#
#   THE SUPPORT FILE (#893). When an administrator ordered one on that page, this
#   program makes it with scripts/support-file.py and brings it. Once a minute it
#   also deletes those on the server whose day has come.
#
#   AN INSTALLATION OR A BACKUP goes first: the order is not done, and the page
#   says why.
#
# USAGE:   scripts/service-console.py [--show]
#            --show   print the report, ask nobody and do nothing
#
# Python 3.9 or later.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import argparse
import datetime as dt
import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("HOME", "/"))
STATE = HOME / ".nettrades" / "service-console"
BACKUPS = HOME / ".nettrades" / "backups"
STAYS = {
    "keycloak",
    "langgraph-server",
    "nettrades-ui",
    "openbao",
    "openbao-unseal",
    "postgres",
    "traefik",
    "valkey",
}
DO = {
    "restart": ("restart",),
    "stop": ("stop",),
    # As it is on this server: nothing is downloaded, built or made new, and
    # nothing else is started with it.
    "start": (
        *("up", "--detach", "--no-deps", "--no-build", "--no-recreate"),
        *("--pull", "never"),
    ),
}
ASK_SECONDS = 60
DO_SECONDS = 180
WELL_SECONDS = 120  # until a service has to answer after its start
LOOK_SECONDS = 2
CHECK_EVERY = dt.timedelta(hours=6)
CHECK_SECONDS = 300  # for all of them; usually they take less than one minute
CHECKS_SHOWN = 100  # of those that need somebody


class Failed(Exception):
    """code: what the page explains (WHY in launcher/services-admin.js)."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _run(command, seconds=ASK_SECONDS, given=None):
    done = subprocess.run(
        command, input=given, capture_output=True, text=True, timeout=seconds
    )
    if done.returncode:
        last = done.stderr.strip().splitlines()[-1:] or ["no reason given"]
        raise RuntimeError(f"{command[-1]}: {last[0][:300]}")
    return done.stdout


def compose(*arguments, seconds=ASK_SECONDS, given=None):
    command = ["bash", str(ROOT / "scripts" / "compose.sh"), *arguments]
    return _run(command, seconds, given)


# -----------------------------------------------------------------------------
# How the services are
# -----------------------------------------------------------------------------
def _containers():
    """{service: what Docker knows of its container}"""
    ids = compose("ps", "--all", "--quiet").split()
    found = {}
    for c in json.loads(_run(["docker", "inspect", *ids])) if ids else []:
        labels, state = c["Config"]["Labels"], c["State"]
        if labels.get("com.docker.compose.oneoff") == "True":
            continue
        found[labels["com.docker.compose.service"]] = {
            "state": state["Status"],
            "health": (state.get("Health") or {}).get("Status", ""),
            "code": state["ExitCode"],
            # Since when it runs, or since when it doesn't.
            "since": state["StartedAt" if state["Running"] else "FinishedAt"],
            "restarts": c["RestartCount"],
            "image": c["Config"]["Image"].partition("@")[0],
            # Runs once and ends, such as the changes of the database.
            "once": c["HostConfig"]["RestartPolicy"]["Name"] in ("", "no"),
        }
    return found


def _may(name, has):
    """What can be asked for this service."""
    if has["once"]:
        return []
    if has["state"] not in ("running", "restarting", "paused"):
        return ["start"]
    return ["restart"] if name in STAYS else ["restart", "stop"]


def services():
    """The services of the modules that are on, by name."""
    there = _containers()
    said = []
    for name in sorted(compose("config", "--services").split()):
        has = there.get(name)
        if has is None:
            nothing = {"health": "", "code": 0, "since": None, "restarts": 0}
            has = {"state": "missing", **nothing, "image": "", "once": False}
        said.append({"service": name, **has, "may": _may(name, has)})
    return said


# -----------------------------------------------------------------------------
# What an order asks for
# -----------------------------------------------------------------------------
def _taken(file):
    """Whether another program holds the lock on this file."""
    try:
        with open(file) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass  # there is none
    return False


def _well(name):
    """Waits until the service runs, and answers if it can be asked."""
    end = time.monotonic() + WELL_SECONDS
    while True:
        has = _containers().get(name, {"state": "missing", "health": ""})
        if has["state"] == "running" and has["health"] in ("", "healthy"):
            return
        if time.monotonic() > end:
            raise Failed("not_well")
        time.sleep(LOOK_SECONDS)


def do(order):
    """Does it, and says how it went."""
    what, name = order.get("what"), order.get("service")
    said = {"id": order.get("id"), "what": what, "service": name, "ok": True}
    try:
        has = next((s for s in services() if s["service"] == name), None)
        if has is None:
            raise Failed("unknown")
        if what not in DO or what not in has["may"]:
            raise Failed("not_now")
        if _taken(ROOT / "scripts" / "nettrades-setup.sh"):
            raise Failed("installing")
        if _taken(BACKUPS / ".lock"):
            raise Failed("backup")
        try:
            compose(*DO[what], name, seconds=DO_SECONDS)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            print(f"service-console: {e}", file=sys.stderr)  # for the server's log
            raise Failed("docker") from None
        if what != "stop":
            _well(name)
    except Failed as e:
        said.update(ok=False, code=e.code)
    return {**said, "at": now()}


# -----------------------------------------------------------------------------
# The checks of the installation
# -----------------------------------------------------------------------------
def check():
    """Runs them: {"at", "complete", "passed", "found": [{"outcome", "text",
    "todo"}]}. complete is false when they didn't come to their end."""
    # To the millisecond: by it the Coordinator knows that these are new ones.
    began = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
    done = None
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "results"
        # timeout ends what the script has started, too.
        script = str(ROOT / "scripts" / "verify-deployment.sh")
        command = ["timeout", str(CHECK_SECONDS), "bash", script]
        try:
            done = subprocess.run(
                command,
                env={**os.environ, "RESULTS_TO": str(file)},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=CHECK_SECONDS + 30,
            ).returncode
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"service-console: the checks: {type(e).__name__}", file=sys.stderr)
        text = file.read_text(errors="replace") if file.exists() else ""
    passed, found = 0, []
    for line in text.splitlines():
        outcome, said, todo = (line.split("\t") + ["", ""])[:3]
        if outcome == "pass":
            passed += 1
        else:
            one = {"outcome": outcome, "text": said[:300], "todo": todo[:400]}
            found.append(one)
    # Those that failed first, in case that there are very many.
    found.sort(key=lambda f: {"fail": 0, "unknown": 1}.get(f["outcome"], 2))
    # 0 and 1 are its own answers. Without one line it couldn't even begin.
    complete = done in (0, 1) and bool(text)
    return {
        "at": began,
        "complete": complete,
        "passed": passed,
        "found": found[:CHECKS_SHOWN],
    }


def _due(checks):
    """Whether it is time for them again, also when nobody asked."""
    try:
        made = dt.datetime.fromisoformat(checks["at"])
        # A clock that was put back doesn't stop them.
        age = dt.datetime.now(dt.timezone.utc) - made
        return not dt.timedelta(0) <= age < CHECK_EVERY
    except (KeyError, TypeError, ValueError):
        return True


# -----------------------------------------------------------------------------
# The visit
# -----------------------------------------------------------------------------
def report(result=None, checks=None):
    return {"services": services(), "result": result, "checks": checks}


def ask(said, part="services"):
    """Gives the report to the Coordinator, and returns its answer."""
    program = ("langgraph-server", "python", "server_console.py", part)
    return json.loads(compose("exec", "-T", *program, given=json.dumps(said)))


def _kept(file):
    try:
        return json.loads(file.read_text())
    except (OSError, ValueError):
        return None


def _keep(file, what):
    new = file.with_suffix(".new")
    new.write_text(json.dumps(what))
    new.replace(file)


def visit():
    """Brings the report, and does what the Coordinator orders. True when there
    is something new to bring."""
    # What the last order did, if the Coordinator was away at its end: it may be
    # the one that was restarted. Without this it would give the order again.
    file, checks = STATE / "result.json", STATE / "checks.json"
    there = _kept(checks)
    answer = ask(report(_kept(file), there))
    file.unlink(missing_ok=True)
    if answer.get("order"):
        _keep(file, do(answer["order"]))
        return True  # the checks wait for the next minute
    # Meanwhile much is switched off on purpose, and nothing of it is a fault.
    if _taken(ROOT / "scripts" / "nettrades-setup.sh"):
        return False
    if answer.get("support"):
        ask(_support_file(answer["support"]), "support")
    if not (answer.get("check") or _due(there)):
        return False
    _keep(checks, check())
    return True


def _support_program():
    """scripts/support-file.py (#893)"""
    path = Path(__file__).resolve().with_name("support-file.py")
    spec = importlib.util.spec_from_file_location("support_file", path)
    program = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(program)
    return program


def _support_file(order):
    """What an administrator ordered. text None: it couldn't be made. A part of
    it that can't be read is no reason for that: the file says so itself."""
    text = None
    try:
        text = _support_program().make(order.get("logs") is True)
    except Exception as e:  # the order must have an end, whatever it was
        print(f"service-console: the support file: {type(e).__name__}", file=sys.stderr)
    return {"id": order.get("id"), "text": text}


def _delete_support_files():
    """Those on the server whose day has come."""
    folder = STATE.parent / "support"
    if not folder.exists():
        return
    try:
        _support_program().delete_old(folder)
    except OSError as e:  # the report goes first
        print(f"service-console: old support files: {e.strerror}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="The server's side of the services")
    parser.add_argument("--show", action="store_true", help="print the report only")
    if parser.parse_args().show:
        print(json.dumps(report(), indent=2))
        return 0
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # the last one is still at work
    try:
        _delete_support_files()
        if visit():
            visit()  # the page hears at once how it went
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"service-console: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
