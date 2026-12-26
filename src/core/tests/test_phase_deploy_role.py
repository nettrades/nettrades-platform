"""Phase 2 installs what the profile says, whatever else runs here.

scripts/phase-deploy.sh is run with a docker that gives a prepared answer and
an install-node.sh that only writes down how it was called, in a copy of the
scripts, so nothing is installed.
"""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from conftest import REPO

SETUP = (REPO / "scripts" / "nettrades-setup.sh").read_text(encoding="utf-8")
WORKER = {"HUB_HOST": "192.0.2.10", "TOKEN_FILE": "/token"}
NOT_ALLOWED = "permission denied while trying to connect to the docker API"

# An Odoo and a Coordinator are found everywhere they were once looked for.
FOUND = "#!/bin/bash\necho 'NETTRADES nettrades_core 1'\nexit 0\n"
DOCKER = """#!/bin/bash
echo "docker $*" >> "$CALLS"
echo "$DOCKER_SAYS" >&2
exit 1
"""


@pytest.fixture
def phase2(tmp_path):
    project = tmp_path / "platform"
    shutil.copytree(REPO / "scripts", project / "scripts")
    (project / ".nettrades_hub").touch()
    calls = tmp_path / "calls"
    (project / "scripts" / "install-node.sh").write_text(
        'echo "install-node $*" >> "$CALLS"\n'
    )
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name in ("odoo", "pgrep", "nc", "avahi-browse", "psql"):
        (bin_ / name).write_text(FOUND)
        (bin_ / name).chmod(0o755)
    (bin_ / "docker").write_text(DOCKER)
    (bin_ / "docker").chmod(0o755)
    (bin_ / "sudo").write_text('#!/bin/bash\necho "sudo" >> "$CALLS"\nexec "$@"\n')
    (bin_ / "sudo").chmod(0o755)

    def run(*args, says=NOT_ALLOWED, **env):
        calls.write_text("")
        r = subprocess.run(
            ["bash", str(project / "scripts" / "phase-deploy.sh"), "--auto", *args],
            env={
                k: v
                for k, v in os.environ.items()
                if k not in ("DETECTION_MODE", "SUB_HUB_MODE", "PROJECT_ROOT", *WORKER)
            }
            | {
                "PATH": f"{bin_}:{os.environ['PATH']}",
                "CALLS": str(calls),
                "DOCKER_SAYS": says,
            }
            | env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode, r.stdout + r.stderr, calls.read_text()

    return run


@pytest.mark.parametrize("args", [(), ("--force",)])
@pytest.mark.parametrize("mode", [{"DETECTION_MODE": "spoke"}, {}])
def test_a_gpu_worker_is_a_gpu_worker_and_needs_no_docker(phase2, args, mode):
    code, out, calls = phase2(*args, **WORKER, **mode)
    assert code == 0, out
    # It installs programs and a service, so it runs as the administrator.
    asked = "sudo\n" if os.geteuid() else ""
    installed = "install-node --coordinator=192.0.2.10 --token-file=/token\n"
    assert calls == asked + installed


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"DETECTION_MODE": "hub"},
        {"DETECTION_MODE": "coordinator"},
        # An address left over in the environment changes nothing.
        {"DETECTION_MODE": "hub", **WORKER},
        {"SUB_HUB_MODE": "true", **WORKER},
    ],
)
def test_everything_else_is_the_coordinator(phase2, env):
    code, out, calls = phase2(**env)
    # It gets as far as asking Docker, which refuses here.
    assert code == 1
    assert calls == "docker info\n"
    assert "Add yourself to the docker group" in out


def test_an_unknown_mode_is_refused(phase2):
    code, out, calls = phase2(DETECTION_MODE="addon")
    assert code == 1 and "addon" in out and calls == ""


def test_no_right_to_use_docker(phase2):
    code, out, calls = phase2()
    assert code == 1
    assert "sudo usermod -aG docker" in out
    assert "same rights as root" in out
    assert "network" not in calls  # it stops before it changes anything


def test_docker_is_not_running(phase2):
    code, out, _ = phase2(says="Cannot connect to the Docker daemon")
    assert code == 1
    assert "Cannot connect to the Docker daemon" in out
    assert "usermod" not in out


@pytest.mark.parametrize(
    "profile, mode",
    [
        ("node", "spoke"),
        ("spoke", "spoke"),
        ("coordinator", "hub"),
        ("all", "hub"),
        ("hub", "hub"),
        ("deploy", "hub"),
        ("", "unset"),
    ],
)
def test_the_setup_tells_phase_2_the_profile(profile, mode):
    start = SETUP.index("# Phase 2 installs what the profile says")
    step = SETUP[start : SETUP.index("esac", start) + 4]
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'PROFILE="{profile}"\n{step}\necho "${{DETECTION_MODE:-unset}}"',
        ],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
    )
    assert r.stdout.strip() == mode, r.stderr
