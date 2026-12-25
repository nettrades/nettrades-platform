"""An interactive install prints no generated secret.

phase-env.sh generates every password and key into deploy/docker/.env
(mode 600). Its closing summary says where they are, and never shows a
value: a terminal's scroll-back, a screen share or a captured session log
would otherwise hold them all.

The script is run here in a copy of the scripts, without --auto, so that it
prints its closing summary. test_setup_questions.py answers its question.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SECRET_NAME = re.compile(r"PASS|KEY|SECRET|TOKEN")
# Public by design: the other end of a WireGuard tunnel needs it.
PUBLIC = {"WIREGUARD_PUBLIC_KEY"}


def _env_values(path):
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip("'\"")
    return values


def test_an_interactive_install_prints_no_generated_secret(tmp_path):
    shutil.copytree(REPO / "scripts", tmp_path / "scripts")
    (tmp_path / "deploy" / "docker").mkdir(parents=True)
    shutil.copy(REPO / "deploy/docker/.env.example", tmp_path / "deploy/docker")
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "phase-env.sh")],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        env=dict(os.environ, HOME=str(tmp_path), AUTO="false"),
        cwd=tmp_path,
    )
    out = r.stdout + r.stderr
    # On failure, show the end of the output with anything long enough to be
    # a key masked: CI logs are public.
    masked = re.sub(r"[A-Za-z0-9+/_.-]{16,}", "***", out[-2000:])
    assert r.returncode == 0, masked
    env = _env_values(tmp_path / "deploy/docker/.env")
    secrets = {
        k: v
        for k, v in env.items()
        if SECRET_NAME.search(k) and k not in PUBLIC and len(v) >= 12
    }
    assert "LANGGRAPH_API_KEY" in secrets and "POSTGRES_PASSWORD" in secrets
    printed = sorted(k for k, v in secrets.items() if v in out)
    assert printed == [], f"printed: {printed}"
    # The summary still says where they are.
    assert "deploy/docker/.env" in out
