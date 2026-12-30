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
    for file in ("deploy/docker/.env.example", "deploy/docker/catalogue.json"):
        shutil.copy(REPO / file, tmp_path / "deploy/docker")
    (tmp_path / "launcher").mkdir()
    shutil.copy(REPO / "launcher/model-catalog.json", tmp_path / "launcher")
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "phase-env.sh")],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        env=dict(
            os.environ,
            HOME=str(tmp_path),
            AUTO="false",
            NETTRADES_INSTALL_MODULES="models,scanner",
            ENVIRONMENT="production",
        ),
        cwd=tmp_path,
    )
    out = r.stdout + r.stderr
    # On failure, show the end of the output with anything long enough to be
    # a key masked: CI logs are public.
    masked = re.sub(r"[A-Za-z0-9+/_.-]{16,}", "***", out[-2000:])
    assert r.returncode == 0, masked
    env = _env_values(tmp_path / "deploy/docker/.env")
    secrets = {k: v for k, v in env.items() if SECRET_NAME.search(k) and len(v) >= 12}
    assert "LANGGRAPH_API_KEY" in secrets and "POSTGRES_PASSWORD" in secrets
    printed = sorted(k for k, v in secrets.items() if v in out)
    assert printed == [], f"printed: {printed}"
    assert env["ENVIRONMENT"] == "production"
    # The choice of modules is in it from the start, and no half file is left.
    assert env["COMPOSE_PROFILES"] == "models,scanner"
    folder = tmp_path / "deploy/docker"
    assert not (folder / ".env.new").exists()
    assert (folder / ".env").stat().st_mode & 0o777 == 0o600
    # The summary still says where they are.
    assert "deploy/docker/.env" in out


def test_an_installation_that_is_interrupted_leaves_no_half_env(tmp_path):
    shutil.copytree(REPO / "scripts", tmp_path / "scripts")
    (tmp_path / "deploy" / "docker").mkdir(parents=True)
    for file in ("deploy/docker/.env.example", "deploy/docker/catalogue.json"):
        shutil.copy(REPO / file, tmp_path / "deploy/docker")
    (tmp_path / "launcher").mkdir()
    shutil.copy(REPO / "launcher/model-catalog.json", tmp_path / "launcher")
    # It stops while the values are written: this model isn't one there is.
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "phase-env.sh")],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=300,
        env=dict(
            os.environ, HOME=str(tmp_path), AUTO="true", NETTRADES_MODEL="no-such"
        ),
        cwd=tmp_path,
    )
    assert r.returncode != 0
    assert not (tmp_path / "deploy/docker/.env").exists()


def test_new_secrets_leave_the_administrators_choices(tmp_path):
    """--regenerate-secrets makes an .env again. What isn't a secret stays."""
    shutil.copytree(REPO / "scripts", tmp_path / "scripts")
    docker = tmp_path / "deploy" / "docker"
    docker.mkdir(parents=True)
    for file in ("deploy/docker/.env.example", "deploy/docker/catalogue.json"):
        shutil.copy(REPO / file, docker)
    (tmp_path / "launcher").mkdir()
    shutil.copy(REPO / "launcher/model-catalog.json", tmp_path / "launcher")
    (docker / ".env").write_text(
        "DOMAIN=192.0.2.7\nADMIN_EMAIL=ada@example.org\nENVIRONMENT=production\n"
        "WEB_BIND_IP=192.0.2.7\nPOSTGRES_PASSWORD=before-before\n"
    )
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "phase-env.sh")],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=300,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "AUTO": "true",
            "FORCE": "true",
            "REGENERATE_SECRETS": "true",
        },
        cwd=tmp_path,
    )
    assert r.returncode == 0
    env = _env_values(docker / ".env")
    assert env["DOMAIN"] == env["WEB_BIND_IP"] == "192.0.2.7"
    assert (env["ADMIN_EMAIL"], env["ENVIRONMENT"]) == ("ada@example.org", "production")
    assert env["POSTGRES_PASSWORD"] != "before-before"
