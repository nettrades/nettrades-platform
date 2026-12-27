"""The password of Prometheus, as Phase 2 writes it for Prometheus and Grafana.

phase-env.sh makes the password. Phase 2 gives Prometheus only its bcrypt hash
and Grafana the password itself. Without a password of its own, or without
bcrypt, the phase stops and says what to do. The test runs that part of
phase-deploy.sh, with a stand-in for bcrypt that keeps what it was given.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
PHASE = (REPO / "scripts" / "phase-deploy.sh").read_text()


BCRYPT = """import base64
def gensalt(): return b"$2b$12$"
def hashpw(password, salt): return salt + base64.b64encode(password)
"""


def part(begin: str, end: str) -> str:
    return PHASE[PHASE.index(begin) : PHASE.index(end, PHASE.index(begin))]


SCRIPT = (
    """set -euo pipefail
log_step() { :; }
log_info() { :; }
log_success() { :; }
log_error() { echo "ERROR: $*"; }
"""
    + part("    BCRYPT_PY=", "\n    # ----")
    + part(
        '    GRAFANA_DATASOURCES_DIR="$DEPLOY_DIR',
        "    # --force repeats this phase: the services stop",
    )
)


def phase(tmp_path, password, python=sys.executable):
    (tmp_path / "bcrypt.py").write_text(BCRYPT)
    venv = tmp_path / "venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").write_text(f'#!/bin/sh\nexec {python} "$@"\n')
    (venv / "python").chmod(0o755)
    env = {
        "PATH": os.environ["PATH"],
        "VENV_DIR": str(tmp_path / "venv"),
        "DEPLOY_DIR": str(tmp_path),
        "PYTHONPATH": str(tmp_path),
    }
    if password is not None:
        env["PROMETHEUS_PASSWORD"] = password
    return subprocess.run(
        ["bash", "-c", SCRIPT],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    "password", ["Vq7-long_and.random", 'it\'s $HOME "x" #1: \\ {a}']
)
def test_prometheus_gets_the_hash_and_grafana_the_password(tmp_path, password):
    run = phase(tmp_path, password)
    assert run.returncode == 0, run.stdout + run.stderr
    text = (tmp_path / "prometheus" / "web.yml").read_text()
    assert password not in text
    stored = yaml.safe_load(text)["basic_auth_users"]["admin"]
    assert stored == "$2b$12$" + base64.b64encode(password.encode()).decode()
    source = tmp_path / "grafana-datasources" / "datasources.yaml"
    grafana = yaml.safe_load(source.read_text())["datasources"][0]
    assert grafana["secureJsonData"]["basicAuthPassword"] == password
    assert password not in run.stdout + run.stderr


def test_running_the_phase_again_leaves_one_file(tmp_path):
    folder = tmp_path / "grafana-datasources"
    folder.mkdir()
    (folder / "datasources.yaml").write_text("of the last time")
    (folder / "datasources.yaml.bak.20261201_020000").write_text("older")
    (folder / "mine.yaml").write_text("an administrator's own")
    assert phase(tmp_path, "Vq7-long_and.random").returncode == 0
    assert sorted(p.name for p in folder.iterdir()) == ["datasources.yaml", "mine.yaml"]
    assert "Vq7-long_and.random" in (folder / "datasources.yaml").read_text()


@pytest.mark.parametrize("password", [None, "", "changeit", "admin"])
def test_without_a_password_of_its_own_the_phase_stops(tmp_path, password):
    run = phase(tmp_path, password)
    assert run.returncode == 1
    assert "phase-env.sh" in run.stdout
    assert not (tmp_path / "prometheus").exists()


def test_without_bcrypt_the_phase_stops(tmp_path):
    run = phase(tmp_path, "Vq7-long_and.random", python="false")
    assert run.returncode == 1
    assert "pip install bcrypt" in run.stdout
    assert not (tmp_path / "prometheus").exists()
