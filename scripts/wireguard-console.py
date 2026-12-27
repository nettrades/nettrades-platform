#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/wireguard-console.py
# PURPOSE:
#   The server's side of the page "Private network" (#626). A timer starts it
#   every minute (deploy/systemd/nettrades-wireguard-console.timer). It tells the
#   Coordinator which devices the WireGuard interface wg0 has and when it heard
#   from each, and gets the devices and NODEs that belong there. Then it applies
#   the difference: one that was added can connect, one that was removed can't,
#   and the connections of all the others stay as they are.
#
#   WHY THIS WAY. The Coordinator runs in a container that can't change the
#   server's network, so this program comes to it, as those for backups and
#   models do. It runs as the deploy user, with the one right to change the
#   network and nothing else of root's. systemd hands it the interface's file.
#
#   AFTER A RESTART of the server there is no wg0. This program makes it again
#   from that file, and gives it the same devices from its own copy of the list,
#   before the Coordinator answers.
#
#   DEVICES THAT SOMEBODY ADDED BY HAND, with `wg` or wireguard-manager.sh, stay.
#   One of the Coordinator's whose address is taken by such a device is left out,
#   and the page says so: WireGuard would move the address without a word.
#
#   NO PRIVATE KEY leaves this program, and none is in what it prints.
#
# USAGE:   scripts/wireguard-console.py [--show]
#            --show   print the report, ask nobody and change nothing. As root:
#                     only root may read an interface.
#
# Python 3.9 or later.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import argparse
import datetime as dt
import fcntl
import ipaddress
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("HOME", "/")) / ".nettrades" / "wireguard-console"
INTERFACE = "wg0"
# What phase-system.sh gives it when the file names none.
ADDRESS = "10.10.10.1/24"
ASK_SECONDS = 60
VISITS = 3  # at most, in one run
AT_ONCE = 200  # devices in one call of wg
KEY = re.compile(r"^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$")
# The lines of a WireGuard file that are for wg-quick, not for wg.
FOR_WG_QUICK = re.compile(
    r"^\s*(Address|DNS|MTU|Table|PreUp|PostUp|PreDown|PostDown|SaveConfig)\s*=", re.I
)


class Failed(Exception):
    """code: what the page explains (WHY in launcher/wireguard-admin.js)."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code} {detail}".strip())
        self.code = code


def run(*command, given=None):
    done = subprocess.run(
        command, input=given, capture_output=True, text=True, timeout=30
    )
    if done.returncode:
        last = done.stderr.strip().splitlines()[-1:] or ["no reason given"]
        raise Failed("no_answer", f"{command[0]}: {last[0][:300]}")
    return done.stdout


# -----------------------------------------------------------------------------
# The interface
# -----------------------------------------------------------------------------
def settings():
    """The interface's file: systemd's copy, or the file itself for root."""
    folder = os.environ.get("CREDENTIALS_DIRECTORY")
    file = (
        Path(folder) / "wg0.conf" if folder else Path("/etc/wireguard/admin/wg0.conf")
    )
    try:
        return file.read_text().splitlines()
    except OSError:
        raise Failed("no_file") from None


def is_there():
    return Path("/sys/class/net", INTERFACE).exists()


def make():
    """The interface as phase-system.sh makes it, or none."""
    lines = settings()
    address = ADDRESS
    for line in lines:
        name, _, value = line.partition("=")
        if name.strip().lower() == "address":
            address = str(ipaddress.ip_interface(value.split(",")[0].strip()))
            break
    kept = "\n".join(x for x in lines if not FOR_WG_QUICK.match(x)) + "\n"
    try:
        run("ip", "link", "add", INTERFACE, "type", "wireguard")
    except Failed as e:
        raise Failed("no_wireguard", str(e)) from None
    try:
        run("wg", "setconf", INTERFACE, "/dev/stdin", given=kept)
        run("ip", "address", "add", address, "dev", INTERFACE)
        run("ip", "link", "set", INTERFACE, "up")
    except Failed as e:
        run("ip", "link", "delete", INTERFACE)
        raise Failed("not_made", str(e)) from None


def look():
    """The interface, and its devices: {key: {allowed, seen}}. The private key
    and the shared ones stay here."""
    first, *others = run("wg", "show", INTERFACE, "dump").splitlines()
    _, public_key, port, _ = first.split("\t")
    shown = json.loads(run("ip", "-json", "-4", "address", "show", "dev", INTERFACE))
    addresses = shown[0]["addr_info"] if shown else []
    interface = {
        "public_key": public_key,
        "port": int(port),
        "address": (
            f"{addresses[0]['local']}/{addresses[0]['prefixlen']}"
            if addresses
            else None
        ),
    }
    there = {}
    for line in others:
        key, _, _, allowed, seen, *_ = line.split("\t")
        there[key] = {
            "allowed": [] if allowed == "(none)" else allowed.split(","),
            "seen": int(seen) or None,
        }
    return interface, there


def networks(texts):
    """The networks, or a ValueError: only private ones, never everything."""
    found = [ipaddress.ip_network(t) for t in texts]
    if not found or any(n.prefixlen == 0 or not n.is_private for n in found):
        raise ValueError("not a private network")
    return found


def apply(wanted, remove):
    """wanted: {key: its networks} of the Coordinator. remove: the keys that it
    took back. Returns the keys that were left out, and whether anything changed."""
    interface, there = look()
    changes = []
    for key in remove:
        if there.pop(key, None):
            changes += [["peer", key, "remove"]]
    taken = [n for k, p in there.items() if k not in wanted for n in p["allowed"]]
    if interface["address"]:
        taken.append(interface["address"].partition("/")[0])
    taken = [ipaddress.ip_network(n) for n in taken]
    refused = []
    for key, texts in wanted.items():
        mine = networks(texts)
        if key in there and set(there[key]["allowed"]) == set(map(str, mine)):
            continue
        if any(m.version == t.version and m.overlaps(t) for m in mine for t in taken):
            refused.append(key)
            if key in there:  # it had another address until now
                changes += [["peer", key, "remove"]]
            continue
        changes += [["peer", key, "allowed-ips", ",".join(map(str, mine))]]
    # Those that go come first: their addresses may belong to others now.
    changes.sort(key=lambda c: c[-1] != "remove")
    for at in range(0, len(changes), AT_ONCE):
        run("wg", "set", INTERFACE, *sum(changes[at : at + AT_ONCE], []))
    return refused, bool(changes)


# -----------------------------------------------------------------------------
# The Coordinator
# -----------------------------------------------------------------------------
def report(why=None, refused=()):
    interface, there = look() if is_there() else (None, {})
    return {
        "interface": interface,
        "why": why,
        "peers": [{"key": k, **p} for k, p in there.items()],
        "refused": list(refused),
    }


def ask(said):
    """Gives the report to the Coordinator, and returns its answer."""
    command = ["bash", str(ROOT / "scripts" / "compose.sh"), "exec", "-T"]
    done = subprocess.run(
        [*command, "langgraph-server", "python", "server_console.py", "wireguard"],
        input=json.dumps(said),
        capture_output=True,
        text=True,
        timeout=ASK_SECONDS,
    )
    if done.returncode:
        last = done.stderr.strip().splitlines()[-1:] or ["no reason given"]
        raise RuntimeError(f"the Coordinator didn't answer: {last[0][:300]}")
    try:
        answer = json.loads(done.stdout)
        wanted = {p["key"]: p["allowed"] for p in answer["peers"]}
        for texts in wanted.values():
            networks(texts)
        fits = all(KEY.match(key) for key in (*wanted, *answer["remove"]))
    except (KeyError, TypeError, ValueError):
        fits = False
    if not fits:
        raise ValueError("the Coordinator's answer isn't a list of devices")
    return wanted, answer["remove"]


def kept():
    try:
        have = json.loads((STATE / "peers.json").read_text())
        return have["peers"], have["refused"]
    except (OSError, ValueError, KeyError):
        return {}, []


def keep(wanted, refused):
    """Written whole or not at all."""
    new = STATE / "peers.json.new"
    new.write_text(json.dumps({"peers": wanted, "refused": refused}))
    new.replace(STATE / "peers.json")


def main():
    parser = argparse.ArgumentParser(description="The server's side of the page")
    parser.add_argument("--show", action="store_true", help="print the report only")
    if parser.parse_args().show:
        print(json.dumps(report(refused=kept()[1]), indent=2))
        return 0
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # the last one is still at work
    why = None
    wanted, refused = kept()
    try:
        if not is_there():
            make()
            refused, _ = apply(wanted, [])
            print(f"{INTERFACE} is there again: {dt.datetime.now():%Y-%m-%d %H:%M}")
        for _ in range(VISITS):
            had, before = wanted, refused
            wanted, remove = ask(report(refused=refused))
            # Also those that the Coordinator doesn't know any more.
            gone = [k for k in had if k not in wanted and k not in before]
            remove = [*dict.fromkeys(remove + gone)]
            refused, changed = apply(wanted, remove)
            keep(wanted, refused)
            # What changed is told at once, not in a minute.
            if not changed and refused == before:
                break
    except Failed as e:
        why = e
        try:
            ask({"interface": None, "why": e.code, "peers": [], "refused": []})
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            pass  # what is below says enough
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        why = e
    if why:
        print(f"wireguard-console: {why}", file=sys.stderr)
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main())
