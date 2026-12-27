"""nettrades-setup.sh checks its command line before it changes anything.

A mistyped command stops with a message and the computer is as it was: no
package installed, no group changed, no service registered, no phase started.

Every test runs a copy of scripts/ in which the phases, install-node.sh and
the commands that change a computer are replaced by ones that only record
their calls. The real script is never started with these options: without the
check, "node" would go straight to the deployment phase.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"
# A user without access to Docker: `docker` always fails, as it does for an
# account outside the docker group.
RECORD = '#!/bin/sh\necho "%s $*" >> "%s"\nexit %d\n'


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "platform"
    shutil.copytree(
        SCRIPTS, root / "scripts", ignore=shutil.ignore_patterns("__pycache__")
    )
    (root / "deploy" / "docker").mkdir(parents=True)
    (root / "deploy" / "docker" / ".env.example").write_text("DOMAIN=example.org\n")
    calls = tmp_path / "calls"
    calls.write_text("")
    for p in [*root.glob("scripts/phase-*.sh"), root / "scripts" / "install-node.sh"]:
        p.write_text(RECORD % (p.name, calls, 0))
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, code in {
        "docker": 1,
        "sudo": 0,
        "pkill": 0,
        "ip": 0,
        "usermod": 0,
        "groupadd": 0,
        "chown": 0,
        "powershell.exe": 0,
    }.items():
        (stubs / name).write_text(RECORD % (name, calls, code))
        (stubs / name).chmod(0o755)

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("HUB_HOST", "TOKEN_FILE", "DOCKER_CMD")
    }
    env["PATH"] = f"{stubs}:{env['PATH']}"

    def run(*args, stdin=""):
        proc = subprocess.run(
            ["bash", str(root / "scripts" / "nettrades-setup.sh"), *args],
            cwd=root,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=60,
        )
        # Asking Docker what it can do changes nothing; everything else does.
        changes = [
            c for c in calls.read_text().splitlines() if not c.startswith("docker info")
        ]
        made = (root / ".line-endings-fixed").exists()
        return proc.returncode, proc.stdout + proc.stderr, changes, made

    run.root, run.env = root, env
    return run


@pytest.mark.parametrize(
    "args, message",
    [
        (["node", "--auto"], "requires --hub-host and --token-file"),
        (["node", "--hub-host=10.0.0.1"], "requires --hub-host and --token-file"),
        (["node", "--token-file=t"], "requires --hub-host and --token-file"),
        (["spoke", "--auto"], "requires --hub-host and --token-file"),
        (["cordinator", "--auto"], "Unknown profile: cordinator"),
        (["--phases=0,9"], "Invalid phase: 9"),
        (["--phases=0,,1"], "Invalid phase"),
        (["--auto"], "No profile or --phases specified"),
        (["coordinator", "--bogus"], "Unknown option: --bogus"),
        (["coordinator", "deploy"], "Extra argument: deploy"),
        (["node", "--hub-host=10.0.0.1", "--token=abc"], "process list"),
        (["coordinator", "--interactive", "--auto"], "can't be used together"),
    ],
    ids=lambda v: " ".join(v) if isinstance(v, list) else "",
)
def test_a_wrong_command_changes_nothing(setup, args, message):
    code, out, changes, made_marker = setup(*args)
    assert code == 1, out
    assert message in out
    assert changes == []
    assert not made_marker


@pytest.mark.parametrize("args", [["--help"], ["node", "--help"]], ids=" ".join)
def test_help_asks_for_no_rights(setup, args):
    code, out, changes, made_marker = setup(*args)
    assert code == 0, out
    assert "USAGE" in out
    assert changes == []
    assert not made_marker


def test_validate_config_only_reads(setup):
    env = setup.root / "deploy" / "docker" / ".env"
    env.write_text("DOMAIN=ai.example.org\r\n")  # copied over from Windows
    code, out, changes, made_marker = setup("--validate-config")
    assert code == 0, out
    assert "DOMAIN validation passed: ai.example.org\n" in out
    assert changes == []
    assert not made_marker


def test_a_correct_node_command_reaches_its_phase(setup):
    code, out, changes, made_marker = setup(
        "node", "--auto", "--hub-host=10.0.0.1", "--token-file=token.txt"
    )
    assert code == 0, out
    assert [c.split()[0] for c in changes].count("phase-deploy.sh") == 1
    assert made_marker  # the preparation ran, after the check


# -----------------------------------------------------------------------------
# scripts/lib/common.sh: how Docker is called
# -----------------------------------------------------------------------------
def _common(setup, code, *libs):
    root = setup.root
    calls = root.parent / "calls"
    calls.write_text("")
    load = "; ".join(f"source scripts/lib/{lib}" for lib in ("common.sh", *libs))
    proc = subprocess.run(
        ["bash", "-c", f"set -euo pipefail; {load}; {code}"],
        cwd=root,
        env={
            **{k: v for k, v in os.environ.items() if k != "DOCKER_CMD"},
            "PATH": f"{root.parent / 'bin'}:{os.environ['PATH']}",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return calls.read_text().splitlines()


def test_loading_the_library_calls_nothing(setup):
    assert _common(setup, "true") == []


def test_docker_goes_through_sudo_only_when_it_is_used(setup):
    calls = _common(setup, "docker_cmd ps; docker_compose up -d")
    assert calls == [
        "docker info",
        "sudo -n docker info",
        "sudo docker ps",
        "sudo docker compose up -d",
    ]


def test_a_script_started_by_another_inherits_the_choice(setup):
    calls = _common(setup, "docker_cmd ps; bash -c 'docker_cmd images'")
    assert calls[-1] == "sudo docker images"
    assert calls.count("docker info") == 1


def test_the_compose_library_uses_the_same_choice(setup):
    calls = _common(setup, "nettrades_compose ps", "compose-gpu.sh")
    assert calls[-1].startswith("sudo docker compose") and calls[-1].endswith(" ps")


# -----------------------------------------------------------------------------
# Stopping, and starting again
# -----------------------------------------------------------------------------
# As docker compose does it: Ctrl+C is for the program, which cleans up and
# ends in its own way. To bash that looks like any other failure.
CATCHES = """#!/usr/bin/env python3
import signal, sys, time
signal.signal(signal.SIGINT, lambda *_: sys.exit(130))
print("PULLING", flush=True)
time.sleep(60)
"""


def _started(setup, phase):
    """The installer in a process group of its own, as in a terminal, with
    this as its Phase 2."""
    root = setup.root
    (root / "pull.py").write_text(CATCHES)
    (root / "scripts" / "phase-deploy.sh").write_text(phase)
    return subprocess.Popen(
        [
            "bash",
            str(root / "scripts" / "nettrades-setup.sh"),
            *("node", "--auto", "--hub-host=10.0.0.1", "--token-file=token.txt"),
        ],
        cwd=root,
        env=setup.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )


PULLS = (
    'source "$(dirname "$0")/lib/common.sh"\n'
    'nettrades_retry "The download" python3 "$PROJECT_ROOT/pull.py"\n'
    'echo "WENT ON"\n'
)


def _until(proc, word):
    out = ""
    for line in proc.stdout:
        out += line
        if word in line:
            return out
    raise AssertionError(out)


def test_ctrl_c_stops_the_installation(setup):
    proc = _started(setup, PULLS)
    try:
        _until(proc, "PULLING")
        os.killpg(proc.pid, signal.SIGINT)
        out, _ = proc.communicate(timeout=20)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    assert proc.returncode == 130, out
    assert "Trying again" not in out and "WENT ON" not in out
    assert out.count("run the same command again") == 1


def test_two_installations_do_not_run_at_the_same_time(setup):
    proc = _started(setup, PULLS)
    try:
        _until(proc, "PULLING")
        _, _, before, _ = setup("--help")
        code, out, changes, _ = setup("coordinator", "--auto")
        assert code == 1 and "is running already" in out
        assert changes == before
        os.killpg(proc.pid, signal.SIGINT)
        proc.communicate(timeout=20)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    # Once it has stopped, the next one starts at once.
    again = _started(setup, 'echo "PHASE 2 RAN"\n')
    out, _ = again.communicate(timeout=60)
    assert again.returncode == 0 and "PHASE 2 RAN" in out, out
