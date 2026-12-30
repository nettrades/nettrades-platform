#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/modules.py
# =============================================================================
# PURPOSE:
#   The optional parts of a Coordinator (#589): which there are, which are on,
#   and turning one on or off. `nettrades modules` runs it, and so do the
#   installer and the Launcher's Deploy tab.
#
#       modules.py list [--json]     the modules, and what each one is for
#       modules.py add NAME...       turn them on
#       modules.py remove NAME...    turn them off; their data stays
#       modules.py profiles          the names that are on, for Docker Compose
#       modules.py choose LIST       write a choice into .env, start nothing
#       modules.py services          the services of those that are on
#       modules.py tidy              stop services of those that are off
#       modules.py is-on NAME        exit code 0 when it is on
#       modules.py known LIST        exit code 0 when there are such modules
#       modules.py fetch NAME        get the model files of a module, if it has some
#       modules.py catalogue         the setups and the modules, as JSON
#       modules.py overview          what is installed here, as JSON, for the
#                                    Launcher's Deploy tab: the address, whether
#                                    it runs, and the modules. No secrets.
#
#   What there is stands in deploy/docker/catalogue.json. A module is a
#   profile of Docker Compose, and the profiles that are on stand in .env as
#   COMPOSE_PROFILES. So every `docker compose` command, by a script or by
#   hand, sees the same choice. An .env without that line has the modules
#   that are on at first.
#
#   Adding starts the module's services and waits until they work. Only then
#   the rest of the platform uses them. If they don't start, everything goes
#   back to how it was. Doing the same twice changes nothing.
#
# ENVIRONMENT:
#   NETTRADES_COMPOSE_DIR   the deploy/docker folder with .env (compose.sh)
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""The optional parts of a Coordinator: list them, turn them on and off."""

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "deploy" / "docker"
# The services that read which modules are on (NETTRADES_MODULES).
READERS = ("langgraph-server", "nettrades-ui")
# A model has to be loaded, and the scanner gets its signatures first.
START_SECONDS = 900
RESTART_SECONDS = 300
# Without one of these nobody can use the Coordinator.
ALWAYS = ("traefik", "postgres", "langgraph-server", "nettrades-ui", "keycloak")
GB = 1024**3


class Refused(Exception):
    """Nothing was changed; the text says why."""


def folder():
    return Path(os.environ.get("NETTRADES_COMPOSE_DIR") or FILES)


def catalogue():
    return json.loads((FILES / "catalogue.json").read_text(encoding="utf-8"))


def modules():
    return {m["id"]: m for m in catalogue()["modules"]}


# ── .env ────────────────────────────────────────────────────────────────────
def read_env(key):
    """The value of a line of .env, or None without such a line."""
    try:
        text = (folder() / ".env").read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    found = re.findall(rf"^{key}=(.*)$", text, re.M)
    return found[-1].strip().strip("\"'") if found else None


def write_env(changes):
    """Change these lines of .env and nothing else, in one step. A new file
    takes its place, with the same owner and rights, so nobody can read half
    of one."""
    path = folder() / ".env"
    text = path.read_text(encoding="utf-8")
    for key, value in changes.items():
        line = f"{key}={value}"
        text, n = re.subn(rf"^{key}=.*$", lambda _: line, text, flags=re.M)
        if not n:
            text = text.rstrip("\n") + f"\n{line}\n"
    state = path.stat()
    handle, new = tempfile.mkstemp(dir=path.parent, prefix=".env.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(new, state.st_mode & 0o777)
        if (state.st_uid, state.st_gid) != (os.geteuid(), os.getegid()):
            os.chown(new, state.st_uid, state.st_gid)
        os.replace(new, path)
    except BaseException:
        Path(new).unlink(missing_ok=True)
        raise


def installed():
    return (folder() / ".env").is_file()


def at_first():
    return [name for name, m in modules().items() if m["default"]]


def on():
    """The modules that are on, in the order of the catalogue."""
    value = read_env("COMPOSE_PROFILES")
    if value is None:
        return at_first() if installed() else []
    names = {name.strip() for name in value.split(",")}
    return [name for name in modules() if name in names]


def others():
    """Profiles in .env that are no modules, such as dynamo. They stay."""
    value = read_env("COMPOSE_PROFILES") or ""
    names = [name.strip() for name in value.split(",")]
    return [name for name in names if name and name not in modules()]


def split(text):
    return [name.strip() for name in text.split(",") if name.strip()]


def known(names):
    there = modules()
    planned = {p["id"]: p for p in catalogue()["planned"]}
    for name in names:
        if name in planned:
            raise Refused(f"{planned[name]['name']} is planned and not here yet.")
        if name not in there:
            raise Refused(
                f"There is no module {name!r}. There are: {', '.join(there)}."
            )
    return [name for name in there if name in names]


def record(names):
    """Write these modules, with their settings, into .env."""
    changes = {"COMPOSE_PROFILES": ",".join([*names, *others()])}
    for name, module in modules().items():
        for key, value in module.get("settings", {}).items():
            # An administrator's own value, such as a scanner elsewhere, stays.
            if name in names:
                if not read_env(key):
                    changes[key] = value
            elif read_env(key) == value:
                changes[key] = ""
    write_env(changes)


# ── Docker ──────────────────────────────────────────────────────────────────
def compose(*arguments, quiet=False):
    """scripts/compose.sh, which knows the files that count here."""
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / "compose.sh"), *arguments],
        text=True,
        stdout=subprocess.PIPE if quiet else sys.stderr,
        stderr=subprocess.PIPE if quiet else None,
    )


def services():
    """{service: state} of the containers, or None when Docker doesn't say."""
    done = compose("--profile", "*", "ps", "--all", "--format", "json", quiet=True)
    if done.returncode:
        return None
    text = done.stdout.strip()
    # One object on each line, or one list, by the version of Compose.
    rows = (
        json.loads(text)
        if text.startswith("[")
        else [json.loads(line) for line in text.splitlines() if line.startswith("{")]
    )
    return {
        r["Service"]: "unhealthy" if r.get("Health") == "unhealthy" else r["State"]
        for r in rows
    }


def state_of(module, is_on, running):
    if not is_on:
        return "off"
    if running is None:
        return "unknown"
    states = [running.get(s) for s in module["services"]]
    if all(s == "running" for s in states):
        return "running"
    return "stopped"


def memory_gb():
    text = Path("/proc/meminfo").read_text()
    return int(re.search(r"^MemAvailable:\s+(\d+)", text, re.M)[1]) * 1024 / GB


def disk_gb():
    root = subprocess.run(
        ["docker", "info", "--format", "{{.DockerRootDir}}"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    there = root if root and Path(root).is_dir() else folder()
    return shutil.disk_usage(there).free / GB


def missing(names):
    """What this computer lacks for these modules, in words."""
    needs = [modules()[n]["needs"] for n in names]
    lacks = []
    for key, what, free in (
        ("memory_gb", "memory", memory_gb),
        ("disk_gb", "disk space", disk_gb),
    ):
        wanted = sum(n.get(key, 0) for n in needs)
        if wanted and (there := free()) < wanted:
            lacks.append(f"{wanted} GB of {what} (free: {there:.1f} GB)")
    return lacks


# ── The speech model ────────────────────────────────────────────────────────
def speech_models():
    """The models that the speech service can use; the first is there at first."""
    text = (FILES / "speech-models.json").read_text(encoding="utf-8")
    return {m["id"]: m for m in json.loads(text)}


def speech_settings(model):
    """The lines of .env that choose this model. Each has a folder of its own."""
    return {
        "ASR_MODEL_FILE": f"{model['id']}/{model['model']['filename']}",
        "ASR_PROJECTOR_FILE": f"{model['id']}/{model['projector']['filename']}",
    }


def speech_now():
    """These lines as they are, with the values of docker-compose.yaml for the
    ones that are empty."""
    first = speech_settings(next(iter(speech_models().values())))
    return {key: read_env(key) or value for key, value in first.items()}


def speech_model():
    """The model that is chosen, or None when .env names files of one's own."""
    now = speech_now()
    chosen = (m for m in speech_models().values() if speech_settings(m) == now)
    return next(chosen, None)


# ── The commands ────────────────────────────────────────────────────────────
def fetch_model(name):
    """The model files of a module, where it has some."""
    models = folder() / "dynamo-data"
    speech = speech_model() if name == "speech" else None
    if name == "speech" and speech is None:
        return  # files of one's own: whoever chose them brings them
    wanted = {
        "models": (read_env("MODEL_NAME") or "qwen3.5-2b", models / "models"),
        "documents": ("embeddinggemma-2", models / "embedder"),
        "speech": (speech and speech["id"], models / "models"),
    }
    if name not in wanted:
        return
    model, place = wanted[name]
    place.mkdir(parents=True, exist_ok=True)
    script = ROOT / "scripts" / "download-model.sh"
    command = ["bash", str(script), "--model", model, "--format", "gguf"]
    done = subprocess.run([*command, "--dir", str(place)], stdout=sys.stderr)
    if done.returncode:
        raise Refused(f"The model {model} couldn't be downloaded. Nothing was changed.")


def add(names, anyway=False):
    before = on()
    new = [name for name in known(names) if name not in before]
    lacks = missing(new)
    if lacks and not anyway:
        raise Refused(
            f"This computer is too small: it needs {' and '.join(lacks)}."
            " With --anyway it is tried all the same."
        )
    for name in new:
        fetch_model(name)
    there = modules()
    wanted = [name for name in there if name in before or name in new]
    # Also what is on already: whoever adds a module again repairs it.
    starting = [s for name in known(names) for s in there[name]["services"]]
    profiles = [f"--profile={name}" for name in wanted]
    up = ["up", "--detach", "--wait", f"--wait-timeout={START_SECONDS}"]
    why = "It didn't start; the messages above say why."
    try:
        works = compose(*profiles, *up, *starting).returncode == 0
    except KeyboardInterrupt:
        works, why = False, "Stopped."
    if not works:
        off = [s for name in new for s in there[name]["services"]]
        if off:
            compose("--profile", "*", "rm", "--stop", "--force", *off)
        raise Refused(f"{why} It is off again.")
    record(wanted)
    use()
    return new


def remove(names):
    names = known(names)
    record([name for name in on() if name not in names])
    # First nobody uses them any more, then they stop.
    use()
    stop = [s for name in names for s in modules()[name]["services"]]
    if compose("--profile", "*", "rm", "--stop", "--force", *stop).returncode:
        raise Refused("Not everything could be stopped; the messages above say why.")


def tidy():
    """After a new choice for an installation that is there already."""
    there, active, running = modules(), on(), services() or {}
    off = [s for n in there if n not in active for s in there[n]["services"]]
    if stop := [s for s in off if s in running]:
        compose("--profile", "*", "rm", "--stop", "--force", *stop)


def use():
    """The services that read the choice start again if it has changed. It is
    done when they answer, so that whatever comes next finds them there."""
    wait = ("--wait", f"--wait-timeout={RESTART_SECONDS}")
    if compose("up", "--detach", *wait, "--no-deps", *READERS).returncode:
        raise Refused(
            "The platform didn't take over the change; the messages above say why."
        )


def listing():
    there, active = modules(), on()
    running = services() if active else {}
    return [
        {**m, "on": n in active, "state": state_of(m, n in active, running)}
        for n, m in there.items()
    ]


def overview():
    running = services() if installed() else {}
    if running is None:
        state = "unknown"
    elif not any(name in running for name in ALWAYS):
        state = "none"
    elif all(running.get(name) == "running" for name in ALWAYS):
        state = "running"
    else:
        state = "stopped"
    return {
        "address": read_env("DOMAIN") or "",
        "state": state,
        "modules": listing(),
    }


def show(rows):
    if not installed():
        print("There is no Coordinator here. With one, you can choose from:\n")
    words = {
        "off": "off",
        "running": "on",
        "stopped": "on, but it doesn't run",
        "unknown": "on (Docker doesn't answer)",
    }
    for row in rows:
        print(f"{row['id']:<12}{words[row['state']]:<24}{row['name']}")
        print(f"{'':<12}{row['summary'] if row['on'] else row['without']}")
    print(
        "\nTurn one on or off: nettrades modules add NAME, nettrades modules remove NAME"
    )


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="nettrades modules", description=__doc__)
    commands = parser.add_subparsers(dest="command")
    listed = commands.add_parser("list", help="the modules (without a command, too)")
    listed.add_argument("--json", action="store_true")
    adding = commands.add_parser("add", help="turn modules on")
    adding.add_argument("names", nargs="+", metavar="NAME")
    adding.add_argument("--anyway", action="store_true", help="also when it is tight")
    removing = commands.add_parser("remove", help="turn modules off; the data stays")
    removing.add_argument("names", nargs="+", metavar="NAME")
    commands.add_parser("profiles", help="the names that are on")
    commands.add_parser("services", help="the services of those that are on")
    choosing = commands.add_parser("choose", help="write a choice, start nothing")
    choosing.add_argument("list", metavar="NAME,NAME")
    commands.add_parser("tidy", help="stop services of modules that are off")
    asking = commands.add_parser("is-on", help="exit code 0 when it is on")
    asking.add_argument("names", nargs=1, metavar="NAME")
    checking = commands.add_parser("known", help="whether there are such modules")
    checking.add_argument("list", metavar="NAME,NAME")
    fetching = commands.add_parser("fetch", help="get the model files of a module")
    fetching.add_argument("names", nargs=1, metavar="NAME")
    commands.add_parser("catalogue", help="the setups and the modules, as JSON")
    commands.add_parser("overview", help="what is installed here, as JSON")
    given = sys.argv[1:] if arguments is None else arguments
    if not given or given == ["--json"]:
        given = ["list", *given]
    options = parser.parse_args(given)

    try:
        if options.command == "list":
            rows = listing()
            print(json.dumps(rows)) if options.json else show(rows)
        elif options.command == "catalogue":
            print(json.dumps(catalogue()))
        elif options.command == "overview":
            print(json.dumps(overview()))
        elif options.command == "profiles":
            print(",".join([*on(), *others()]))
        elif options.command == "known":
            known(split(options.list))
        elif options.command == "fetch":
            fetch_model(known(options.names)[0])
        elif options.command == "services":
            print(" ".join(s for n in on() for s in modules()[n]["services"]))
        elif options.command == "is-on":
            return 0 if known(options.names)[0] in on() else 1
        else:
            known(getattr(options, "names", []))
            if not installed():
                raise Refused("There is no Coordinator here. Install one first.")
            with open(folder() / ".modules.lock", "w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise Refused("Another change is under way. Try again later.")
                if options.command == "choose":
                    names = split(options.list)
                    chosen = known([n for n in names if n not in others()])
                    record(chosen)
                elif options.command == "tidy":
                    tidy()
                elif options.command == "add":
                    new = add(options.names, options.anyway)
                    print(
                        f"On: {', '.join(options.names)}"
                        if new
                        else "It is on and runs."
                    )
                else:
                    remove(options.names)
                    print(f"Off: {', '.join(options.names)}. The data is kept.")
    except Refused as problem:
        print(problem, file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # Ctrl+C
        print("Stopped. The same command again finishes it.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
