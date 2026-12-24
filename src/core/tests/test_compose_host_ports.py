"""No two services publish the same host port.

Docker starts the services in order and the second one that asks for a host
port already taken fails with "port is already allocated", so the stack
never comes up. The base compose file is checked alone and with each
overlay, because overlays are started together with it. Host ports written
as ${VARIABLE:-default} are compared by their default, which is what a new
install uses. The staging workflow's fresh install found Keycloak's admin
console and the speech-to-text server both on 127.0.0.1:8081.
"""

import re

import pytest
import yaml

from conftest import REPO

COMPOSE_DIR = REPO / "deploy" / "docker"
BASE = COMPOSE_DIR / "docker-compose.yaml"
OVERLAYS = sorted(p for p in COMPOSE_DIR.glob("docker-compose.*.yaml"))

_VAR = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-([^}]*)\}")


def _host_ports(path):
    """{(host ip, host port): [service, ...]} for one compose file."""
    found = {}
    services = (yaml.safe_load(path.read_text()) or {}).get("services") or {}
    for name, svc in services.items():
        for entry in svc.get("ports") or []:
            if isinstance(entry, dict):
                published = entry.get("published")
                ip = entry.get("host_ip", "0.0.0.0")
                if published is None:
                    continue
                key = (ip, str(published))
            else:
                parts = _VAR.sub(r"\1", str(entry)).split("/")[0].split(":")
                if len(parts) == 1:
                    continue  # container port only: Docker picks a free host port
                ip = parts[0] if len(parts) == 3 else "0.0.0.0"
                key = (ip, parts[-2])
            found.setdefault(key, []).append(name)
    return found


def _clashes(*paths):
    merged = {}
    for p in paths:
        for key, names in _host_ports(p).items():
            merged.setdefault(key[1], []).extend((key[0], n) for n in names)
    out = []
    for port, users in merged.items():
        services = {n for _, n in users}
        ips = {ip for ip, _ in users}
        # Two services on one port clash when they share an address, or
        # when either listens on every address.
        if len(services) > 1 and (len(ips) < len(users) or "0.0.0.0" in ips):
            out.append(f"{port}: {sorted(users)}")
    return out


def test_the_overlays_are_found():
    assert BASE.exists() and OVERLAYS


def test_no_host_port_is_published_twice_in_the_base_file():
    assert _clashes(BASE) == []


@pytest.mark.parametrize("overlay", OVERLAYS, ids=lambda p: p.name)
def test_no_host_port_is_published_twice_with_an_overlay(overlay):
    assert _clashes(BASE, overlay) == []
