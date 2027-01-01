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
# USAGE:   scripts/keycloak-mail-console.py
#
# Python 3.9 or later.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import fcntl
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
    """The settings with the password that belongs to them."""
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
    if ca:
        raise Failed("own_ca")
    return {**wanted, "password": password}


def _give(settings):
    """Keycloak has these settings from now on; {}: it sends nothing."""
    password = _from_the_vault("admin-get", "KEYCLOAK_BREAK_GLASS_PASSWORD")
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
        try:
            settings = _with_password(order["mail"]) if order["mail"] else {}
        except Failed as e:
            # Keycloak must not go on with a server that it can't check, or
            # that isn't in use any more.
            if e.code == "own_ca":
                _give({})
            raise
        _give(settings)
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
