#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/support-file.py
# PURPOSE:
#   Makes one file with what somebody needs to help with this installation
#   (#893). `nettrades support-file` runs it. It shows the file first, and the
#   person decides whether to save it and whether to give it to anybody.
#   NETTRADES sends it nowhere: this program speaks to Docker on this server and
#   to nothing else.
#
#   IT WORKS WHEN THE COORDINATOR DOESN'T. Each part is asked for by itself. One
#   that doesn't answer is named as missing, and the others are still there.
#
#   ONLY WHAT IS ALLOWED GOES IN. Every part takes the fields that are named
#   here, so something new is left out until somebody decides. That leaves two
#   places with free text, and neither goes in as it is:
#
#     - the results of verify-deployment.sh. Of these only the words stay that
#       stand in the script itself, or that name a service. Anything else, such
#       as an address, becomes "…";
#     - the logs. A log can repeat what a person wrote, and nothing can tell
#       such a sentence from another one. So no message goes in. Of each line
#       that reports a fault there are the time, the level, the part of the
#       program, the kind of the error and the status code, and how often it came.
#
#   At the end known forms of credentials and addresses are taken out of the
#   whole file as well. None of this can be switched off.
#
#   FROM THE PAGE DIAGNOSIS. An administrator can order one there. Then
#   scripts/service-console.py calls make() and brings the text to the
#   Coordinator (src/core/support_files.py), and nothing is saved here.
#
#   HOW LONG IT STAYS. The day on which it is deleted is in its name, and
#   scripts/service-console.py, which comes every minute, deletes it then.
#
# USAGE:   scripts/support-file.py [--logs] [--days N] [--yes | --show]
#            --logs    also the faults in the logs of the last 24 hours
#            --days N  delete the file after N days (1 to 365, otherwise 14)
#            --yes     save it without a question
#            --show    only show it
#
# Python 3.9 or later.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import argparse
import datetime as dt
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = Path(os.environ.get("HOME", "/")) / ".nettrades" / "support"
DAYS = 14
MOST_BYTES = 500_000
LOG_SINCE = "24h"
LOG_LINES = 5000  # of each service
LOG_BYTES = 5_000_000  # of each service
LOG_SHOWN = 30  # kinds of faults of each service
LOOK_SECONDS = 60
NAME = re.compile(r"support-[0-9T-]+-until-(\d{4}-\d\d-\d\d)\.txt")


def _service_console():
    """scripts/service-console.py: it knows the services and runs the checks."""
    path = ROOT / "scripts" / "service-console.py"
    spec = importlib.util.spec_from_file_location("service_console", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ask(*command, seconds=LOOK_SECONDS):
    done = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=seconds,
    )
    if done.returncode:
        raise RuntimeError(f"{command[0]} ended with {done.returncode}")
    return done.stdout


def _compose(*arguments):
    return _ask("bash", str(ROOT / "scripts" / "compose.sh"), *arguments)


# -----------------------------------------------------------------------------
# What may go in
# -----------------------------------------------------------------------------
# A name, a version, a time or a number, and never a sentence.
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,119}")


def _plain(value):
    """A short value of a known field; "…" when it isn't one."""
    if value is None or isinstance(value, (bool, int, float)):
        return "-" if value is None else str(value)
    return value if isinstance(value, str) and WORD.fullmatch(value) else "…"


def _formed(form, value):
    """The value, when it has exactly this form; "…" otherwise."""
    return value if re.fullmatch(form, value) else "…"


def _only_ours(text, known):
    """The text with the words that are in known, and numbers. What stands
    between single words that go is one "…"."""
    kept = [
        word if word.strip(".,:;()'\"").lower() in known or word.isdigit() else "…"
        for word in text.split()
    ]
    return re.sub(r"…( …)+", "…", " ".join(kept))


def _words(text):
    return {w.strip(".,:;()'\"").lower() for w in re.split(r"[\s\"'$]+", text)}


# What is taken out of the finished file, whatever brought it there.
OUT = [
    re.compile(r"-----BEGIN [^-]+-----.*?(-----END [^-]+-----|\Z)", re.S),
    re.compile(r"[\w.+%-]+@[\w-]+(\.[\w-]+)+"),  # e-mail address
    re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/@]+@\S+", re.I),  # address with a password
    re.compile(r"\bey[\w-]{8,}\.[\w-]+\.[\w-]*"),  # a signed token
    re.compile(r"\b(?:Bearer|Basic)\s+[\w.+/=~-]{8,}", re.I),
    re.compile(
        r"\b[\w-]*(?:password|passwd|secret|token|api[_-]?key)[\w-]*\s*[=:]\s*\S+", re.I
    ),
    re.compile(r"\b(?:sk|pk|ntk|ghp|gho|hvs|s)[-_.][A-Za-z0-9_-]{16,}"),
    # Long and with letters and digits: no word, and no version.
    re.compile(r"\b(?=[\w+/-]*\d)(?=[\w+/-]*[A-Za-z])[A-Za-z0-9+/_]{24,}={0,2}"),
    # An address of a computer, and not a version such as 6.18.5.1-generic.
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?![\w.-])"),
]


def clean(text):
    for form in OUT:
        text = form.sub("[taken out]", text)
    return text


# -----------------------------------------------------------------------------
# The parts. Each returns its lines.
# -----------------------------------------------------------------------------
def _version():
    file = ROOT / "VERSION"
    if file.exists():
        return file.read_text(encoding="utf-8").strip()
    return _ask("git", "-C", str(ROOT), "describe", "--tags", "--always").strip()


def _system(file="/etc/os-release"):
    there = {}
    for line in Path(file).read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        there[name] = value.strip("\"'")
    # Two single words, and not the one that a person may have made longer.
    return f"{_plain(there.get('ID'))} {_plain(there.get('VERSION_ID'))}"


def _memory():
    pages, size = os.sysconf("SC_PHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
    return f"{pages * size / 2**30:.0f} GiB"


def server():
    disk = shutil.disk_usage(ROOT)
    docker = ("docker", "version", "-f", "{{.Server.Version}}")
    compose = ("docker", "compose", "version", "--short")
    facts = [
        ("NETTRADES", lambda: _plain(_version())),
        ("System", _system),
        ("Kernel", lambda: _plain(platform.release())),
        ("Processor", lambda: f"{platform.machine()} {os.cpu_count()} threads"),
        ("Memory", _memory),
        (
            "Free space",
            lambda: f"{disk.free / 2**30:.0f} of {disk.total / 2**30:.0f} GiB",
        ),
        ("Docker", lambda: _plain(_ask(*docker).strip())),
        ("Compose", lambda: _plain(_ask(*compose).strip())),
    ]
    lines = []
    for name, look in facts:
        try:
            lines.append(f"{name}: {look().strip()}")
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            lines.append(f"{name}: not known")
    return lines + _cards()


def _cards():
    """NVIDIA's graphics cards; none is no fault."""
    what = "--query-gpu=name,driver_version,memory.total,memory.free"
    try:
        said = _ask("nvidia-smi", what, "--format=csv,noheader")
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return ["Graphics card: none that nvidia-smi knows"]
    forms = (
        r"(NVIDIA|Tesla|Quadro|GeForce) [\w /-]{1,40}",
        r"[\d.]+",
        *[r"\d+ MiB"] * 2,
    )
    return [
        "Graphics card: "
        + " | ".join(_formed(f, x.strip()) for f, x in zip(forms, line.split(",")))
        for line in said.splitlines()
    ]


def services(console):
    lines = []
    for s in console.services():
        parts = [s["state"], s["health"]]
        if s["code"]:
            parts.append(f"code-{s['code']}")
        if s["restarts"]:
            parts.append(f"restarts-{s['restarts']}")
        parts += [s["image"], (s["since"] or "")[:19]]
        said = " | ".join(_plain(p) for p in parts if p)
        lines.append(f"{_plain(s['service'])}: {said}")
    return lines


def checks(console):
    """What the checks of the installation found."""
    found = console.check()
    known = set()
    for name in ("verify-deployment.sh", "lib/doctor-hints.sh"):
        known |= _words((ROOT / "scripts" / name).read_text(encoding="utf-8"))
    compose = ROOT / "deploy" / "docker" / "docker-compose.yaml"
    known |= set(re.findall(r"^  ([a-z0-9-]+):", compose.read_text(), re.M))
    known |= {"…", "-", ""}
    lines = [f"{found['passed']} passed"]
    if not found["complete"]:
        lines.append("They didn't come to their end.")
    for one in found["found"]:
        lines.append(f"{_plain(one['outcome'])}: {_only_ours(one['text'], known)}")
    return lines


def coordinator():
    """What src/core/support_facts.py says."""
    program = ("exec", "-T", "langgraph-server", "python", "support_facts.py")
    said = json.loads(_compose(*program))
    lines = [f"{_plain(k)}: {_plain(v)}" for k, v in said["versions"].items()]
    for c in said["checks"]:
        because = f" | because of {_plain(c['because'])}" if c["because"] else ""
        at = _plain(c["at"][:19])
        lines.append(f"{_plain(c['id'])}: {_plain(c['outcome'])}{because} | {at}")
    for m in said["migrations"]:
        lines.append(f"migration {_plain(m['version'])}: {_plain(m['at'][:19])}")
    return lines


LEVELS = {
    **dict.fromkeys(("warn", "warning", "wrn"), "warning"),
    **dict.fromkeys(("error", "err", "eror"), "error"),
    **dict.fromkeys(("fatal", "critical", "panic", "crit", "ftl"), "fatal"),
}
# As the services write it: " - ERROR - ", "WARN  [", "ERROR: ", "level=warn",
# '"level":"error"', "[WARN]", " ERR ".
LEVEL = re.compile(
    r"(?:level\"?[=:]\"?|(?:^|[\s\[])(?=[A-Z]{3}))(" + "|".join(LEVELS) + r")\b", re.I
)
TIME = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?")
# The kind of an error, where a program writes it: at the start of a line, or
# as the cause of another.
KIND = re.compile(
    r"(?:^|Caused by: |: )(?:[a-z_][\w]*\.)*([A-Z][A-Za-z]{1,60}(?:Error|Exception))(?=[:\s]|$)"
)
JAVA = re.compile(r"\[((?:org|io)\.(?:keycloak|quarkus|infinispan|hibernate)[\w.]*)\]")
FILE = re.compile(r"\b([a-z_][a-z0-9_]*)\.py\b|(?<= - )([a-z_][a-z0-9_.]*)(?= - )")
STATUS = re.compile(r"HTTP/[\d.]+\" (5\d\d)\b")


def _ours():
    """The names of our own modules, so that a log can name one of them."""
    return {p.stem for p in (ROOT / "src").rglob("*.py")}


def faults(text, modules):
    """[(how often, line)] for the faults in a log, the most frequent first.
    No word of a message is in it."""
    found = {}
    for line in text.splitlines():
        line = line[:2000]
        level, kind = LEVEL.search(line), KIND.search(line)
        status, java = STATUS.search(line), JAVA.search(line)
        if not (level or kind or status):
            continue
        part = java[1] if java else ""
        for a, b in FILE.findall(line):
            if not part and (a or b).split(".")[0] in modules:
                part = (a or b).split(".")[0]
        what = (
            LEVELS[level[1].lower()] if level else "error",
            part,
            kind[1] if kind else "",
            status[1] if status else "",
        )
        at = TIME.search(line)
        count, first, last = found.get(what, (0, "", ""))
        last = at[0] if at else last
        found[what] = (count + 1, first or last, last)
    lines = []
    for what, (count, first, last) in found.items():
        when = f"from {first} to {last}" if first else "time not known"
        lines.append((count, f"{count}x {' | '.join(w for w in what if w)} | {when}"))
    return sorted(lines, key=lambda x: -x[0])


def logs(names):
    """The faults in the logs of the last day, service by service."""
    modules, lines = _ours(), []
    for name in names:
        how = ("--no-color", "--no-log-prefix", "--since", LOG_SINCE)
        try:
            text = _compose("logs", *how, "--tail", str(LOG_LINES), name)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            lines.append(f"{name}: its log can't be read")
            continue
        found = faults(text[-LOG_BYTES:], modules)
        if found:
            lines.append(f"{name}:")
            lines += [f"  {line}" for _, line in found[:LOG_SHOWN]]
            if len(found) > LOG_SHOWN:
                lines.append(f"  and {len(found) - LOG_SHOWN} more kinds")
    return lines or ["No faults in them."]


# -----------------------------------------------------------------------------
# The file
# -----------------------------------------------------------------------------
def make(with_logs):
    """The whole file."""
    console = _service_console()
    running = []

    def the_services():
        lines = services(console)
        running.extend(line.partition(":")[0] for line in lines)
        return lines

    parts = [
        ("The server", server),
        ("The services", the_services),
        ("The checks of the installation", lambda: checks(console)),
        ("The Coordinator", coordinator),
    ]
    if with_logs:
        parts.append(("Faults in the logs of 24 hours", lambda: logs(running)))
    missing, body = [], []
    for title, look in parts:
        body += ["", title, "-" * len(title)]
        try:
            body += look()
        except Exception as e:  # one part that fails doesn't stop the others
            missing.append(title)
            body.append(f"Missing: it couldn't be read ({type(e).__name__}).")
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    bad = sum(line.startswith("fail") for line in body)
    head = [
        "NETTRADES support file",
        "======================",
        f"Made: {now}",
        f"Missing: {', '.join(missing) if missing else 'nothing'}",
        f"Checks of the installation that failed: {bad}",
        "In it: versions, states and results of checks. Words that could come from"
        " a person are left out (…).",
        "" if with_logs else "The logs were not chosen (--logs).",
    ]
    text = clean("\n".join(x for x in head if x) + "\n" + "\n".join(body) + "\n")
    raw = text.encode()
    if len(raw) > MOST_BYTES:
        cut = raw[:MOST_BYTES].decode(errors="ignore").rpartition("\n")[0]
        text = f"{cut}\nThe rest was too long and is left out.\n"
    return text


def save(text, days):
    """Writes it for this account only, and returns where."""
    FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = dt.datetime.now()
    until = now.date() + dt.timedelta(days=days)
    file = FOLDER / f"support-{now:%Y-%m-%dT%H-%M-%S}-until-{until}.txt"
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(text)
    return file


def delete_old(folder=None, today=None):
    """Deletes the files whose day has come. Nothing else in the folder."""
    today = today or dt.date.today()
    for file in (folder or FOLDER).glob("support-*.txt"):
        name = NAME.fullmatch(file.name)
        if name and name[1] <= today.isoformat():
            file.unlink(missing_ok=True)


def _days(text):
    days = int(text)
    if not 1 <= days <= 365:
        raise ValueError
    return days


def main():
    parser = argparse.ArgumentParser(
        prog="nettrades support-file",
        description="One file with what somebody needs to help. It is sent nowhere.",
    )
    more = {"action": "store_true"}
    parser.add_argument("--logs", help="also the faults in the logs", **more)
    parser.add_argument("--days", type=_days, default=DAYS, help="1 to 365")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--yes", help="save it without a question", **more)
    how.add_argument("--show", help="only show it", **more)
    args = parser.parse_args()
    print("This takes a minute or two…", file=sys.stderr)
    text = make(args.logs)
    print(text)
    if args.show:
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("Not saved: add --yes to save it.", file=sys.stderr)
            return 1
        if input("This is all that is in it. Save it? [y/N] ").lower() not in (
            "y",
            "yes",
        ):
            print("Not saved.")
            return 0
    delete_old()
    print(f"Saved: {save(text, args.days)}")
    print(f"It is deleted after {args.days} days. You decide who gets it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
