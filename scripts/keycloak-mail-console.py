#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/keycloak-mail-console.py
# PURPOSE:
#   Gives Keycloak, the sign-in service, the mail server that an administrator
#   entered (#624), so that people who forgot their password can get a link. A
#   timer starts it every minute (deploy/systemd/nettrades-keycloak-mail-console.timer).
#
#   WHY THIS WAY. It needs Keycloak's administrator and the password of the mail
#   server, both from the vault. No service of the platform may read both, and
#   the Coordinator none of them. So this program asks the Coordinator whether
#   anything has changed (src/core/keycloak_mail.py), and only then reads the
#   two with scripts/init-openbao.sh and starts identity/keycloak_admin.py.
#
#   SECRETS go through standard input and the environment: never on a command
#   line, where other programs could read them, and never into a message.
#
#   THE TWO HALVES FIT TOGETHER. The Coordinator names the server and the user;
#   the vault has them too, beside the password. When they differ, somebody is
#   changing them at this moment, and the program waits for the next time. So a
#   password is never given to another server than the one it belongs to.
#
#   THE ORGANISATION'S OWN AUTHORITY (#901). When the certificate of the mail
#   server comes from one, Keycloak has to know that authority, and it reads
#   the folder TRUSTED only when it starts. So this program puts the
#   certificate there and starts Keycloak again, which sign-ins wait for, and
#   only when the certificate has changed. When Keycloak doesn't start with it,
#   it is taken away again, so that people can always sign in.
#
# USAGE:   scripts/keycloak-mail-console.py
#
# Python 3.9 or later.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import datetime as dt
import fcntl
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("HOME", "/")) / ".nettrades" / "keycloak-mail-console"
CONNECTION = "nettrades-mail"  # as NAME in src/core/mail.py
ADMINISTRATOR = "nettrades-break-glass"  # as in scripts/init-keycloak.sh
SCHEMES = {"starttls": "smtp", "tls": "smtps"}  # as SECURITY in src/core/mail.py
ASK_SECONDS = 60
DO_SECONDS = 300
# Mounted in Keycloak as conf/truststores (docker-compose.yaml).
TRUSTED = ("deploy", "docker", "keycloak", "truststores", "mail-server.pem")
START_SECONDS = 180  # it is ready after about 30


class Failed(Exception):
    """code: what the screen explains (WHY in src/core/keycloak_mail.py)."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _run(program, *arguments, seconds=ASK_SECONDS, given=None, **environment):
    """What a script of this folder prints. Its errors aren't repeated: nobody
    knows what is in them."""
    done = subprocess.run(
        ["bash", str(ROOT / "scripts" / program), *arguments],
        input=given,
        capture_output=True,
        text=True,
        timeout=seconds,
        env={**os.environ, **environment},
    )
    if done.returncode:
        raise RuntimeError(f"{program} {arguments[0]} ended with {done.returncode}")
    return done.stdout


def _from_the_vault(*what):
    try:
        return _run("init-openbao.sh", *what, seconds=DO_SECONDS)
    except (RuntimeError, subprocess.TimeoutExpired):
        raise Failed("vault") from None


def _with_password(wanted):
    """The settings with the password that belongs to them, and the certificate
    of the organisation's own authority, or ""."""
    try:
        access = json.loads(_from_the_vault("connection-get", CONNECTION))
        there = (access["endpoint"], access["user"])
        password, ca = access["api_key"], access["ca"]
    except (ValueError, KeyError):
        raise Failed("vault") from None
    scheme = SCHEMES[wanted["security"]]
    here = f"{scheme}://{wanted['host']}:{wanted['port']}", wanted["username"]
    if there != here:
        raise Failed("changing")
    return {**wanted, "password": password}, ca


def _kept(name, text=None):
    """A short note in STATE, for the next time; text: the new one."""
    file = STATE / name
    if text is not None:
        file.write_text(text, encoding="utf-8")
    return file.read_text(encoding="utf-8") if file.exists() else ""


def _start_with(ca):
    """Keycloak starts again and trusts this authority ("": none of ours).
    False: it isn't ready after START_SECONDS."""
    file = ROOT.joinpath(*TRUSTED)
    if ca:
        new = file.with_name(".new")
        new.write_text(ca, encoding="utf-8")
        new.chmod(0o644)  # Keycloak's own account reads it
        new.replace(file)
    elif file.exists():
        file.unlink()
    ready = ("--wait", "--wait-timeout", str(START_SECONDS))
    try:
        _run("compose.sh", "restart", "keycloak", seconds=DO_SECONDS)
        _run(
            "compose.sh",
            *("up", "-d", "--no-deps", "--no-recreate", *ready, "keycloak"),
            seconds=DO_SECONDS,
        )
    except (RuntimeError, subprocess.TimeoutExpired):
        return False
    return True


def _trust(ca, key):
    """Keycloak trusts this authority and no other one of ours. It starts again
    only when that is new. key: the order."""
    file = ROOT.joinpath(*TRUSTED)
    there = file.read_text(encoding="utf-8") if file.exists() else ""
    # "started" is written when Keycloak is ready, so after a power cut in
    # between it starts once more.
    wanted = hashlib.sha256(ca.encode()).hexdigest() if ca else ""
    if there == ca and _kept("started") == wanted:
        return
    # What didn't work is tried again the next day, or when the administrator
    # enters the mail server again: each try is a while without sign-ins.
    attempt = f"{key} {dt.date.today()}"
    if ca and _kept("refused") == attempt:
        raise Failed("certificate")
    if _start_with(ca):
        _kept("started", wanted)
        return
    if not ca:
        raise Failed("keycloak")
    _kept("refused", attempt)
    if _start_with(""):
        _kept("started", "")
    raise Failed("certificate")


def _give(settings, password):
    """Keycloak has these settings from now on; {}: it sends nothing."""
    try:
        _run(
            "compose.sh",
            *("run", "--rm", "--no-deps", "-T"),
            *("-e", "KC_ADMIN_USER", "-e", "KC_ADMIN_PASSWORD"),
            *("--entrypoint", "python", "infra-migrate"),
            *("-m", "identity.keycloak_admin"),
            *("--base-url", "http://keycloak:8080", "mail"),
            seconds=DO_SECONDS,
            given=json.dumps(settings),
            KC_ADMIN_USER=ADMINISTRATOR,
            KC_ADMIN_PASSWORD=password,
        )
    except (RuntimeError, subprocess.TimeoutExpired):
        raise Failed("keycloak") from None


def do(order):
    """Does it, and says how it went."""
    try:
        settings, ca = _with_password(order["mail"]) if order["mail"] else ({}, "")
        # Before Keycloak starts again: without it, that would be for nothing.
        password = _from_the_vault("admin-get", "KEYCLOAK_BREAK_GLASS_PASSWORD")
        try:
            _trust(ca, order["key"])
        except Failed as e:
            # It must not go on with a server that it can't check, or that
            # isn't in use any more.
            if e.code == "certificate":
                _give({}, password)
            raise
        _give(settings, password)
    except Failed as e:
        return {"key": order["key"], "ok": False, "code": e.code}
    return {"key": order["key"], "ok": True}


def ask(result=None):
    """Tells the Coordinator how it went, and returns what there is to do."""
    program = ("langgraph-server", "python", "server_console.py", "keycloak-mail")
    said = _run(
        "compose.sh", "exec", "-T", *program, given=json.dumps({"result": result})
    )
    return json.loads(said).get("order")


def main():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # the last one is still at work
    try:
        order = ask()
        if order:
            result = do(order)
            if not result["ok"]:
                print(f"keycloak-mail-console: {result['code']}", file=sys.stderr)
            # If the Coordinator is away now, it gives the same order again, and
            # to do it twice changes nothing.
            ask(result)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        # A time-out names the command, and there is no secret in it.
        print(f"keycloak-mail-console: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
