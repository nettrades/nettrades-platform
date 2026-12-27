"""The installer gets every image first, once, and doesn't give up at the
first network failure.

Phase 2 downloads and builds all images before it stops or starts anything
(nettrades_fetch_images): during an upgrade the old version keeps running
meanwhile, and a failure leaves nothing half done. A download that fails is
tried again after a pause (nettrades_retry); one name that can't be looked up
for a moment must not end an installation of half an hour.
"""

from __future__ import annotations

import os
import re
import subprocess

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"
DEPLOY = (SCRIPTS / "phase-deploy.sh").read_text()
DOCKERFILE = (REPO / "deploy" / "docker" / "Dockerfile.langgraph").read_text()

# docker, which fails as often as the file `failures` says.
DOCKER = """#!/bin/bash
[[ "$1" == info ]] && exit 0
echo "docker $*" >> "$CALLS"
left=$(cat "$FAILURES")
if (( left > 0 )); then
    echo $((left - 1)) > "$FAILURES"
    echo "dial tcp: lookup registry-1.docker.io: server misbehaving" >&2
    exit 1
fi
"""


@pytest.fixture
def shell(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "docker").write_text(DOCKER)
    (stubs / "sleep").write_text('#!/bin/bash\necho "sleep $1" >> "$CALLS"\n')
    # No graphics card: only the main Compose file.
    (stubs / "nvidia-smi").write_text("#!/bin/bash\nexit 1\n")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    calls, failures = tmp_path / "calls", tmp_path / "failures"

    def run(call, failing=0):
        calls.write_text("")
        failures.write_text(str(failing))
        r = subprocess.run(
            [
                "bash",
                "-euo",
                "pipefail",
                "-c",
                "for f in colors logging common compose-gpu; do"
                f' source "{SCRIPTS}/lib/$f.sh"; done\n{call}',
            ],
            capture_output=True,
            text=True,
            timeout=30,
            env={k: v for k, v in os.environ.items() if k != "DOCKER_CMD"}
            | {
                "PATH": f"{stubs}:{os.environ['PATH']}",
                "CALLS": str(calls),
                "FAILURES": str(failures),
            },
        )
        done = [
            re.sub(r"-f \S+docker-compose", "-f docker-compose", line)
            for line in calls.read_text().splitlines()
        ]
        return r.returncode, r.stdout + r.stderr, done

    return run


PULL = "docker compose -f docker-compose.yaml pull --ignore-buildable --policy missing"
BUILD = "docker compose -f docker-compose.yaml build"


def test_all_images_are_downloaded_then_built(shell):
    assert shell("nettrades_fetch_images")[::2] == (0, [PULL, BUILD])


def test_a_short_network_failure_is_only_a_pause(shell):
    code, out, done = shell("nettrades_fetch_images", failing=2)
    assert code == 0, out
    assert done == [PULL, "sleep 10", PULL, "sleep 30", PULL, BUILD]
    assert "Trying again in 10 seconds" in out
    assert "server misbehaving" in out  # Docker's own words stay visible


def test_a_long_failure_ends_with_an_error(shell):
    code, _, done = shell("nettrades_fetch_images", failing=99)
    assert code != 0
    assert done == [PULL, "sleep 10", PULL, "sleep 30", PULL, "sleep 60", PULL]


def test_retry_hands_on_the_command_as_it_is(shell):
    code, out, done = shell('echo; nettrades_retry "It" printf "%s|" "a b" "*" ""')
    assert (code, out.splitlines()[-1], done) == (0, "a b|*||", [])


def _code(text):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def test_phase_2_gets_the_images_before_it_touches_the_running_stack():
    code = _code(DEPLOY)
    fetched = code.index("nettrades_fetch_images")
    for later in ("docker compose down", "nettrades_compose up"):
        assert fetched < code.index(later), later
    changes = r"compose (?:up|down|stop|restart|rm|kill)\b"
    too_early = [m.group() for m in re.finditer(changes, code[:fetched])]
    assert too_early == []
    assert "docker compose run" not in code  # it would start services unseen
    # Compose builds what it runs. A second build of the same thing under
    # another name takes minutes and is never used.
    assert "docker build" not in code
    assert "up -d --build" not in code


def test_when_it_fails_the_person_learns_what_to_do():
    code = _code(DEPLOY)
    after = code[code.index("nettrades_fetch_images") :][:600]
    assert "run the same command again" in after and "exit 1" in after


def test_a_change_in_the_code_does_not_install_all_libraries_again():
    """Docker repeats every step after the first one whose files changed."""
    code = _code(DOCKERFILE)
    assert code.index("pip install --no-cache-dir -r") < code.index("COPY src/core/ ")
