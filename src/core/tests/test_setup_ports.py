"""The installer looks at the ports of the web address before it starts.

A computer that already runs a web server must be told so at once and by
name, not after half an hour with Docker's "address already in use"
(scripts/lib/ports.sh). The listening programs in these tests are real.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"
DEPLOY = (SCRIPTS / "phase-deploy.sh").read_text()


@pytest.fixture
def listener():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        yield sock


@pytest.fixture
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def shell(tmp_path):
    """Runs a command after ports.sh; `containers` is what docker ps prints."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "docker").write_text('#!/bin/bash\nprintf "%s" "$CONTAINERS"\n')
    # No administrator rights here: ss shows only this user's own programs.
    (stubs / "sudo").write_text("#!/bin/bash\nexit 1\n")
    for stub in stubs.iterdir():
        stub.chmod(0o755)

    def run(command: str, containers: str = "", wait: str = "0", address: str = ""):
        script = (
            'log_error() { echo "ERROR: $*" >&2; }\n'
            f'source "{SCRIPTS}/lib/ports.sh"\n{command}\n'
        )
        env = dict(
            os.environ,
            PATH=f"{stubs}:{os.environ['PATH']}",
            CONTAINERS=containers,
            NETTRADES_PORT_WAIT=wait,
            WEB_BIND_IP=address,
        )
        env.pop("COMPOSE_PROJECT_NAME", None)
        env.pop("DOCKER_CMD", None)
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", script],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    return run


def test_a_free_port_is_free(shell, free_port):
    done = shell(f"nettrades_ports_free {free_port}")
    assert (done.returncode, done.stderr) == (0, "")


def test_the_program_that_has_the_port_is_named(shell, listener):
    port = listener.getsockname()[1]
    done = shell(f"nettrades_ports_free {port}")
    assert done.returncode == 1
    assert f"Port {port} is used by " in done.stderr
    assert f"(process {os.getpid()})" in done.stderr
    assert "Stop that program" in done.stderr


def test_every_port_in_use_is_reported(shell, listener):
    with socket.socket() as second:
        second.bind(("127.0.0.1", 0))
        second.listen()
        ports = [listener.getsockname()[1], second.getsockname()[1]]
        done = shell(f"nettrades_ports_free {ports[0]} {ports[1]}")
    assert done.returncode == 1
    for port in ports:
        assert f"Port {port} is used by" in done.stderr


def test_a_program_that_is_just_stopping_is_waited_for(shell, listener):
    port = listener.getsockname()[1]
    # The first pause closes the port, the way a stopping program does.
    done = shell(
        "nettrades_port_holder() { [[ -e $gone ]] || echo nginx; }\n"
        "gone=$(mktemp -u)\n"
        'sleep() { : > "$gone"; }\n'
        f"nettrades_ports_free {port}",
        wait="30",
    )
    assert (done.returncode, done.stderr) == (0, "")


def test_a_second_run_finds_its_own_containers(shell, listener):
    port = listener.getsockname()[1]
    done = shell(f"nettrades_ports_free {port}", "docker|docker-traefik-1\n")
    assert (done.returncode, done.stderr) == (0, "")


def test_another_applications_container_is_named(shell, listener):
    port = listener.getsockname()[1]
    done = shell(f"nettrades_ports_free {port}", "shop|shop-web-1\n")
    assert done.returncode == 1
    assert f"Port {port} is used by the container shop-web-1." in done.stderr


def test_a_program_on_another_address_is_not_in_the_way(shell):
    with socket.socket() as other:
        other.bind(("127.0.0.2", 0))
        other.listen()
        port = other.getsockname()[1]
        check = f"nettrades_ports_free {port}"
        assert shell(check).returncode == 1  # NETTRADES wants every address
        assert shell(check, address="127.0.0.1").returncode == 0
        assert shell(check, address="127.0.0.2").returncode == 1


def test_a_program_on_every_address_is_in_the_way_of_one(shell):
    with socket.socket() as every:
        every.bind(("", 0))
        every.listen()
        port = every.getsockname()[1]
        done = shell(f"nettrades_ports_free {port}", address="127.0.0.1")
    assert done.returncode == 1


@pytest.mark.parametrize(
    "published, free",
    [
        ("127.0.0.2:443->80/tcp", True),
        ("127.0.0.1:443->80/tcp", False),
        ("0.0.0.0:443->80/tcp, [::]:443->80/tcp", False),
    ],
)
def test_the_address_of_a_container_counts(shell, published, free):
    done = shell(
        "nettrades_port_holder 443",
        f"shop|shop-web-1|{published}\n",
        address="127.0.0.1",
    )
    assert ("shop-web-1" in done.stdout) is not free


@pytest.mark.parametrize(
    "address, ports",
    [("", ["80:80", "443:443"]), ("10.0.0.5", ["10.0.0.5:80:80", "10.0.0.5:443:443"])],
)
def test_the_web_address_is_on_every_address_or_on_one(address, ports):
    compose = (REPO / "deploy/docker/docker-compose.yaml").read_text()
    written = re.findall(r'- "(\$\{WEB_BIND_IP[^"]*)"', compose)
    filled = subprocess.run(
        ["bash", "-c", "printf '%s\n' " + " ".join(f'"{w}"' for w in written)],
        env=dict(os.environ, WEB_BIND_IP=address),
        capture_output=True,
        text=True,
    )
    assert filled.stdout.split() == ports


def test_phase_2_looks_before_it_downloads_and_before_it_starts():
    check = "nettrades_ports_free 80 443 || exit 1"
    assert DEPLOY.count(check) == 2
    first = DEPLOY.index(check)
    second = DEPLOY.index(check, first + 1)
    fetch = DEPLOY.index("if ! nettrades_fetch_images")
    start = DEPLOY.index("\n    nettrades_compose up -d\n")
    assert first < fetch < second < start
