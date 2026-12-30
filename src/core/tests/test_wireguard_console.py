"""#626: the private network on the screen, and the server's side of it,
scripts/wireguard-console.py.

The program runs with a real database. A small stand-in for `wg` and `ip` keeps
the interface in a file, with WireGuard's own rule that an address belongs to the
last device that got it. scripts/testing/wireguard-tunnels.sh tries the same
program with real tunnels. Tested here:
  - the devices of the Coordinator come to the interface and leave it, and only
    what is different is changed;
  - devices that somebody added on the server stay, and keep their addresses;
  - after a restart of the server the same devices are there, also while the
    Coordinator is away;
  - what the page says of each, who may see it, and that no private key is in a
    report or an answer.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time

import pytest

import server_orders
import settings
import test_application_keys as keys
import wireguard_peers as wg
from conftest import REPO
from test_application_keys import SERVICE, execute, rows, run, sign_in
from test_wireguard_peers import a_principal, add, infra, pubkey

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
PRIVATE = pubkey()  # any 32 bytes
OPEN = pubkey()
FILE = f"""[Interface]
PrivateKey = {PRIVATE}
ListenPort = 51821
Address = 10.20.0.1/24
PostUp = touch /never
"""


class Computer:
    """In place of the server's network. second: the interface wg-nodes."""

    def __init__(self, name="wg0", port=51821):
        self.up, self.kernel, self.calls, self.given = False, True, [], ""
        self.address, self.peers = "10.10.10.1/24", {}
        self.name, self.port, self.second, self.taken = name, port, None, False

    def run(self, *command, given=None):
        if self.second and self.second.name in command:
            return self.second.run(*command, given=given)
        self.calls.append(command)
        what = " ".join(command)
        if what == "wg genkey":
            return pubkey() + "\n"
        if what.startswith("ip link set") and self.taken:
            raise self.failed("no_answer", "RTNETLINK answers: Address already in use")
        if what.startswith("ip link add"):
            if not self.kernel:
                raise self.failed("no_answer", "Unknown device type.")
            self.up, self.peers, self.address = True, {}, None
        elif what.startswith("ip link delete"):
            self.up = False
        elif what.startswith("wg setconf"):
            self.given = given
        elif what.startswith("ip address add"):
            self.address = command[3]
        elif what.startswith("ip -json"):
            local, _, size = self.address.partition("/")
            return json.dumps([{"addr_info": [{"local": local, "prefixlen": size}]}])
        elif what == f"wg show {self.name} dump":
            lines = [f"{PRIVATE}\t{OPEN}\t{self.port}\toff"]
            for key, p in self.peers.items():
                nets = ",".join(p["allowed"]) or "(none)"
                lines.append(f"{key}\tshared\t(none)\t{nets}\t{p['seen']}\t0\t0\toff")
            return "\n".join(lines) + "\n"
        elif what.startswith(f"wg set {self.name}"):
            self.set(list(command[3:]))
        return ""

    def set(self, words):
        while words:
            _, key, action = words.pop(0), words.pop(0), words.pop(0)
            if action == "remove":
                self.peers.pop(key, None)
                continue
            nets = words.pop(0).split(",")
            for other in self.peers.values():
                other["allowed"] = [n for n in other["allowed"] if n not in nets]
            self.peers.setdefault(key, {"seen": 0})["allowed"] = nets

    @property
    def changes(self):
        return [c for c in self.calls if c[:2] == ("wg", "set")]


class Server:
    def __init__(self, tmp_path, dsn, monkeypatch):
        self.dsn, self.net, self.away, self.said = dsn, Computer(), False, []
        credentials = tmp_path / "credentials"
        credentials.mkdir()
        (credentials / "wg0.conf").write_text(FILE)
        monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials))
        self.file = credentials / "wg0.conf"
        path = REPO / "scripts" / "wireguard-console.py"
        spec = importlib.util.spec_from_file_location("wireguard_console", path)
        m = self.program = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.STATE = tmp_path / "state"
        self.computers = self.net.second = Computer("wg-nodes", 51820)
        m.run = self.net.run
        m.is_there = lambda name="wg0": (
            self.net.up if name == "wg0" else self.computers.up
        )
        self.net.failed = self.computers.failed = m.Failed
        monkeypatch.setattr(m.subprocess, "run", self.compose)
        monkeypatch.setattr(sys, "argv", ["wireguard-console.py"])

    def compose(self, command, *, input, **_):
        """scripts/compose.sh exec -T langgraph-server python server_console.py"""
        assert command[-3:] == ["python", "server_console.py", "wireguard"]
        if self.away:
            return subprocess.CompletedProcess(command, 1, "", "no such service")
        self.said.append(input)
        report = wg.read_report(input.encode())
        answer = run(self.dsn, lambda p: wg.exchange(p, report))
        return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")

    def come(self, returns=0):
        self.net.calls.clear()
        self.computers.calls.clear()
        assert self.program.main() == returns
        return self.look()

    def look(self, q=""):
        return run(self.dsn, lambda p: wg.screen(p, q))

    def states(self):
        return {p["name"]: p["state"] for p in self.look()["peers"]}


@pytest.fixture
def server(tmp_path, infra, monkeypatch):
    monkeypatch.delenv("NETTRADES_WG_ENDPOINT", raising=False)
    monkeypatch.delenv("NETTRADES_WG_SERVER_PUBLIC_KEY", raising=False)
    monkeypatch.setenv("NETTRADES_WEB_URL", "https://coordinator.example")
    made = Server(tmp_path, infra, monkeypatch)
    made.net.up = True
    return made


def switch(dsn, on):
    """The network for computers, as an administrator does it on the page."""
    run(dsn, lambda p: settings.change(p, wg.COMPUTERS_ON, on, changed_by="ada"))


def a_node(dsn, key="nk-1"):
    execute(
        dsn,
        "INSERT INTO nettrades_node_credential (node_key, public_key, endpoint)"
        f" VALUES ('{key}', 'k', 'x')",
    )
    return key


def add_node(dsn, node, **more):
    return run(
        dsn,
        lambda p: wg.add_peer(
            p, name=node, public_key=pubkey(), node_key=node, changed_by="ada", **more
        ),
    )


def revoke(dsn, peer):
    run(dsn, lambda p: wg.revoke_peer(p, peer["peer_id"], changed_by="ada"))


def test_devices_come_and_go_and_the_others_are_not_touched(server, infra):
    ada = a_principal(infra)
    first, second = add(infra, ada, name="one"), add(infra, ada, name="two")
    assert server.states() == {"one": "waits", "two": "waits"}
    server.come()
    assert server.states() == {"one": "on", "two": "on"}
    assert server.net.peers[first["public_key"]]["allowed"] == ["10.10.10.2/32"]
    # Nothing is different: nothing is changed, and one visit is enough.
    server.said.clear()
    server.come()
    assert server.net.changes == [] and len(server.said) == 1
    revoke(infra, first)
    assert server.look()["leaving"] == 1
    third = add(infra, ada, name="three")  # it gets the address of the first
    assert third["address"] == first["address"]
    seen = server.come()
    assert seen["leaving"] == 0 and server.states() == {"three": "on", "two": "on"}
    assert set(server.net.peers) == {second["public_key"], third["public_key"]}
    assert server.net.peers[third["public_key"]]["allowed"] == ["10.10.10.2/32"]
    assert not any(second["public_key"] in c for c in server.net.changes)


def test_devices_that_were_added_on_the_server_stay(server, infra):
    by_hand = pubkey()
    server.net.set(["peer", by_hand, "allowed-ips", "10.10.10.2/32"])
    ada = a_principal(infra)
    unlucky = add(infra, ada, name="unlucky")  # the server hasn't come yet
    assert unlucky["address"] == "10.10.10.2"
    seen = server.come()
    assert seen["by_hand"] == 1 and server.states() == {"unlucky": "refused"}
    assert server.net.peers[by_hand]["allowed"] == ["10.10.10.2/32"]
    server.said.clear()
    server.come()
    assert len(server.said) == 1 and server.states() == {"unlucky": "refused"}
    # From now on the Coordinator knows which addresses are taken.
    revoke(infra, unlucky)
    lucky = add(infra, ada, name="lucky")
    assert lucky["address"] == "10.10.10.3"
    server.come()
    assert server.states() == {"lucky": "on"} and by_hand in server.net.peers


def test_after_a_restart_the_same_devices_are_there(server, infra, capsys):
    ada = a_principal(infra)
    kept, gone = add(infra, ada, name="kept"), add(infra, ada, name="gone")
    server.come()
    revoke(infra, gone)
    server.come()
    server.net.up, server.away = False, True
    assert server.come(returns=1)["peers"][0]["name"] == "kept"
    assert "didn't answer" in capsys.readouterr().err
    assert set(server.net.peers) == {kept["public_key"]}
    # As its file says, without the lines that aren't for wg.
    assert server.net.address == "10.20.0.1/24"
    assert PRIVATE in server.net.given and "ListenPort = 51821" in server.net.given
    assert "Address" not in server.net.given and "PostUp" not in server.net.given
    server.away = False
    server.come()
    assert server.states() == {"kept": "on"}


def test_a_device_that_the_coordinator_no_longer_knows_leaves(server, infra):
    """For example, a backup was restored that is older than the device."""
    add(infra, a_principal(infra))
    server.come()
    execute(infra, "DELETE FROM nettrades_wireguard_change")
    execute(infra, "DELETE FROM nettrades_wireguard_peer")
    server.come()
    assert server.net.peers == {}


@pytest.mark.parametrize(
    "fault, why", [("file", "no_file"), ("kernel", "no_wireguard")]
)
def test_why_there_is_no_network(server, fault, why):
    server.net.up = False
    if fault == "file":
        server.file.unlink()
    else:
        server.net.kernel = False
    seen = server.come(returns=1)
    assert (seen["why"], seen["running"]) == (why, False)


def test_half_an_interface_is_not_left(server):
    server.net.up = False
    do = server.net.run

    def fails(*command, given=None):
        if command[:2] == ("wg", "setconf"):
            raise server.program.Failed("no_answer", "Unable to parse")
        return do(*command, given=given)

    server.program.run = fails
    assert server.come(returns=1)["why"] == "not_made"
    assert server.net.up is False


@pytest.mark.parametrize(
    "answer",
    [
        {"peers": [{"key": "--help", "allowed": ["10.10.10.2/32"]}], "remove": []},
        {"peers": [{"key": OPEN, "allowed": ["0.0.0.0/0"]}], "remove": []},
        {"peers": [{"key": OPEN, "allowed": ["8.8.8.0/24"]}], "remove": []},
        {"peers": [{"key": OPEN, "allowed": []}], "remove": []},
        {"peers": [], "remove": ["-x"]},
        {"peers": [], "remove": [], "computers": {"address": "8.8.8.1/24"}},
        {
            "peers": [],
            "remove": [],
            "computers": {
                "address": "10.100.0.1/16",
                "peers": [{"key": "--x", "allowed": ["10.100.0.2/32"]}],
                "remove": [],
            },
        },
        {},
    ],
)
def test_the_server_looks_at_the_answer_too(server, infra, monkeypatch, answer):
    add(infra, a_principal(infra))
    server.come()
    there = dict(server.net.peers)
    done = subprocess.CompletedProcess([], 0, json.dumps(answer), "")
    monkeypatch.setattr(server.program.subprocess, "run", lambda *_, **__: done)
    server.net.calls.clear()
    assert server.program.main() == 1
    assert server.net.changes == [] and server.net.peers == there


def test_what_the_page_says(server, infra, monkeypatch):
    ada = a_principal(infra)
    laptop = add(infra, ada, name="Laptop")
    add(infra, ada, name="Phone")
    assert server.look()["reported_at"] is None
    server.come()
    server.net.peers[laptop["public_key"]]["seen"] = int(time.time())
    seen = server.come()
    assert [p["name"] for p in seen["peers"]] == ["Phone", "Laptop"]
    assert [bool(p["seen"]) for p in seen["peers"]] == [False, True]
    assert seen["peers"][0]["belongs_to"] == "Uma" and seen["count"] == 2
    assert seen["endpoint"] == "coordinator.example:51821"
    assert seen["server_public_key"] == OPEN and seen["running"]
    for q, names in {"lap": ["Laptop"], "10.10.10.3": ["Phone"], "%": []}.items():
        assert [p["name"] for p in server.look(q)["peers"]] == names
    assert len(server.look("UMA")["peers"]) == 2
    monkeypatch.setattr(wg, "SHOWN", 1)
    seen = server.look()
    assert (len(seen["peers"]), seen["count"]) == (1, 2)
    execute(
        infra,
        "UPDATE nettrades_wireguard_server SET reported_at = now() - interval '1 h'",
    )
    assert server.look()["silent"]
    # The keys that are only the server's.
    assert PRIVATE not in "".join(server.said) and "shared" not in "".join(server.said)


def test_the_network_is_the_one_of_the_interface(server, infra):
    server.net.address = "10.20.0.1/16"
    server.come()
    made = add(infra, a_principal(infra))
    assert made["address"] == "10.20.0.2"
    server.come()
    assert server.look()["subnet"] == "10.20.0.0/16"


def test_computers_have_a_network_of_their_own(server, infra):
    laptop = add(infra, a_principal(infra), name="laptop")
    old = add_node(infra, a_node(infra, "nk-0"))
    assert old["address"] == "10.10.10.3"  # as long as there is one network
    server.come()
    assert not server.computers.up and server.look()["computers"]["on"] is False

    switch(infra, 1)
    with pytest.raises(wg.Conflict, match="in a minute"):
        add_node(infra, a_node(infra))
    seen = server.come()["computers"]
    assert server.computers.up and server.computers.address == "10.100.0.1/16"
    assert "ListenPort = 51820" in server.computers.given
    assert seen["running"] and seen["endpoint"] == "coordinator.example:51820"
    node = add_node(infra, "nk-1")
    # Whoever looks after a computer that hasn't joined yet
    worker = add(infra, laptop["principal_id"], name="worker", network="computers")
    assert [node["address"], worker["address"]] == ["10.100.0.2", "10.100.0.3"]
    server.come()
    assert set(server.computers.peers) == {node["public_key"], worker["public_key"]}
    # The two never meet, and nobody was moved.
    assert set(server.net.peers) == {laptop["public_key"], old["public_key"]}
    networks = {p["name"]: p["network"] for p in server.look()["peers"]}
    assert networks == {
        "laptop": "people", "nk-0": "people", "nk-1": "computers", "worker": "computers"
    }  # fmt: skip
    assert wg.info_of(node["address"], report_of(infra))["subnet"] == "10.100.0.0/16"
    for network, key in (("people", laptop), ("computers", node)):
        conf = run(infra, lambda p, n=network: wg.render_peers(p, n))
        assert key["public_key"] in conf and conf.count("[Peer]") == 2

    revoke(infra, node)
    server.come()
    assert set(server.computers.peers) == {worker["public_key"]}


def report_of(dsn):
    return run(dsn, wg.last_report)


def test_switched_off_and_on_again_computers_connect_as_before(server, infra):
    switch(infra, 1)
    server.come()
    node = add_node(infra, a_node(infra))
    server.come()
    key = server.computers.given
    switch(infra, 0)
    seen = server.come()
    assert not server.computers.up and seen["computers"]["count"] == 1
    assert server.states() == {"nk-1": "off"}
    with pytest.raises(wg.Conflict, match="switched off"):
        add(infra, a_principal(infra), network="computers")
    server.come()
    assert server.computers.calls == [], "it is asked about once"
    switch(infra, 1)
    server.come()
    assert (
        server.computers.given == key
    ), "another key: each computer needs new settings"
    assert server.computers.peers[node["public_key"]]["allowed"] == ["10.100.0.2/32"]
    file = server.program.STATE / "wg-nodes.key"
    assert file.stat().st_mode & 0o777 == 0o600
    assert not any(file.read_text().strip() in said for said in server.said)


def test_after_a_restart_the_computers_are_there_too(server, infra):
    switch(infra, 1)
    server.come()
    node = add_node(infra, a_node(infra))
    server.come()
    server.net.up = server.computers.up = False
    server.away = True
    server.come(returns=1)
    assert server.computers.up and set(server.computers.peers) == {node["public_key"]}


def test_without_the_second_network_the_first_goes_on(server, infra):
    add(infra, a_principal(infra), name="laptop")
    switch(infra, 1)
    server.computers.taken = True
    seen = server.come()
    assert seen["computers"]["why"] == "port_taken" and not server.computers.up
    assert seen["running"] and server.states() == {"laptop": "on"}
    server.said.clear()
    server.come()
    assert len(server.said) == 1, "it is tried once a minute"
    server.computers.taken = False
    assert server.come()["computers"]["why"] is None and server.computers.up


@pytest.mark.parametrize("subnet", ["10.10.0.0/16", "8.8.8.0/24", "nonsense"])
def test_a_wrong_subnet_for_computers(server, infra, monkeypatch, subnet):
    add(infra, a_principal(infra), name="laptop")
    switch(infra, 1)
    monkeypatch.setenv("NETTRADES_WG_NODES_SUBNET", subnet)
    with pytest.raises(wg.Invalid, match="NETTRADES_WG_NODES_SUBNET"):
        server.come()  # the page says it
    assert len(server.net.peers) == 1 and not server.computers.up


def test_a_device_cannot_take_the_other_network(server, infra):
    switch(infra, 1)
    server.come()
    with pytest.raises(wg.Conflict, match="10.100.0.0/16"):
        add(infra, a_principal(infra), allowed_ips=["10.100.0.0/24"])
    with pytest.raises(wg.Conflict, match="10.10.10.0/24"):
        add_node(infra, a_node(infra), allowed_ips=["10.10.10.0/28"])


def test_a_program_from_before_says_nothing_of_a_second_network(server, infra):
    old = {"interface": None, "why": "no_file", "peers": [], "refused": []}
    report = wg.read_report(json.dumps(old).encode())
    answer = run(infra, lambda p: wg.exchange(p, report))
    assert answer == {"peers": [], "remove": [], "computers": None}
    assert server.look()["computers"]["running"] is False


def test_who_may_see_it_and_who_it_can_be_for(coordinator):
    client, dsn = coordinator
    admin, _ = sign_in(client, dsn, "ada", "admin")
    auditor, _ = sign_in(client, dsn, "aud", "auditor")
    member, mia = sign_in(client, dsn, "mia", "member")
    execute(
        dsn,
        "INSERT INTO nettrades_node_credential (node_key, public_key, endpoint)"
        " VALUES ('nk-1', 'k', 'https://10.0.0.7:8443'), ('nk-2', 'k', 'x')",
    )
    execute(
        dsn,
        "UPDATE nettrades_node_credential SET revoked_at = now()"
        " WHERE node_key = 'nk-2'",
    )
    screen, owners = "/api/wireguard/screen", "/api/wireguard/owners"
    assert client.get(screen).status_code == 401
    assert client.get(screen, headers=member).status_code == 403
    assert client.get(screen, headers=auditor).json()["may_change"] is False
    assert client.get(screen, headers=admin).json()["may_change"] is True
    assert client.get(screen, headers=SERVICE).json()["may_change"] is True
    operator, _ = sign_in(client, dsn, "olu", "operator")
    seen = client.get(screen, headers=operator).json()
    assert (seen["may_change"], seen["may_switch"]) == (True, False)
    assert client.get(screen, headers=admin).json()["may_switch"] is True
    assert client.get(owners, headers=auditor).status_code == 403
    found = client.get(owners, headers=admin, params={"q": "nk-"}).json()["owners"]
    assert [o["node_key"] for o in found] == ["nk-1"]
    name = rows(
        dsn, "SELECT display_name FROM nettrades_principal WHERE principal_id = %s", mia
    )[0][0]
    found = client.get(owners, headers=admin, params={"q": name}).json()["owners"]
    assert mia in [o.get("principal_id") for o in found]


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"[]",
        b'{"interface": null, "why": null, "peers": [{"key": "x"}], "refused": []}',
        b'{"interface": {"public_key": "x", "port": 1, "address": null},'
        b' "why": null, "peers": [], "refused": []}',
        b'{"interface": null, "why": null, "peers": [], "refused": [],'
        b' "computers": {"interface": null, "why": 1, "peers": [], "refused": []}}',
        b" " * (wg.MAX_REPORT + 1),
    ],
)
def test_what_is_no_report(raw):
    with pytest.raises(server_orders.Invalid):
        wg.read_report(raw)


def test_what_only_reads_leaves_nothing_behind(tmp_path):
    """wireguard-manager.sh list and status, on a server that it never set up."""
    text = (REPO / "scripts/wireguard-manager.sh").read_text()
    assert text.count("[[ $EUID -ne 0 ]]") == 1
    script = tmp_path / "manager.sh"
    script.write_text(text.replace("[[ $EUID -ne 0 ]]", "false"))
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("wg", "wg-quick", "iptables", "ip", "sysctl"):
        (tools / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "{tmp_path}/ran"\n')
        (tools / name).chmod(0o755)
    folder = tmp_path / "server"
    env = {
        "PATH": f"{tools}:/usr/bin:/bin",
        "WG_CONFIG_DIR": f"{folder}/etc",
        "WG_CLIENTS_DIR": f"{folder}/clients",
        "LOG_DIR": f"{folder}/log",
        "BACKUP_DIR": f"{folder}/backup",
    }
    for command in ("list", "status"):
        done = subprocess.run(
            ["bash", str(script), command], env=env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
    assert not folder.exists()
    ran = set((tmp_path / "ran").read_text().splitlines())
    assert ran == {"iptables -L FORWARD -n", "wg show wg0"}, ran
