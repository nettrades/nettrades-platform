"""#189: install-spoke.sh takes secrets from a protected file or standard
input, never from its command line, where other users can read them in the
process list (ps -ef, /proc/<pid>/cmdline).

The script needs root to install anything. These tests run it as an
ordinary user: it must refuse or accept the secret options before it gets to
the root check, which then stops it with "must be run as root".
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "install-spoke.sh"

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="must run as a normal user")


def run(*args, stdin=""):
    return subprocess.run(
        ["bash", str(SCRIPT), "--hub-host=10.0.0.1", *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    "args",
    [
        ["--token=abcdefghijklmnop0123"],
        ["--token", "abcdefghijklmnop0123"],
        ["--token-file=/dev/null", "--heartbeat-secret=s3cret-value"],
        ["--token-file=/dev/null", "--heartbeat-secret", "s3cret-value"],
    ],
)
def test_secrets_on_the_command_line_are_refused(args):
    r = run(*args)
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "process list" in out and "-file" in out, out
    assert "must be run as root" not in out


def test_a_token_file_others_can_read_is_refused(tmp_path):
    f = tmp_path / "token"
    f.write_text("abcdefghijklmnop0123\n")
    f.chmod(0o644)
    r = run(f"--token-file={f}")
    out = r.stdout + r.stderr
    assert r.returncode != 0 and "chmod 600" in out, out
    assert "abcdefghijklmnop0123" not in out


def test_a_private_token_file_is_accepted(tmp_path):
    f = tmp_path / "token"
    f.write_text("abcdefghijklmnop0123\n")
    f.chmod(0o600)
    s = tmp_path / "secret"
    s.write_text("heartbeat-secret-value\n")
    s.chmod(0o600)
    r = run(f"--token-file={f}", f"--heartbeat-secret-file={s}")
    out = r.stdout + r.stderr
    assert "must be run as root" in out, out
    assert "abcdefghijklmnop0123" not in out and "heartbeat-secret-value" not in out


def test_the_token_can_come_on_standard_input():
    r = run("--token-file=-", stdin="abcdefghijklmnop0123\n")
    out = r.stdout + r.stderr
    assert "must be run as root" in out, out
    assert "abcdefghijklmnop0123" not in out


def test_an_empty_token_file_is_refused(tmp_path):
    f = tmp_path / "token"
    f.write_text("\n")
    f.chmod(0o600)
    r = run(f"--token-file={f}")
    assert r.returncode != 0 and "empty" in (r.stdout + r.stderr)


def test_no_secret_flag_is_documented_or_suggested():
    text = SCRIPT.read_text()
    assert "--token=<" not in text and "--heartbeat-secret=<" not in text
    hub = (REPO / "scripts" / "configure-hub-for-spokes.sh").read_text()
    assert "--token=$TOKEN" not in hub


# The scripts that call install-spoke.sh pass the token file on, never the
# token itself.
WRAPPERS = ["deploy-amd-spoke.sh", "nettrades-setup.sh"]


@pytest.mark.parametrize("script", WRAPPERS)
@pytest.mark.parametrize(
    "flag", [["--token=abcdefghijklmnop0123"], ["--token", "abcdefghijklmnop0123"]]
)
def test_the_wrappers_refuse_a_token_on_the_command_line(script, flag):
    args = ["spoke"] if script == "nettrades-setup.sh" else []
    r = subprocess.run(
        ["bash", str(REPO / "scripts" / script), *args, "--hub-host=10.0.0.1", *flag],
        input="",
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "process list" in out and "--token-file" in out, out
    assert "abcdefghijklmnop0123" not in out
    # Refused by the wrapper itself, before it hands over to the installer.
    assert "Delegating to install-spoke.sh" not in out and "Step 1/2" not in out


def test_the_wrappers_pass_the_token_file_on():
    scripts = REPO / "scripts"
    amd = (scripts / "deploy-amd-spoke.sh").read_text()
    assert '"--token-file=$TOKEN_FILE"' in amd and '"--token=$TOKEN"' not in amd
    phase = (scripts / "phase-deploy.sh").read_text()
    assert '--token-file="$TOKEN_FILE"' in phase and '--token="$TOKEN"' not in phase
    setup = (scripts / "nettrades-setup.sh").read_text()
    assert "TOKEN_FILE" in setup and "--token=abc123" not in setup
