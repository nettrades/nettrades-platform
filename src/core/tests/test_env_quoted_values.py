"""The scripts that read deploy/docker/.env read a value as Docker Compose does.

phase-env.sh writes each generated secret in single quotes
(``LANGGRAPH_API_KEY='...'``), and Docker Compose strips them, so the
services see the bare value. A script that reads the same file must strip
them too, or it presents the key with its quotes and is refused.

configure-hub-for-spokes.sh is run end to end here, with a stand-in curl on
PATH that records the header it is given and answers like the Coordinator.
"""

import os
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
KEY = "k" * 24 + "Z9" * 12  # 48 letters and digits, as generate_safe_api_key makes

FAKE_CURL = r"""#!/usr/bin/env bash
# Stand-in for curl: the header comes on stdin (--config -). Record it, and
# answer 201 with a token, as the Coordinator does for the right key.
out=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift ;;
    esac
    shift
done
cat > "$FAKE_DIR/curl-config"
printf '{"join_token":"jt","ca_pin":"pin","expires_at":"later"}' > "$out"
printf '201'
"""


def _run(tmp_path, env_line):
    scripts = tmp_path / "scripts"
    docker = tmp_path / "deploy" / "docker"
    scripts.mkdir()
    docker.mkdir(parents=True)
    src = REPO / "scripts" / "configure-hub-for-spokes.sh"
    (scripts / src.name).write_text(src.read_text())
    (docker / ".env").write_text(f"{env_line}\nHUB_BIND_IP='10.0.0.5'\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    curl = bindir / "curl"
    curl.write_text(FAKE_CURL)
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
    env = dict(
        os.environ, PATH=f"{bindir}:{os.environ['PATH']}", FAKE_DIR=str(tmp_path)
    )
    r = subprocess.run(
        ["bash", str(scripts / src.name), f"--out={tmp_path / 'token.txt'}"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        cwd=tmp_path,
    )
    return r, (tmp_path / "curl-config")


@pytest.mark.parametrize(
    "line",
    [
        f"LANGGRAPH_API_KEY='{KEY}'",  # as phase-env.sh writes it
        f'LANGGRAPH_API_KEY="{KEY}"',
        f"LANGGRAPH_API_KEY={KEY}",
    ],
)
def test_the_key_is_sent_without_its_quotes(tmp_path, line):
    r, config = _run(tmp_path, line)
    assert r.returncode == 0, r.stdout + r.stderr
    assert config.read_text() == f'header = "X-API-Key: {KEY}"\n'
    # The address is read the same way: no quotes in the instructions.
    assert "--coordinator=10.0.0.5 " in r.stdout
    assert KEY not in r.stdout + r.stderr


def test_the_installer_writes_single_quotes_and_env_get_strips_them(tmp_path):
    """The reason the readers must strip single quotes: the writer adds them."""
    env = tmp_path / ".env"
    env.write_text("LANGGRAPH_API_KEY=changeit\n")
    common = REPO / "scripts" / "lib" / "common.sh"
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{common}" >/dev/null 2>&1; '
            f'safe_sed_replace "{env}" LANGGRAPH_API_KEY "{KEY}"; '
            f'env_get LANGGRAPH_API_KEY "{env}"',
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert env.read_text() == f"LANGGRAPH_API_KEY='{KEY}'\n"
    assert r.stdout == f"{KEY}\n", r.stderr


def test_every_reader_of_dynamo_api_key_strips_both_quotes():
    text = (REPO / "scripts" / "phase-inference.sh").read_text()
    readers = [ln for ln in text.splitlines() if "grep '^DYNAMO_API_KEY='" in ln]
    assert readers
    for line in readers:
        assert 'tr -d "\'\\""' in line, line  # tr -d "'\""


def test_phase_deploy_reads_existing_secrets_with_env_get():
    """--regenerate-secrets exports the values it keeps; with their quotes
    left on, Docker Compose would start the services with the quoted value."""
    text = (REPO / "scripts" / "phase-deploy.sh").read_text()
    assert 'CURRENT_VALUE=$(env_get "$VAR" "$ENV_FILE")' in text
    assert 'ODOO_API_KEY=$(env_get ODOO_API_KEY "$ENV_FILE")' in text
    assert 'PROXY_API_KEY=$(env_get PROXY_API_KEY "$ENV_FILE")' in text
