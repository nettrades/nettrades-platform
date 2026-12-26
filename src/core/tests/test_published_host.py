"""Checks reach Odoo and the Coordinator where Docker publishes them.

With HUB_BIND_IP set to a network address, which is how NODEs on other
computers get in, nothing listens on localhost:8069 and localhost:8000.
"""

import re
import subprocess

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"


@pytest.mark.parametrize(
    ("env", "address"),
    [
        (None, "127.0.0.1"),
        ("OTHER=1\n", "127.0.0.1"),
        ("HUB_BIND_IP=\n", "127.0.0.1"),
        ("HUB_BIND_IP=127.0.0.1\n", "127.0.0.1"),
        ("HUB_BIND_IP=0.0.0.0\n", "127.0.0.1"),
        ("HUB_BIND_IP=10.44.0.1\n", "10.44.0.1"),
        ("HUB_BIND_IP='192.168.1.20'\r\n", "192.168.1.20"),
    ],
)
def test_the_address(tmp_path, env, address):
    env_file = tmp_path / ".env"
    if env is not None:
        env_file.write_text(env, newline="")
    out = subprocess.run(
        [
            "bash",
            "-euo",
            "pipefail",
            "-c",
            'source "$1"; published_host "$2"',
            "-",
            str(SCRIPTS / "lib" / "published-host.sh"),
            str(env_file),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out == address + "\n"


def test_the_installer_and_the_checks_use_it():
    fixed = re.compile(
        r"^[^#\n]*\b(?:curl|nc)\b.*(?:localhost|127\.0\.0\.1)[: ]80(?:69|00)\b", re.M
    )
    for name in (
        "phase-deploy",
        "install-modules",
        "verify-deployment",
        "status",
        "check-health",
        "recover-hub",
        "rebuild-odoo",
        "pre-demo-check",
        "rehearse-demo",
    ):
        source = (SCRIPTS / f"{name}.sh").read_text()
        assert not fixed.findall(source), name
        assert "lib/published-host.sh" in source, name
