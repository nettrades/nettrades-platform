# =============================================================================
# FILE: src/core/tests/test_ask_password.py
# PURPOSE:
#   The password for sudo when the Launcher runs the installer (#590): a window
#   of the desktop asks for it, and in a terminal sudo asks as always.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import os
import re
import subprocess

import pytest

from conftest import REPO

ASK = REPO / "scripts" / "ask-password.sh"
SETUP = (REPO / "scripts" / "nettrades-setup.sh").read_text()
KEEP_SUDO = re.search(r"^keep_sudo\(\) \{\n.*?^\}\n", SETUP, re.M | re.S).group()


@pytest.fixture
def programs(tmp_path):
    """A folder of programs, with nothing else but what the scripts need."""

    def add(name, body):
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)

    add.path = tmp_path
    return add


def ask(programs, *arguments, **env):
    return subprocess.run(
        ["/bin/bash", str(ASK), *arguments],
        env={"PATH": str(programs.path), **env},
        capture_output=True,
        text=True,
        timeout=10,
    )


@pytest.mark.parametrize("window", ["zenity", "kdialog", "ssh-askpass"])
def test_the_window_gives_the_password_to_sudo_only(programs, window):
    programs(window, "echo secret")
    answer = ask(programs, DISPLAY=":1")
    assert (answer.returncode, answer.stdout, answer.stderr) == (0, "secret\n", "")
    check = ask(programs, "--check", WAYLAND_DISPLAY="wayland-0")
    assert (check.returncode, check.stdout) == (0, "")


def test_without_a_desktop_or_a_window_it_says_no(programs):
    assert ask(programs, "--check", DISPLAY=":1").returncode == 1
    programs("zenity", "echo secret")
    assert ask(programs, "--check").returncode == 1


def test_a_window_that_is_closed_gives_no_password(programs):
    programs("zenity", "exit 1")
    assert ask(programs, DISPLAY=":1").returncode == 1


@pytest.mark.parametrize("window", [True, False])
def test_the_installer_asks_once_in_the_window_or_in_the_terminal(programs, window):
    log = programs.path / "log"
    programs("sudo", f'[ "$1" = -n ] && exit 1\necho "$* ${{SUDO_ASKPASS:-}}" >> {log}')
    # The function runs as somebody who isn't the administrator.
    body = KEEP_SUDO.replace("$EUID", "1000")
    assert body != KEEP_SUDO
    env = {**os.environ, "PATH": f"{programs.path}:{os.environ['PATH']}"}
    env.pop("SUDO_ASKPASS", None)
    env.pop("NETTRADES_ASK_WINDOW", None)
    if window:
        env["NETTRADES_ASK_WINDOW"] = "1"
    done = subprocess.run(
        [
            "/bin/bash",
            "-euc",
            f"OS=linux SCRIPT_DIR=/scripts\nlog_error() {{ :; }}\n{body}\nkeep_sudo",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert done.returncode == 0, done.stderr
    expected = "--askpass -v /scripts/ask-password.sh\n" if window else "-v \n"
    assert log.read_text() == expected
