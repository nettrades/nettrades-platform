"""Phase 2 says why it stops when Docker refuses the person or isn't running.

Phase 0 adds a person to the docker group only when it installs Docker. On a
computer that already had Docker, the group may be missing.
"""

from __future__ import annotations

import os
import subprocess

import pytest

from conftest import REPO

DOCKER = """#!/bin/bash
echo "docker $*" >> "$CALLS"
echo "$DOCKER_SAYS" >&2
exit 1
"""


@pytest.fixture
def phase2(tmp_path):
    (tmp_path / "docker").write_text(DOCKER)
    (tmp_path / "docker").chmod(0o755)
    calls = tmp_path / "calls"

    def run(says):
        r = subprocess.run(
            ["bash", str(REPO / "scripts" / "phase-deploy.sh"), "--auto"],
            env=os.environ
            | {
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "CALLS": str(calls),
                "DOCKER_SAYS": says,
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode, r.stdout + r.stderr, calls.read_text()

    return run


def test_no_right_to_use_docker(phase2):
    code, out, calls = phase2(
        "permission denied while trying to connect to the docker API"
    )
    assert code == 1
    assert "sudo usermod -aG docker" in out
    assert "same rights as root" in out
    assert "network" not in calls  # it stops before it changes anything


def test_docker_is_not_running(phase2):
    code, out, _ = phase2("Cannot connect to the Docker daemon")
    assert code == 1
    assert "Cannot connect to the Docker daemon" in out
    assert "usermod" not in out
