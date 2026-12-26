"""The way back in for Odoo's administrator works, and says so only then."""

from __future__ import annotations

import os
import re
import shutil
import subprocess

import pytest

from conftest import REPO

GOOD = "A-good.password:2026"
# Odoo's answer comes from $SAYS; the script's own text goes to the log.
DOCKER = """#!/bin/bash
[[ "$1" == info ]] && exit 0
echo "ARGS $*" >> "$CALLS"
cat >> "$CALLS"
echo "$SAYS"
exit "${CODE:-0}"
"""


@pytest.fixture
def reset(tmp_path):
    root = tmp_path / "platform"
    shutil.copytree(REPO / "scripts", root / "scripts")
    env_file = root / "deploy" / "docker" / ".env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("ODOO_ADMIN_PASSWORD=old\nDOMAIN=example.org\n")
    stub = tmp_path / "bin" / "docker"
    stub.parent.mkdir()
    stub.write_text(DOCKER)
    stub.chmod(0o755)
    calls = tmp_path / "calls"
    calls.write_text("")

    def run(password, **env):
        base = {k: v for k, v in os.environ.items() if k != "DOCKER_CMD"}
        r = subprocess.run(
            ["bash", str(root / "scripts" / "reset-odoo-admin-password.sh")],
            input=password + "\n",
            env=base
            | {"PATH": f"{stub.parent}:{base['PATH']}", "CALLS": str(calls)}
            | env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return (
            r.returncode,
            r.stdout + r.stderr,
            calls.read_text(),
            env_file.read_text(),
        )

    return run


def test_changed_and_checked(reset):
    code, out, calls, env = reset(GOOD, SAYS="PASSWORD_CHECKED")
    assert code == 0, out
    assert GOOD in env and "DOMAIN=example.org" in env
    # Only on standard input: command lines are readable by every user.
    assert not [c for c in calls.splitlines() if c.startswith("ARGS") and GOOD in c]
    assert GOOD not in out


@pytest.mark.parametrize("answer", [{"SAYS": "refused"}, {"SAYS": "", "CODE": "1"}])
def test_no_success_without_odoos_confirmation(reset, answer):
    code, out, _, env = reset(GOOD, **answer)
    assert code == 1
    assert "SUCCESS" not in out
    assert "ODOO_ADMIN_PASSWORD=old" in env


@pytest.mark.parametrize(
    "password", ["", "short", "with'quote-and-length", "a b c d e f g h"]
)
def test_unusable_passwords_change_nothing(reset, password):
    code, _, calls, env = reset(password, SAYS="PASSWORD_CHECKED")
    assert code == 2
    assert calls == ""
    assert "ODOO_ADMIN_PASSWORD=old" in env


def test_nothing_makes_a_password_that_odoo_refuses():
    """Odoo refuses pgcrypto's hashes, and it reads its own table only."""
    sql = re.compile(
        r"UPDATE\s+res_users\s+SET\s+password|INSERT\s+INTO\s+nettrades_emergency",
        re.I,
    )
    files = [*(REPO / "scripts").rglob("*.sh"), *(REPO / "launcher").glob("*.js")]
    assert len(files) > 80
    assert [p.name for p in files if sql.search(p.read_text("utf-8"))] == []
