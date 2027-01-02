"""How scripts/deploy-staging.sh waits for the services before it judges them.

Only its two functions for that are used, with stand-ins for status.sh and
Docker. The script itself installs the platform, so no test starts it.
"""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "deploy-staging.sh"
FINE = "PASS  containers  17/17 services running\n"
NO_BACKUP = "FAIL  backup      no backup recorded (run: nettrades backup)\n"
RUNS = "postgres running healthy\ntraefik running \ninfra-migrate exited \n"


def _function(name):
    text = SCRIPT.read_text()
    start = text.index(f"\n{name}() {{\n")
    return text[start : text.index("\n}\n", start) + 3]


def _wait(tmp_path, *looks, seconds=3):
    """looks: what status.sh and Docker say each time; the last one stays."""
    tools = tmp_path / "bin"
    tools.mkdir()
    for n, (status, services) in enumerate(looks):
        (tmp_path / f"status-{n}").write_text(status)
        (tmp_path / f"services-{n}").write_text(services)
    last = len(looks) - 1
    look = f"n=$(cat {tmp_path}/n 2>/dev/null || echo 0); ((n > {last})) && n={last}"
    # As the real one: it fails when one line does.
    (tmp_path / "status.sh").write_text(
        f"{look}\ncat {tmp_path}/status-$n\n! grep -q FAIL {tmp_path}/status-$n\n"
    )
    docker = tools / "docker"
    docker.write_text(
        f"#!/bin/bash\n{look}\ncat {tmp_path}/services-$n\n"
        f"echo $((n + 1)) > {tmp_path}/n\n"
    )
    docker.chmod(0o755)
    code = _function("not_ready") + _function("wait_for_stack") + "\nwait_for_stack\n"
    return subprocess.run(
        ["bash", "-uo", "pipefail", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            "PATH": f"{tools}:{os.environ['PATH']}",
            "SCRIPT_DIR": str(tmp_path),
            "DEPLOY_DIR": str(tmp_path),
            "WAIT_S": str(seconds),
            "LOOK_S": "0.2",
        },
    )


def test_a_missing_first_backup_is_not_waited_for(tmp_path):
    r = _wait(tmp_path, (FINE + NO_BACKUP, RUNS), seconds=30)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.startswith("ready after ")


def test_it_waits_until_a_service_has_started(tmp_path):
    starting = RUNS.replace("healthy", "starting")
    r = _wait(tmp_path, (FINE, starting), (FINE, starting), (FINE, RUNS), seconds=30)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "n").read_text().strip() == "3"


@pytest.mark.parametrize(
    "status, services, name",
    [
        ("FAIL  api  /health does not answer\n", RUNS, "api"),
        (FINE, RUNS + "asr running starting\n", "asr"),
        (FINE, RUNS + "asr running unhealthy\n", "asr"),
        (FINE, RUNS + "asr restarting \n", "asr"),
    ],
)
def test_it_says_what_is_not_ready(tmp_path, status, services, name):
    r = _wait(tmp_path, (status, services), seconds=1)
    assert r.returncode == 1
    assert r.stdout == f"not ready: {name}\n"
