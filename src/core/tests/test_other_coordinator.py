"""The installer finds a Coordinator that is there already (#666).

It asks before it changes anything. Without a person it stops and names the
option. What answers on the network is shown and never used: it can't get
anything into a command, and it can't stop an installation that has a reason.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pty
import socket
import struct
import subprocess
import threading

import pytest

from conftest import REPO
from tests.test_setup_checks_options_first import setup

FINDER = REPO / "scripts" / "lib" / "find_coordinator.py"
OURS = "https://10.0.0.5:8443"


def _module():
    spec = importlib.util.spec_from_file_location("find_coordinator", FINDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fc = _module()


def _name(text):
    return b"".join(bytes([len(p)]) + p.encode() for p in text.split(".") if p) + b"\0"


def _reply(asked, *records, number=None, flags=0x8180):
    """A DNS answer to the question asked, with these SRV records."""
    if number is None:
        number = struct.unpack_from("!H", asked)[0]
    out = struct.pack("!6H", number, flags, 1, len(records), 0, 0) + asked[12:]
    for priority, weight, port, host in records:
        data = struct.pack("!3H", priority, weight, port) + _name(host)
        # The owner is a pointer to the question, as servers write it.
        out += struct.pack("!3HIH", 0xC00C, 33, 1, 60, len(data)) + data
    return out


# -----------------------------------------------------------------------------
# What a NODE on this computer knows
# -----------------------------------------------------------------------------
def _enrolled(folder, url=OURS):
    folder.mkdir(parents=True)
    (folder / "coordinator.json").write_text(json.dumps({"coordinator_url": url}))


@pytest.mark.parametrize(
    "place",
    ["var/lib/nettrades/node", "mnt/c/Users/me/AppData/Local/NETTRADES/node"],
)
def test_a_node_of_this_computer_is_certain(tmp_path, monkeypatch, place):
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert fc.joined(tmp_path, tmp_path / "home") == ""
    _enrolled(tmp_path / place)
    assert fc.joined(tmp_path, tmp_path / "home") == OURS


def test_the_node_of_the_person_is_found(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    _enrolled(tmp_path / "home/.local/share/nettrades-node", "https://ai.example.org/")
    assert fc.joined(tmp_path, tmp_path / "home") == "https://ai.example.org"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "{}",
        '{"coordinator_url": 7}',
        '{"coordinator_url": "https://a\\u001b[2J"}',
        '{"coordinator_url": "https://a b"}',
        '{"coordinator_url": "http://10.0.0.5"}',
    ],
)
def test_a_file_that_says_something_else_counts_for_nothing(tmp_path, text):
    folder = tmp_path / "var/lib/nettrades/node"
    folder.mkdir(parents=True)
    (folder / "coordinator.json").write_text(text)
    assert fc.joined(tmp_path, tmp_path / "home") == ""


# -----------------------------------------------------------------------------
# What the DNS server says
# -----------------------------------------------------------------------------
NAME = "_nettrades._tcp.example.org"


def test_the_record_that_counts_first_is_taken():
    asked = fc.question(NAME, 7)
    said = _reply(
        asked, (20, 0, 443, "b.example.org"), (10, 5, 8443, "A.example.org"),
        (10, 1, 8443, "c.example.org"),
    )  # fmt: skip
    assert fc.answer(said, 7, NAME) == "a.example.org:8443"


def test_answers_that_do_not_belong_to_the_question_count_for_nothing():
    asked = fc.question(NAME, 7)
    one = (0, 0, 8443, "a.example.org")
    assert fc.answer(_reply(asked, one), 8, NAME) == ""
    assert fc.answer(_reply(asked, one), 7, "_nettrades._tcp.other.org") == ""
    assert fc.answer(_reply(asked, one, flags=0x0180), 7, NAME) == ""  # a question
    assert fc.answer(_reply(asked, one, flags=0x8183), 7, NAME) == ""  # no such name
    assert fc.answer(_reply(asked), 7, NAME) == ""


@pytest.mark.parametrize("host", ["", "a b.org", "$(id).org", "a\nb.org", "-x.org"])
def test_a_host_that_is_not_a_name_is_never_shown(host):
    asked = fc.question(NAME, 7)
    assert fc.answer(_reply(asked, (0, 0, 8443, host)), 7, NAME) == ""


def test_a_broken_answer_ends_the_search_and_not_the_program():
    whole = _reply(fc.question(NAME, 7), (0, 0, 8443, "a.example.org"))
    for end in range(len(whole)):
        assert fc.answer(whole[:end], 7, NAME) == ""
    # A name that points to itself.
    loop = whole[:12] + b"\xc0\x0c" + whole[14:]
    assert fc.answer(loop, 7, NAME) == ""


@pytest.fixture
def dns(tmp_path):
    """A DNS server that knows one record, and this computer's settings."""
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    asked = []

    def serve():
        while True:
            try:
                data, back = server.recvfrom(4096)
            except OSError:
                return
            name, _ = fc._read_name(data, 12)
            asked.append(name)
            records = [(0, 0, 8443, "ai.example.org")] if name == NAME else []
            server.sendto(_reply(data, *records), back)

    threading.Thread(target=serve, daemon=True).start()
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/resolv.conf").write_text(
        "# made by hand\nnameserver nonsense\nnameserver 127.0.0.1\n"
        "search old.org\nsearch branch.example.org example.org. $(id).org\n"
    )
    yield server.getsockname()[1], asked
    server.close()


def _run(root, port):
    env = {**os.environ, "HOME": str(root), "NETTRADES_TEST_DNS_PORT": str(port)}
    env.pop("XDG_DATA_HOME", None)
    return subprocess.run(
        ["python3", str(FINDER), f"--root={root}"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    ).stdout


def test_the_organisations_dns_names_it(tmp_path, dns):
    port, asked = dns
    assert _run(tmp_path, port) == "named\thttps://ai.example.org:8443\n"
    assert asked == ["_nettrades._tcp.branch.example.org", NAME]


def test_what_is_certain_comes_first_and_nobody_is_asked(tmp_path, dns):
    port, asked = dns
    _enrolled(tmp_path / "var/lib/nettrades/node")
    assert _run(tmp_path, port) == f"joined\t{OURS}\n"
    assert asked == []


def test_a_silent_dns_server_costs_seconds_at_most(tmp_path, monkeypatch):
    silent = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    silent.bind(("127.0.0.1", 0))
    (tmp_path / "etc").mkdir()
    names = " ".join(f"d{n}.example.org" for n in range(9))
    (tmp_path / "etc/resolv.conf").write_text(f"nameserver 127.0.0.1\nsearch {names}\n")
    monkeypatch.setattr(fc, "WAIT_SECONDS", 0.1)
    monkeypatch.setattr(fc, "MOST_SECONDS", 0.25)
    begun = fc.time.monotonic()
    assert fc.named(tmp_path, silent.getsockname()[1]) == ""
    assert fc.time.monotonic() - begun < 1
    silent.close()


# -----------------------------------------------------------------------------
# The installer
# -----------------------------------------------------------------------------
@pytest.fixture
def found(setup, tmp_path):
    """The installer on a computer whose NODE has joined a Coordinator."""
    setup.env["HOME"] = str(tmp_path / "home")
    setup.env.pop("XDG_DATA_HOME", None)
    _enrolled(tmp_path / "home/.local/share/nettrades-node")
    return setup


def test_without_a_person_it_stops_before_anything_is_changed(found):
    code, out, changes, made = found("coordinator", "--auto")
    assert code == 1, out
    assert OURS in out and "--another-coordinator=REASON" in out
    assert changes == [] and not made
    assert not (found.root / "deploy/docker/.env").exists()


def test_with_a_reason_it_installs(found):
    code, out, changes, _ = found("coordinator", "--auto", "--another-coordinator=test")
    assert "Nothing was installed" not in out
    assert any(c.startswith("phase-deploy.sh") for c in changes), (code, out)


@pytest.mark.parametrize("word", ["", "because", "test move", "$(id)"])
def test_a_reason_is_one_of_the_list(found, word):
    code, out, changes, made = found("coordinator", f"--another-coordinator={word}")
    assert code == 1 and "needs a reason: public-website" in out
    assert changes == [] and not made


def test_a_coordinator_and_a_worker_are_not_asked(found):
    code, out, changes, _ = found(
        "node", "--auto", "--hub-host=10.0.0.1", "--token-file=t"
    )
    assert code == 0 and OURS not in out, out
    # An installation that is there is repaired and updated as before.
    (found.root / "deploy/docker/.env").write_text("DOMAIN=10.0.0.9\n")
    _, out, changes, _ = found("coordinator", "--auto")
    assert OURS not in out and any(c.startswith("phase-deploy") for c in changes)


def _answered(found, typed):
    """nettrades_other_coordinator at a terminal, with this typed."""
    ours, theirs = pty.openpty()
    script = (
        "set -euo pipefail; SCRIPT_DIR=scripts; source scripts/lib/colors.sh;"
        " source scripts/lib/logging.sh; source scripts/lib/other-coordinator.sh;"
        ' if nettrades_other_coordinator no-such-file; then echo "ON:$ANOTHER_COORDINATOR";'
        " else echo STOPPED; fi"
    )
    os.write(ours, typed.encode())
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=found.root,
        env=found.env,
        stdin=theirs,
        capture_output=True,
        text=True,
        timeout=30,
    )
    os.close(ours)
    os.close(theirs)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def test_the_first_choice_is_the_one_that_is_there(found):
    out = _answered(found, "\n")
    assert "This computer has joined it" in out and out.endswith("STOPPED\n")


def test_the_other_choices_are_the_reasons(found):
    assert _answered(found, "9\nx\n2\n").endswith("ON:public-website\n")
    assert _answered(found, "7\n").endswith("ON:not-ours\n")
