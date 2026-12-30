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
#   A SECOND NETWORK, FOR COMPUTERS (wg-nodes): NODEs and GPU workers, apart from
#   the devices of the people who administer the server. It is there only while
#   an administrator wants it. This program makes its key itself, keeps it in a
#   file that only it can read, and tells the Coordinator the public half. When
#   the network is switched off, the interface goes and the key stays, so that
#   the computers connect again without new settings.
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
COMPUTERS = "wg-nodes"
COMPUTERS_PORT = 51820  # phase-system.sh opens it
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


def computers_settings(address):
    """The same for the network of the computers. Its key is made here, once."""
    file = STATE / f"{COMPUTERS}.key"
    try:
        key = file.read_text().strip()
    except FileNotFoundError:
        key = run("wg", "genkey").strip()
        new = file.with_suffix(".new")
        with open(new, "w", opener=lambda f, how: os.open(f, how, 0o600)) as f:
            f.write(key + "\n")
        new.replace(file)
    return [
        "[Interface]",
        f"PrivateKey = {key}",
        f"ListenPort = {COMPUTERS_PORT}",
        f"Address = {address}",
    ]


def is_there(name=INTERFACE):
    return Path("/sys/class/net", name).exists()


def make(name=INTERFACE, lines=None):
    """The interface as its settings say, or none. wg0: as phase-system.sh
    makes it."""
    lines = lines or settings()
    address = ADDRESS
    for line in lines:
        word, _, value = line.partition("=")
        if word.strip().lower() == "address":
            address = str(ipaddress.ip_interface(value.split(",")[0].strip()))
            break
    kept = "\n".join(x for x in lines if not FOR_WG_QUICK.match(x)) + "\n"
    try:
        run("ip", "link", "add", name, "type", "wireguard")
    except Failed as e:
        raise Failed("no_wireguard", str(e)) from None
    try:
        run("wg", "setconf", name, "/dev/stdin", given=kept)
        run("ip", "address", "add", address, "dev", name)
        run("ip", "link", "set", name, "up")
    except Failed as e:
        run("ip", "link", "delete", name)
        # Linux: "RTNETLINK answers: Address already in use"
        if "in use" in str(e):
            raise Failed("port_taken", str(e)) from None
        raise Failed("not_made", str(e)) from None


def look(name=INTERFACE):
    """The interface, and its devices: {key: {allowed, seen}}. The private key
    and the shared ones stay here."""
    first, *others = run("wg", "show", name, "dump").splitlines()
    _, public_key, port, _ = first.split("\t")
    shown = json.loads(run("ip", "-json", "-4", "address", "show", "dev", name))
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


def apply(wanted, remove, name=INTERFACE):
    """wanted: {key: its networks} of the Coordinator. remove: the keys that it
    took back. Returns the keys that were left out, and whether anything changed."""
    interface, there = look(name)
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
        run("wg", "set", name, *sum(changes[at : at + AT_ONCE], []))
    return refused, bool(changes)


# -----------------------------------------------------------------------------
# The Coordinator
# -----------------------------------------------------------------------------
def report(refused=(), why=None, name=INTERFACE):
    interface, there = look(name) if is_there(name) else (None, {})
    return {
        "interface": interface,
        "why": why,
        "peers": [{"key": k, **p} for k, p in there.items()],
        "refused": list(refused),
    }


def checked(answer):
    """{key: its networks}, and the keys to remove. Or a ValueError."""
    wanted = {p["key"]: p["allowed"] for p in answer["peers"]}
    for texts in wanted.values():
        networks(texts)
    if not all(KEY.match(key) for key in (*wanted, *answer["remove"])):
        raise ValueError("not a key")
    return wanted, answer["remove"]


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
        wanted, remove = checked(answer)
        computers = answer.get("computers")
        if computers:
            address = computers["address"]
            networks([ipaddress.ip_interface(address).network])
            there, away = checked(computers)
            computers = {"address": address, "peers": there, "remove": away}
    except (KeyError, TypeError, ValueError):
        raise ValueError("the Coordinator's answer isn't a list of devices") from None
    return wanted, remove, computers


def kept():
    """(peers, refused) of wg0, and what tend() returned last."""
    try:
        have = json.loads((STATE / "peers.json").read_text())
        return have["peers"], have["refused"], have.get("computers")
    except (OSError, ValueError, KeyError):
        return {}, [], None


def keep(wanted, refused, computers):
    """Written whole or not at all."""
    new = STATE / "peers.json.new"
    new.write_text(
        json.dumps({"peers": wanted, "refused": refused, "computers": computers})
    )
    new.replace(STATE / "peers.json")


# -----------------------------------------------------------------------------
# The network for computers
# -----------------------------------------------------------------------------
def tend(wanted, before):
    """Makes the network for computers as the Coordinator wants it, or takes it
    away (wanted: None). before: what this returned last. Returns what to keep,
    and whether anything changed. A failure is part of what is kept: the
    network of the people goes on without it."""
    there = is_there(COMPUTERS)
    if not wanted:
        if there:
            run("ip", "link", "delete", COMPUTERS)
        return None, there or bool(before)
    had = before or {"peers": {}, "refused": []}
    # Also those that the Coordinator doesn't know any more.
    gone = [
        k for k in had["peers"] if k not in wanted["peers"] and k not in had["refused"]
    ]
    now = {"address": wanted["address"], "peers": wanted["peers"], "refused": []}
    try:
        if there and look(COMPUTERS)[0]["address"] != wanted["address"]:
            run("ip", "link", "delete", COMPUTERS)
            there = False
        if not there:
            make(COMPUTERS, computers_settings(wanted["address"]))
        remove = [*dict.fromkeys(wanted.get("remove", []) + gone)]
        refused, changed = apply(wanted["peers"], remove, COMPUTERS)
        now |= {"refused": refused, "why": None}
    except (Failed, OSError) as e:
        changed = False
        now["why"] = getattr(e, "code", "no_answer")
        print(f"wireguard-console: {COMPUTERS}: {e}", file=sys.stderr)
    new = not there and not now["why"]
    different = any(now[x] != had.get(x) for x in ("refused", "why"))
    return now, new or changed or different


def all_of_it(refused, computers):
    """The report about both networks."""
    second = computers or {}
    return report(refused) | {
        "computers": report(
            second.get("refused", ()), second.get("why"), name=COMPUTERS
        )
    }


def main():
    parser = argparse.ArgumentParser(description="The server's side of the page")
    parser.add_argument("--show", action="store_true", help="print the report only")
    if parser.parse_args().show:
        print(json.dumps(all_of_it(*kept()[1:]), indent=2))
        return 0
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # the last one is still at work
    why = None
    wanted, refused, computers = kept()
    try:
        if computers and not is_there(COMPUTERS):
            computers, _ = tend(computers, computers)
        if not is_there():
            make()
            refused, _ = apply(wanted, [])
            print(f"{INTERFACE} is there again: {dt.datetime.now():%Y-%m-%d %H:%M}")
        for _ in range(VISITS):
            had, before = wanted, refused
            wanted, remove, second = ask(all_of_it(refused, computers))
            # Also those that the Coordinator doesn't know any more.
            gone = [k for k in had if k not in wanted and k not in before]
            remove = [*dict.fromkeys(remove + gone)]
            refused, changed = apply(wanted, remove)
            computers, also = tend(second, computers)
            keep(wanted, refused, computers)
            # What changed is told at once, not in a minute.
            if not changed and not also and refused == before:
                break
    except Failed as e:
        why = e
        try:
            nothing = {"interface": None, "peers": [], "refused": []}
            ask({**nothing, "why": e.code, "computers": {**nothing, "why": None}})
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            pass  # what is below says enough
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        why = e
    if why:
        print(f"wireguard-console: {why}", file=sys.stderr)
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main())
