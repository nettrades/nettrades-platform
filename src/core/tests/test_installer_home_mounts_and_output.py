"""Two installer rules found by the staging workflow's fresh install.

1. Every compose bind mount whose host side is under the home directory
   ("~/...") must be created by scripts/phase-deploy.sh, as the installing
   user, before the first "nettrades_compose up". If it is missing, the
   Docker daemon creates it, as root. ~/.nettrades then belongs to root, and
   the installer's later writes under it (the emergency access folder)
   fail with "Permission denied".

2. configure-odoo-admin.sh prints the service user's password and API key
   on stdout so that the installer can store them in .env. The installer
   must not echo those lines to its own output: that output is the
   terminal, and in CI it is the job log.
"""

import re

import yaml

from conftest import REPO

COMPOSE_DIR = REPO / "deploy" / "docker"
PHASE_DEPLOY = REPO / "scripts" / "phase-deploy.sh"
PHASE_MODULES = REPO / "scripts" / "phase-modules.sh"
SECRET_MARKERS = ("NETTRADES_SERVICE_PASSWORD=", "NETTRADES_SERVICE_API_KEY=")


def _home_mounts():
    found = set()
    for compose in sorted(COMPOSE_DIR.glob("docker-compose*.yaml")):
        services = (yaml.safe_load(compose.read_text()) or {}).get("services") or {}
        for svc in services.values():
            for vol in svc.get("volumes") or []:
                source = (
                    vol.get("source") if isinstance(vol, dict) else vol.split(":")[0]
                )
                if isinstance(source, str) and source.startswith("~/"):
                    found.add(source[2:].rstrip("/"))
    return found


def test_there_is_a_home_mount_to_check():
    assert "~/.nettrades/backups"[2:] in _home_mounts()


def test_home_mounts_are_made_by_the_installer_before_compose_up():
    text = PHASE_DEPLOY.read_text()
    first_up = text.index("nettrades_compose up")
    before = text[:first_up]
    made = set()
    for line in before.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or not stripped.startswith("mkdir"):
            continue
        made.update(re.findall(r'"\$HOME/([^"]+)"', stripped))
    for mount in sorted(_home_mounts()):
        assert mount in made, (
            f'phase-deploy.sh must run mkdir -p "$HOME/{mount}" before the first'
            " nettrades_compose up, or Docker creates it as root"
        )


def test_the_installer_does_not_echo_the_service_users_secrets():
    for script in (PHASE_DEPLOY, PHASE_MODULES):
        lines = script.read_text().splitlines()
        calls = [i for i, l in enumerate(lines) if 'cat "$ODOO_ADMIN_SCRIPT"' in l]
        assert calls, f"{script.name}: no configure-odoo-admin.sh call found"
        for i in calls:
            line = lines[i]
            assert 'tee "$CONFIGURE_LOG"' in line, line
            # What tee passes on to the terminal goes through the filter.
            after_tee = line.split('tee "$CONFIGURE_LOG"', 1)[1]
            assert "| nettrades_hide_secret_lines" in after_tee, (
                f"{script.name}:{i + 1}: the output shown must go through"
                " nettrades_hide_secret_lines"
            )


def test_the_filter_drops_exactly_the_secret_lines(tmp_path):
    import subprocess

    lib = REPO / "scripts" / "lib" / "common.sh"
    sample = (
        "[configure-odoo-admin] service user found (uid=5)\n"
        "ADMIN_UID=2\n"
        "NETTRADES_SERVICE_UID=5\n"
        "NETTRADES_SERVICE_PASSWORD=not-a-real-password\n"
        "NETTRADES_SERVICE_API_KEY=not-a-real-key\r\n"
        "done\n"
    )
    out = subprocess.run(
        ["bash", "-c", f'source "{lib}" && nettrades_hide_secret_lines'],
        input=sample,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "not-a-real" not in out
    assert out.splitlines() == [
        "[configure-odoo-admin] service user found (uid=5)",
        "ADMIN_UID=2",
        "NETTRADES_SERVICE_UID=5",
        "done",
    ]
    # Nothing left to show is not a failure.
    empty = subprocess.run(
        [
            "bash",
            "-c",
            f'set -o pipefail; source "{lib}"; printf "" | nettrades_hide_secret_lines',
        ],
        capture_output=True,
        text=True,
    )
    assert empty.returncode == 0
