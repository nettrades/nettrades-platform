"""Repeating an installation keeps its data. Only --reset-data deletes it.

Runs the steps of phase-deploy.sh that touch an existing installation, with a
docker of its own that records what it was asked. What --reset-data asks the
person is in test_setup_questions.py.
"""

from __future__ import annotations

import re
import subprocess

import pytest

from conftest import REPO

SOURCE = (REPO / "scripts" / "phase-deploy.sh").read_text(encoding="utf-8")
LIB = REPO / "scripts" / "lib" / "installation-data.sh"

DOCKER = """#!/bin/bash
echo "$*" >> "$CALLS"
case "$*" in
    *"ALTER ROLE"*) exit 9 ;;
    *ir_module_module*)
        # What psql prints for a query that finds base in one of these states.
        [[ "$BASE_STATE" == none || "$*" != *"'$BASE_STATE'"* ]] || echo 1 ;;
    *pg_database*) echo 1 ;;
    *"psql -qX"*) cat >> "$STDIN" ;;
esac
"""


def _between(start, end):
    first = SOURCE.index(start)
    return SOURCE[first : SOURCE.index(end, first)]


@pytest.fixture
def phase(tmp_path):
    """Runs code of the phase; returns what docker was asked."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "docker").write_text(DOCKER)
    (tools / "docker").chmod(0o755)
    (tmp_path / "init-db.sql").write_text("SELECT 1;\n")
    calls, stdin = tmp_path / "calls", tmp_path / "stdin"

    def run(code, base_state="none", **settings):
        calls.write_text("")
        stdin.write_text("")
        for number in range(6):
            (tmp_path / f".phase-{number}-complete").touch()
        env = {"FORCE": "false", "RESET_DATA": "false", "POSTGRES_PASSWORD": "a'b c"}
        r = subprocess.run(
            [
                "bash",
                "-c",
                "set -euo pipefail\n"
                'for l in info success warning error; do eval "log_$l() { echo \\"\\$*\\"; }"; done\n'
                "nettrades_remove_retired_containers() { :; }\n"
                f'source "{LIB}"\n{code}',
            ],
            env={
                "PATH": f"{tools}:/usr/bin:/bin",
                "CALLS": str(calls),
                "STDIN": str(stdin),
                "BASE_STATE": base_state,
                "PROJECT_ROOT": str(tmp_path),
                "DEPLOY_DIR": str(tmp_path),
                "INIT_SQL": str(tmp_path / "init-db.sql"),
                **env,
                **settings,
            },
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        return calls.read_text()

    run.stdin = stdin.read_text
    run.markers = lambda: sorted(p.name[7] for p in tmp_path.glob(".phase-*-complete"))
    return run


# -----------------------------------------------------------------------------
# Stopping the services
# -----------------------------------------------------------------------------
STOP = _between(
    "    # --force repeats this phase:", "    # --- Start PostgreSQL and initialise ---"
)


def test_force_stops_the_services_and_keeps_the_volumes(phase):
    assert phase(STOP, FORCE="true") == "compose down\n"
    # Interrupted now, the phase goes on at the next run.
    assert phase.markers() == ["0", "1", "3", "4", "5"]


def test_reset_data_deletes_the_volumes_of_every_profile(phase):
    calls = phase(STOP, FORCE="true", RESET_DATA="true")
    assert calls == "compose --profile * down --volumes\n"
    # The modules and the monitoring are set up again too.
    assert phase.markers() == ["0", "1", "3"]


def test_a_plain_run_stops_nothing(phase):
    assert phase(STOP) == ""
    assert len(phase.markers()) == 6


def test_reset_data_repeats_the_whole_phase():
    """Also when phase-deploy.sh is started on its own."""
    assert re.search(
        r'^\[\[ "\$RESET_DATA" != true \]\] \|\| FORCE=true$', SOURCE, re.M
    )


# -----------------------------------------------------------------------------
# The databases
# -----------------------------------------------------------------------------
DATABASE = _between(
    "    # Odoo's database is set up once", "    enable_pgcrypto || true"
)


@pytest.mark.parametrize("force", ["true", "false"])
@pytest.mark.parametrize("state", ["installed", "to upgrade"])
def test_an_existing_database_is_left_alone(phase, state, force):
    calls = phase(DATABASE, base_state=state, FORCE=force)
    assert "createdb" not in calls
    assert "-i base" not in calls


@pytest.mark.parametrize("state", ["none", "to install"])
def test_an_unfinished_installation_goes_on(phase, state):
    calls = phase(DATABASE, base_state=state, FORCE="true")
    assert "createdb" not in calls  # it is there, only its modules are not
    assert "-i base" in calls


def test_the_phase_never_drops_a_database():
    assert not re.search(r"^[^#\n]*\b(dropdb|DROP DATABASE)\b", SOURCE, re.M)


def test_the_database_takes_the_password_in_env(phase):
    """.env was written again and the volume is an old one: both fit again."""
    calls = phase("nettrades_set_database_password")
    assert calls.startswith("compose exec -T postgres psql")
    assert "a'b c" not in calls  # no argument, which every user could read
    # psql takes it from the container's environment and quotes it.
    assert phase.stdin() == (
        "\\getenv password POSTGRES_PASSWORD\nALTER ROLE odoo PASSWORD :'password';\n"
    )


def test_the_password_is_set_before_a_service_needs_it():
    order = [
        SOURCE.index(step)
        for step in (
            "    nettrades_compose up -d postgres\n",
            "    wait_for_postgres || {",
            "    nettrades_set_database_password || {",
            "    # Odoo's database is set up once",
        )
    ]
    assert order == sorted(order)


def test_the_database_password_is_not_logged():
    assert not re.search(r"log_\w+ .*\$\{?POSTGRES_PASSWORD\b", SOURCE)
