#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/backup-console.py
# PURPOSE:
#   The server's side of the page "Backup & Restore" (#636). A timer starts it
#   every minute (deploy/systemd/nettrades-backup-console.timer). It tells the
#   Coordinator what backups there are, takes at most one order with it, and does
#   what the order says:
#
#     test     connect to a place, write a small file, read it and remove it
#     use      the same, and then send every backup there
#     forget   send no more backups away; what is there stays there
#     run      make a backup now
#
#   WHY THIS WAY. The Coordinator runs in a container and has no way to the
#   server, to Docker or to the backups. So this program comes to it, as the
#   updater does. An order can't name a command or a file.
#
#   PASSWORDS. This program makes a pair of keys and gives the Coordinator the
#   public one. What an administrator enters is encrypted with it, so neither
#   the Coordinator nor its database can read it. It goes into
#   deploy/docker/.env, which the recovery kit holds.
#
#   A place that is entered on the page gets encrypted archives only
#   (BACKUP_ENCRYPT). They open with the key of this server or its recovery kit.
#
# USAGE:   scripts/backup-console.py [--show]
#            --show   print the report, ask nobody and do nothing
#
# Python 3.9 or later, openssl, and restic for places outside of this server.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import argparse
import base64
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "deploy" / "docker" / ".env"
METRICS = (
    ROOT / "deploy" / "docker" / "node-exporter-textfile" / "nettrades_backup.prom"
)
HOME = Path(os.environ.get("HOME", "/"))
BACKUPS = HOME / ".nettrades" / "backups"
STATE = HOME / ".nettrades" / "backup-console"
ARCHIVE = re.compile(r"nettrades-backup-[A-Za-z0-9_.-]+\.tar\.gz(\.gpg)?")
SHOWN = 60  # backups in the report
ASK_SECONDS = 60
PLACE_SECONDS = 90  # for each step with a place that may not answer

# The same as in src/core/backups.py (test_backup_console.py compares them).
PLACE = re.compile(
    r"/[A-Za-z0-9_@:.+=%~-][A-Za-z0-9_@:./+=%~-]{0,199}"
    r"|s3:(https://)?[A-Za-z0-9.-]{1,120}(:[0-9]{1,5})?/[A-Za-z0-9_./-]{1,120}"
    r"|rest:https://[A-Za-z0-9.-]{1,120}(:[0-9]{1,5})?/[A-Za-z0-9_./-]{0,120}"
    r"|sftp:[A-Za-z0-9_.-]{1,64}@[A-Za-z0-9.-]{1,120}:/?[A-Za-z0-9_./-]{1,120}"
    r"|b2:[A-Za-z0-9-]{1,63}:[A-Za-z0-9_./-]{0,120}"
)
# Where restic reads the sign-in of each kind of place.
SIGN_IN = {
    "s3": ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"),
    "b2": ("B2_ACCOUNT_ID", "B2_ACCOUNT_KEY"),
    "rest": ("RESTIC_REST_USERNAME", "RESTIC_REST_PASSWORD"),
}


def kind_of(place):
    return "folder" if place.startswith("/") else place.split(":", 1)[0]


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class Failed(Exception):
    """code: what the page explains (WHY in launcher/backups-admin.js)."""

    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, detail


# -----------------------------------------------------------------------------
# deploy/docker/.env
# -----------------------------------------------------------------------------
def read_env():
    found = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            name, sign, value = line.partition("=")
            if sign and re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
                found[name] = value.strip().strip("'\"")
    return found


def write_env(changes):
    """Only these values; everything else stays as it is, in its order."""
    for name, value in changes.items():
        # The file is read by bash too.
        if not re.fullmatch(r"[\x21-\x26\x28-\x7e]*", value):
            raise Failed("bad_value", name)
    lines = ENV_FILE.read_text().splitlines()
    left = dict(changes)
    for i, line in enumerate(lines):
        name = line.partition("=")[0]
        if name in changes:
            lines[i] = f"{name}='{changes[name]}'"
            left.pop(name, None)
    lines += [f"{name}='{value}'" for name, value in left.items()]
    handle, new = tempfile.mkstemp(prefix=".env.", dir=ENV_FILE.parent)
    with os.fdopen(handle, "w") as f:
        f.write("\n".join(lines) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(new, 0o600)
    os.replace(new, ENV_FILE)


def tell_of_change():
    """The recovery kit holds .env, so it is out of date now, and the page says
    so. When it can't be recorded, the next backup does it (key-files.sh)."""
    library = ROOT / "scripts" / "lib" / "key-files.sh"
    does = 'source "$1" && nettrades_record_key_files "$2"'
    try:
        done = subprocess.run(
            ["bash", "-c", does, "_", str(library), str(ENV_FILE.parent)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=ASK_SECONDS,
        )
        recorded = done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        recorded = False
    if not recorded:
        print(
            "That the recovery kit is out of date couldn't be recorded now. The"
            " next backup does it.",
            file=sys.stderr,
        )


# -----------------------------------------------------------------------------
# The keys for what an administrator enters
# -----------------------------------------------------------------------------
def public_key():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = STATE / "key.pem"
    if not key.exists():
        new = STATE / "key.pem.new"
        new.unlink(missing_ok=True)
        os.close(os.open(new, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        make = ["openssl", "genpkey", "-algorithm", "RSA"]
        make += ["-pkeyopt", "rsa_keygen_bits:4096", "-out", str(new)]
        subprocess.run(make, check=True, capture_output=True, timeout=120)
        new.replace(key)
    show = ["openssl", "pkey", "-in", str(key), "-pubout"]
    return subprocess.run(
        show, check=True, capture_output=True, text=True, timeout=30
    ).stdout


def opened(sealed, place):
    """What the administrator entered for this place."""
    command = ["openssl", "pkeyutl", "-decrypt", "-inkey", str(STATE / "key.pem")]
    for option in ("padding_mode:oaep", "oaep_md:sha256", "mgf1_md:sha256"):
        command += ["-pkeyopt", f"rsa_{option}"]
    try:
        text = subprocess.run(
            command,
            input=base64.b64decode(sealed, validate=True),
            check=True,
            capture_output=True,
            timeout=30,
        ).stdout
        entered = json.loads(text)
        good = entered.pop("for") == hashlib.sha256(place.encode()).hexdigest()
    except (subprocess.SubprocessError, ValueError, KeyError, AttributeError):
        good = False
    if not good:
        raise Failed("unreadable")
    return entered


# -----------------------------------------------------------------------------
# A place
# -----------------------------------------------------------------------------
# What restic says, and what it means. The first that fits.
SAID = (
    ("wrong_password", r"wrong password or no key found"),
    ("certificate", r"x509|certificate|tls: "),
    ("full", r"no space left|quota|insufficient storage|\b507\b|entitytoolarge"),
    (
        "refused",
        r"access.?denied|unauthorized|forbidden|\b40[13]\b|permission denied"
        r"|invalidaccesskeyid|signaturedoesnotmatch|bad_auth_token|host key"
        r"|unable to authenticate",
    ),
    (
        "away",
        r"no such host|connection refused|network is unreachable|no route to host"
        r"|i/o timeout|timed? ?out|could not resolve|name resolution"
        r"|connection reset|deadline exceeded",
    ),
    ("busy", r"already locked|unable to create lock"),
    (
        "nothing_there",
        r"is there a repository at|unable to open config file|does not exist"
        r"|nosuchbucket|no such file",
    ),
)


def meaning(text):
    text = text.lower()
    return next((code for code, said in SAID if re.search(said, text)), "other")


def settings_for(place, entered):
    """The environment in which restic finds the place."""
    values = {"BACKUP_REPOSITORY": place, "BACKUP_PASSWORD": entered["password"]}
    names = SIGN_IN.get(kind_of(place))
    if names and entered.get("user"):
        values[names[0]], values[names[1]] = entered["user"], entered["secret"]
    return values


def restic(values, *args, text=None):
    """Runs restic, or raises Failed. Returns what it says."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
    env |= {k: v for k, v in values.items() if not k.startswith("BACKUP_")}
    env["RESTIC_REPOSITORY"] = values["BACKUP_REPOSITORY"]
    env["RESTIC_PASSWORD"] = values["BACKUP_PASSWORD"]
    options = []
    if kind_of(values["BACKUP_REPOSITORY"]) == "sftp":
        # Never a question: there is nobody to answer it.
        who = values["BACKUP_REPOSITORY"].split(":", 2)[1]
        ssh = f"ssh {who} -o BatchMode=yes -o ConnectTimeout=20 -s sftp"
        options = ["-o", f"sftp.command={ssh}"]
    try:
        done = subprocess.run(
            ["restic", "--no-cache", *options, *args],
            env=env,
            input=text,
            stdin=subprocess.DEVNULL if text is None else None,
            capture_output=True,
            text=True,
            timeout=PLACE_SECONDS,
        )
    except FileNotFoundError:
        raise Failed("no_restic") from None
    except subprocess.TimeoutExpired as e:
        said = (e.stderr or b"").decode("utf-8", "replace")
        code = meaning(said) if said else "away"
        raise Failed("away" if code == "other" else code) from None
    if done.returncode:
        said = done.stderr.strip()
        for value in values.values():
            if value and value != values["BACKUP_REPOSITORY"]:
                said = said.replace(value, "…")
        lines = said.splitlines() or [""]
        why = next((line for line in lines if "Fatal" in line), lines[-1])
        raise Failed(meaning(said), why.replace("Fatal: ", "")[:300])
    return done.stdout


def try_place(place, entered):
    """Connects, writes a small file, reads it and removes it. An empty place is
    prepared. Returns the settings that worked."""
    if kind_of(place) == "folder":
        folder = Path(place)
        if not folder.is_dir():
            raise Failed("no_folder")
        if ROOT in (folder.resolve(), *folder.resolve().parents):
            raise Failed("inside")
    # For the place that is in use, what isn't entered is known already.
    known = read_env()
    known = known if known.get("BACKUP_REPOSITORY") == place else {}
    if not entered.get("user"):
        names = SIGN_IN.get(kind_of(place), ("", ""))
        entered["user"], entered["secret"] = (known.get(n, "") for n in names)
    entered["password"] = entered.get("password") or known.get("BACKUP_PASSWORD")
    new = not entered["password"]
    entered["password"] = entered["password"] or secrets.token_urlsafe(32)
    values = settings_for(place, entered)
    try:
        restic(values, "cat", "config")
    except Failed as e:
        if new and e.code == "wrong_password":
            raise Failed("needs_password") from None
        if e.code != "nothing_there":
            raise
        restic(values, "init")
    try:
        text = f"NETTRADES test {now()}\n"
        named = ("--stdin", "--stdin-filename", "nettrades-test.txt")
        restic(values, "backup", "--tag", "nettrades-test", *named, text=text)
        back = restic(
            values,
            *("dump", "--tag", "nettrades-test", "latest", "nettrades-test.txt"),
        )
        if back != text:
            raise Failed("not_the_same")
    finally:
        # What it held is cleared away after the next backup.
        try:
            found = json.loads(
                restic(values, "snapshots", "--json", "--tag", "nettrades-test")
            )
            if found:
                restic(values, "forget", *(s["id"] for s in found))
        except (Failed, ValueError):
            pass
    return values


# -----------------------------------------------------------------------------
# The orders
# -----------------------------------------------------------------------------
def make_backup():
    script = ROOT / "scripts" / "backup.sh"
    log = STATE / "last-backup.log"
    with open(log, "w") as out:
        done = subprocess.run(
            ["bash", str(script), "--auto", "--remote"],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
    if done.returncode:
        said = re.sub(r"\x1b\[[0-9;]*m", "", log.read_text(errors="replace"))
        errors = [line for line in said.splitlines() if "ERROR" in line]
        raise Failed("backup_failed", errors[-1][:300] if errors else "")


def do(order):
    """Does what the order says. Returns the result for the page."""
    what, place = order.get("what"), order.get("place") or ""
    result = {"id": order["id"], "what": what, "place": place, "ok": True}
    try:
        if what in ("test", "use"):
            if not PLACE.fullmatch(place) or ".." in place:
                raise Failed("bad_place")
            values = try_place(place, opened(order["sealed"], place))
            if what == "use":
                write_env(values | {"BACKUP_ENCRYPT": "true", "BACKUP_UPLOAD": "true"})
                tell_of_change()
        elif what == "forget":
            write_env({"BACKUP_REPOSITORY": ""})
            tell_of_change()
        elif what == "run":
            make_backup()
        else:
            raise Failed("unknown_order")
    except Failed as e:
        result |= {"ok": False, "code": e.code, "detail": e.detail}
    except Exception as e:  # the type only: a message can hold a value
        result |= {"ok": False, "code": "other", "detail": type(e).__name__}
    return result | {"at": now()}


# -----------------------------------------------------------------------------
# The report
# -----------------------------------------------------------------------------
def next_backup():
    """When the next backup is made by itself, or None. Without systemd, cron
    does it (scripts/lib/backup-timer.sh)."""
    timer = ["systemctl", "show", "nettrades-backup.timer"]
    timer += ["--property=NextElapseUSecRealtime", "--timestamp=unix"]
    found = re.search(r"=@(\d+)", _said_by(timer))
    if found:
        return _time(int(found[1]))
    line = rf"^0 2 \* \* \* {re.escape(str(ROOT))}/scripts/backup\.sh "
    if not re.search(line, _said_by(["crontab", "-l"]), re.M):
        return None
    today = dt.datetime.now().replace(hour=2, minute=0, second=0, microsecond=0)
    past = today <= dt.datetime.now()
    return _time((today + dt.timedelta(days=past)).timestamp())


def _said_by(command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout


def _time(seconds):
    at = dt.datetime.fromtimestamp(seconds, dt.timezone.utc)
    return at.isoformat(timespec="seconds")


def measured(name):
    try:
        found = re.search(rf"^{name} (\d+)", METRICS.read_text(), re.M)
    except OSError:
        return None
    return found and _time(int(found[1]))


def report(running=None, result=None):
    env, backups = read_env(), []
    if BACKUPS.is_dir():
        for file in BACKUPS.iterdir():
            if ARCHIVE.fullmatch(file.name) and file.is_file():
                there = file.stat()
                one = {"name": file.name, "bytes": there.st_size}
                one["encrypted"] = file.name.endswith(".gpg")
                backups.append(one | {"at": _time(there.st_mtime)})
    backups.sort(key=lambda b: b["at"], reverse=True)
    return {
        "key": public_key(),
        "backups": backups[:SHOWN],
        "folder": str(BACKUPS),
        "free_bytes": shutil.disk_usage(HOME).free,
        "checked_at": measured("nettrades_backup_last_success_timestamp"),
        "next_at": next_backup(),
        # An address that was entered on the server can hold a password.
        "place": re.sub(r"//[^/@]*@", "//", env.get("BACKUP_REPOSITORY", "")) or None,
        "uploads": env.get("BACKUP_UPLOAD", "true") != "false",
        "uploaded_at": measured("nettrades_backup_last_upload_timestamp"),
        "encrypted": env.get("BACKUP_ENCRYPT", "").lower()
        in ("true", "yes", "on", "1"),
        "restic": shutil.which("restic") is not None,
        "running": running,
        "result": result,
    }


def ask(said):
    """Gives the report to the Coordinator, and returns its answer."""
    command = ["bash", str(ROOT / "scripts" / "compose.sh"), "exec", "-T"]
    done = subprocess.run(
        [*command, "langgraph-server", "python", "server_console.py", "backups"],
        input=json.dumps(said),
        capture_output=True,
        text=True,
        timeout=ASK_SECONDS,
    )
    if done.returncode:
        last = done.stderr.strip().splitlines()[-1:] or ["no reason given"]
        raise RuntimeError(f"the Coordinator didn't answer: {last[0][:300]}")
    return json.loads(done.stdout)


def main():
    parser = argparse.ArgumentParser(description="The server's side of the backup page")
    parser.add_argument("--show", action="store_true", help="print the report only")
    if parser.parse_args().show:
        print(json.dumps(report(), indent=2))
        return 0
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # an order is being done
    try:
        # What the last order did, if the Coordinator was away at its end. Else
        # it would give the same order again.
        left = STATE / "result.json"
        answer = ask(
            report(result=json.loads(left.read_text()) if left.exists() else None)
        )
        left.unlink(missing_ok=True)
        uploads = "true" if answer.get("uploads", True) else "false"
        known = read_env()
        if known.get("BACKUP_REPOSITORY") and (
            known.get("BACKUP_UPLOAD", "true") != uploads
        ):
            write_env({"BACKUP_UPLOAD": uploads})
        order = answer.get("order")
        if order:
            ask(report(running={"what": order.get("what"), "since": now()}))
            result = do(order)
            left.write_text(json.dumps(result))
            ask(report(result=result))
            left.unlink()
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"backup-console: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
