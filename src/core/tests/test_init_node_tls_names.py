"""The NODE certificate is made for this computer, whatever .env says.

The script runs here with a stand-in `docker` that records its arguments.
"""

import re
import shutil
import subprocess

import pytest

from conftest import REPO


@pytest.mark.parametrize(
    ("env", "names"),
    [
        ("", ["127.0.0.1", "localhost"]),
        ("HUB_BIND_IP=127.0.0.1\n", ["127.0.0.1", "localhost"]),
        ("HUB_BIND_IP=10.44.0.1\n", ["10.44.0.1", "127.0.0.1", "localhost"]),
        (
            "HUB_BIND_IP=10.44.0.1\nNODE_TLS_NAMES='ai.example.org,localhost'\n",
            ["ai.example.org", "localhost", "127.0.0.1"],
        ),
    ],
)
def test_the_names_in_the_certificate(tmp_path, env, names):
    done, call = run(tmp_path, env)
    assert done.returncode == 0, done.stderr
    assert re.findall(r"--name (\S+)", call) == names
    assert "--take-over" not in call


def test_taking_over_is_asked_for_by_its_name_only(tmp_path):
    done, call = run(tmp_path / "a", "", "--take-over", "10.44.0.9")
    assert done.returncode == 0, done.stderr
    assert " init --dir /out --ca-dir /ca --take-over --name 10.44.0.9 " in call
    done, call = run(tmp_path / "b", "", "--takeover")
    assert done.returncode == 2 and "unknown option" in done.stderr and call == ""


def run(tmp_path, env, *arguments):
    """The script with these arguments, and what it asked Docker for."""
    scripts, deploy = tmp_path / "scripts", tmp_path / "deploy" / "docker"
    (scripts / "lib").mkdir(parents=True)
    deploy.mkdir(parents=True)
    for name in ("init-node-tls.sh", "lib/key-files.sh"):
        shutil.copy(REPO / "scripts" / name, scripts / name)
    (deploy / ".env").write_text(env)
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/bash\necho "$*" >> {tmp_path}/calls\necho pin\n')
    docker.chmod(0o755)
    done = subprocess.run(
        ["bash", str(scripts / "init-node-tls.sh"), *arguments],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    calls = tmp_path / "calls"
    return done, calls.read_text() if calls.exists() else ""
