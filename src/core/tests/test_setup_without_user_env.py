"""The setup scripts run in a shell that has no $USER or $HOME.

cloud-init, systemd units, `env -i` and some containers start a script
without them. Every phase runs under `set -u`, where reading an unset
variable stops the script half way through its changes. scripts/lib/common.sh,
which every phase loads first, fills them in from the account itself.
"""

from __future__ import annotations

import os
import pwd
import re
import subprocess

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"
ME = pwd.getpwuid(os.getuid())


def _source_common(**env):
    """USER and HOME as a phase sees them after loading common.sh."""
    r = subprocess.run(
        [
            "bash",
            "-c",
            "set -euo pipefail; source scripts/lib/colors.sh;"
            " source scripts/lib/logging.sh; source scripts/lib/common.sh;"
            # A child process sees them too: phases start other scripts.
            ' bash -uc \'printf "%s\\n%s\\n" "$USER" "$HOME"\'',
        ],
        cwd=REPO,
        env={"PATH": os.environ["PATH"], "DOCKER_CMD": "docker", **env},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.splitlines()[-2:]


def test_user_and_home_come_from_the_account_when_unset():
    assert _source_common() == [ME.pw_name, ME.pw_dir]


def test_empty_values_are_filled_in_too():
    assert _source_common(USER="", HOME="") == [ME.pw_name, ME.pw_dir]


def test_values_that_are_set_are_kept():
    assert _source_common(USER="someone", HOME="/srv/someone") == [
        "someone",
        "/srv/someone",
    ]


@pytest.mark.parametrize(
    "script", sorted(p.name for p in SCRIPTS.glob("*.sh")), ids=str
)
def test_scripts_that_read_user_load_common_first(script):
    """A script under `set -u` that reads $USER loads common.sh before it."""
    text = (SCRIPTS / script).read_text(encoding="utf-8")
    code = re.sub(r"(?m)^\s*#.*$", "", text)
    use = re.search(r"\$USER\b|\$\{USER\}", code)
    if not use or not re.search(r"(?m)^\s*set -[a-z]*u", code):
        return
    load = re.search(r'(?m)^\s*(source|\.)\s+"\$SCRIPT_DIR/lib/common\.sh"', code)
    assert load, f"{script} reads $USER but does not load lib/common.sh"
    assert load.start() < use.start(), f"{script} reads $USER before it loads it"
