#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/lib/find_coordinator.py
# PURPOSE:
#   Is there a Coordinator already, that this computer or its network knows
#   (#666, ADR-053)? The installer asks before it changes anything. Prints one
#   line for the first that it finds, and nothing when there is none:
#
#       joined<TAB>ADDRESS   a NODE on this computer belongs to it
#       named<TAB>ADDRESS    the organisation's DNS names it: the record
#                            _nettrades._tcp.DOMAIN (SRV), where DOMAIN is a
#                            search domain of this computer
#
#   The first is certain. The second is what the DNS server says, so it is only
#   shown to the person: nothing connects to it, and nothing is sent there.
#   Whatever has the form of neither a name nor an address isn't shown at all.
#
#   Only this computer's own DNS servers are asked, for a few seconds at most.
#   Python's standard library only: this runs before anything is installed.
#
# USAGE:  python3 find_coordinator.py [--root=DIR]    (DIR: for the tests)
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import ipaddress
import json
import os
import re
import secrets
import socket
import struct
import sys
import time
from pathlib import Path

SERVICE = "_nettrades._tcp"
SRV, IN = 33, 1
WAIT_SECONDS = 1.5  # for one answer
MOST_SECONDS = 5  # for all of them
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_NAME = re.compile(rf"(?=.{{1,253}}\Z){_LABEL}(?:\.{_LABEL})*")
_URL = re.compile(r"https://(\[[0-9A-Fa-f:]{2,39}\]|[A-Za-z0-9.-]{1,253})(:\d{1,5})?/?")

# Where a NODE keeps its enrolment: the GPU worker of the system, the NODE of
# this person, and under WSL the one of the person in Windows.
PLACES = ("var/lib/nettrades/node", "mnt/c/Users/*/AppData/Local/NETTRADES/node")


def joined(root: Path, home: Path) -> str:
    """The address of the Coordinator that a NODE on this computer joined."""
    data = os.environ.get("XDG_DATA_HOME") or home / ".local/share"
    folders = [Path(data) / "nettrades-node"]
    for place in PLACES:
        try:
            folders += sorted(root.glob(place))
        except OSError:
            continue  # another person's folder
    for folder in folders:
        try:
            told = json.loads((folder / "coordinator.json").read_text("utf-8"))
            url = str(told["coordinator_url"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if _URL.fullmatch(url):
            return url.rstrip("/")
    return ""


def resolver(root: Path) -> tuple:
    """This computer's DNS servers and search domains."""
    servers, domains = [], []
    try:
        lines = (root / "etc/resolv.conf").read_text("utf-8", "replace").splitlines()
    except OSError:
        return [], []
    for line in lines:
        words = line.split()
        if len(words) < 2:
            continue
        if words[0] == "nameserver":
            try:
                ipaddress.ip_address(words[1].partition("%")[0])
            except ValueError:
                continue
            servers.append(words[1])
        elif words[0] in ("search", "domain"):
            # The last such line counts, as for the system.
            names = [w.rstrip(".") for w in words[1:]]
            domains = [n for n in names if _NAME.fullmatch(n)]
    return servers[:3], domains[:6]


def question(name: str, number: int) -> bytes:
    labels = b"".join(bytes([len(p)]) + p.encode("ascii") for p in name.split("."))
    head = struct.pack("!6H", number, 0x0100, 1, 0, 0, 0)
    return head + labels + b"\0" + struct.pack("!2H", SRV, IN)


def _read_name(data: bytes, at: int) -> tuple:
    """A name in a DNS message, and where the message goes on after it."""
    labels, after = [], None
    for _ in range(128):  # a pointer can lead to itself
        size = data[at]
        if size >= 0xC0:
            after = at + 2 if after is None else after
            at = (size & 0x3F) << 8 | data[at + 1]
        elif size:
            labels.append(data[at + 1 : at + 1 + size].decode("ascii"))
            at += 1 + size
        else:
            return ".".join(labels), at + 1 if after is None else after
    raise ValueError("a name without an end")


def answer(data: bytes, number: int, name: str) -> str:
    """HOST:PORT of the record that counts first, or "" when there is none."""
    try:
        got, flags, questions, answers = struct.unpack_from("!4H", data)
        if got != number or not flags & 0x8000 or flags & 0x000F or questions != 1:
            return ""
        asked, at = _read_name(data, 12)
        if asked.lower() != name.lower():
            return ""
        at += 4
        found = []
        for _ in range(min(answers, 32)):
            _owner, at = _read_name(data, at)
            kind, group, _ttl, size = struct.unpack_from("!2HIH", data, at)
            at += 10
            if (kind, group) == (SRV, IN):
                priority, weight, port = struct.unpack_from("!3H", data, at)
                host, _ = _read_name(data, at + 6)
                # The host "." says that there is no such service.
                if port and _NAME.fullmatch(host):
                    found.append((priority, -weight, host.lower(), port))
            at += size
    except (IndexError, struct.error, UnicodeDecodeError, ValueError):
        return ""
    return "{2}:{3}".format(*min(found)) if found else ""


def ask(server: str, name: str, port: int = 53) -> str:
    """What one DNS server says. UDP only: such an answer is small."""
    number = secrets.randbelow(1 << 16)
    kind = socket.AF_INET6 if ":" in server else socket.AF_INET
    try:
        with socket.socket(kind, socket.SOCK_DGRAM) as s:
            s.settimeout(WAIT_SECONDS)
            # Connected: the system hands on only what comes from this server.
            s.connect((server, port))
            s.send(question(name, number))
            return answer(s.recv(4096), number, name)
    except OSError:
        return ""


def named(root: Path, port: int = 53) -> str:
    """The address that the organisation's DNS names."""
    servers, domains = resolver(root)
    end = time.monotonic() + MOST_SECONDS
    for domain in domains:
        for server in servers:
            if time.monotonic() > end:
                return ""
            if found := ask(server, f"{SERVICE}.{domain}", port):
                return f"https://{found}"
    return ""


def main() -> int:
    root = Path("/")
    for word in sys.argv[1:]:
        if not word.startswith("--root="):
            print(f"Unknown option: {word}", file=sys.stderr)
            return 2
        root = Path(word.partition("=")[2])
    port = 53
    if str(root) != "/":  # a test has a DNS server of its own
        port = int(os.environ.get("NETTRADES_TEST_DNS_PORT", "53"))
    if url := joined(root, Path.home()):
        print(f"joined\t{url}")
    elif url := named(root, port):
        print(f"named\t{url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
