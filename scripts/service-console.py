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
import json
import os
import subprocess
import sys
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
# The visit
# -----------------------------------------------------------------------------
def report(result=None):
    return {"services": services(), "result": result}


def ask(said):
    """Gives the report to the Coordinator, and returns its answer."""
    program = ("langgraph-server", "python", "server_console.py", "services")
    return json.loads(compose("exec", "-T", *program, given=json.dumps(said)))


def _kept(file):
    try:
        return json.loads(file.read_text())
    except (OSError, ValueError):
        return None


def visit():
    """Brings the report, and does what the Coordinator orders."""
    # What the last order did, if the Coordinator was away at its end: it may be
    # the one that was restarted. Without this it would give the order again.
    file = STATE / "result.json"
    order = ask(report(_kept(file))).get("order")
    file.unlink(missing_ok=True)
    if not order:
        return False
    new = file.with_suffix(".new")
    new.write_text(json.dumps(do(order)))
    new.replace(file)
    return True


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
        if visit():
            visit()  # the page hears at once how it went
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"service-console: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
