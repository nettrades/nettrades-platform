"""The nightly Coordinator backup (#13).

deploy/systemd/nettrades-backup.service runs scripts/backup.sh as the deploy
user; nettrades-backup.timer starts it every night at 02:00 and catches up
after the machine was off. scripts/lib/backup-timer.sh fills in the install
folder and user, installs both units, and enables the timer; running it
again changes nothing, and it does nothing without systemd. phase-deploy.sh
schedules it in a single-VM deployment (nettrades_schedule_backups): the
timer where systemd runs, which also removes the cron line earlier
versions added (so the backup never runs twice), and a cron line only
where systemd doesn't run.
"""

import getpass
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import REPO

UNITS = REPO / "deploy" / "systemd"
LIB = REPO / "scripts" / "lib" / "backup-timer.sh"


def _keys(text):
    """The Key=Value lines of a unit file, as a dict of lists."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out.setdefault(k.strip(), []).append(v.strip())
    return out


def _render(name, install_dir, user):
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{LIB}"; nettrades_render_backup_unit "$1" "$2" "$3"',
            "_",
            str(UNITS / name),
            str(install_dir),
            user,
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_the_service_runs_the_backup_as_the_deploy_user_at_low_priority():
    k = _keys((UNITS / "nettrades-backup.service").read_text())
    assert k["Type"] == ["oneshot"]
    assert k["User"] == ["@USER@"]
    assert k["WorkingDirectory"] == ["@INSTALL_DIR@"]
    assert k["ExecStart"] == ["@INSTALL_DIR@/scripts/backup.sh --auto --remote"]
    assert k["Nice"] == ["10"]
    assert k["IOSchedulingClass"] == ["idle"]
    for hardening in ("NoNewPrivileges", "PrivateTmp"):
        assert k[hardening] == ["yes"], hardening
    assert k["ProtectSystem"] == ["full"]


@pytest.mark.parametrize(
    "console",
    [
        "backup-console",
        "model-console",
        "service-console",
        "wireguard-console",
        "keycloak-mail-console",
        "training-console",
    ],
)
def test_the_page_of_the_administrator_is_asked_every_minute(console):
    """As the deploy user too, and never a second time while it works (#636,
    #617, #778)."""
    k = _keys((UNITS / f"nettrades-{console}.service").read_text())
    nightly = _keys((UNITS / "nettrades-backup.service").read_text())
    assert k["ExecStart"] == [f"@INSTALL_DIR@/scripts/{console}.py"]
    for same in ("Type", "User", "WorkingDirectory", "NoNewPrivileges", "PrivateTmp"):
        assert k[same] == nightly[same], same
    timer = _keys((UNITS / f"nettrades-{console}.timer").read_text())
    assert timer["OnUnitInactiveSec"] == ["1min"]
    assert timer["Unit"] == [f"nettrades-{console}.service"]
    assert timer["WantedBy"] == ["timers.target"]


def test_the_timer_runs_nightly_and_catches_up():
    k = _keys((UNITS / "nettrades-backup.timer").read_text())
    assert k["OnCalendar"] == ["*-*-* 02:00:00"]
    assert k["Persistent"] == ["true"]
    assert k["RandomizedDelaySec"] == ["15m"]
    assert k["Unit"] == ["nettrades-backup.service"]
    assert k["WantedBy"] == ["timers.target"]


def test_rendered_units_pass_systemd_analyze_verify(tmp_path):
    assert shutil.which("systemd-analyze"), "systemd-analyze is needed"
    names = [f"nettrades-backup{n}" for n in (".service", ".timer")]
    names += [f"nettrades-backup-console{n}" for n in (".service", ".timer")]
    for console in ("model", "service", "wireguard"):
        names += [f"nettrades-{console}-console{n}" for n in (".service", ".timer")]
    for name in names:
        text = _render(name, REPO, getpass.getuser())
        assert "@" not in text.replace("@nettrades", ""), text
        (tmp_path / name).write_text(text)
    r = subprocess.run(
        [
            "systemd-analyze",
            "verify",
            *(str(tmp_path / name) for name in names),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_render_refuses_values_that_would_break_the_unit(tmp_path):
    for install_dir, user in (
        ("relative/path", "deploy"),
        ("/opt/has space", "deploy"),
        ("/opt/nettrades", "bad user"),
        ("/opt/nettrades", ""),
    ):
        r = subprocess.run(
            [
                "bash",
                "-c",
                f'source "{LIB}"; nettrades_render_backup_unit "$1" "$2" "$3"',
                "_",
                str(UNITS / "nettrades-backup.service"),
                install_dir,
                user,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert r.returncode != 0, (install_dir, user)


def _install(tmp_path, systemd_running=True, func="nettrades_install_backup_timer"):
    """Run a backup-timer.sh function with fake systemctl, sudo, crontab."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "systemctl.log"
    (bin_dir / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n')
    (bin_dir / "sudo").write_text('#!/bin/sh\nexec "$@"\n')
    # A fake crontab keeping its table in a file: -l prints it, a file
    # argument replaces it.
    table = tmp_path / "crontab.txt"
    (bin_dir / "crontab").write_text(
        f'#!/bin/sh\nif [ "$1" = "-l" ]; then [ -f "{table}" ] && cat "{table}"; exit 0; fi\n'
        f'cp "$1" "{table}"\n'
    )
    for f in ("systemctl", "sudo", "crontab"):
        (bin_dir / f).chmod(0o755)
    unit_dir = tmp_path / "units"
    unit_dir.mkdir(exist_ok=True)
    run_dir = tmp_path / "run-systemd"
    if systemd_running:
        run_dir.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "NETTRADES_SYSTEMD_UNIT_DIR": str(unit_dir),
        "NETTRADES_SYSTEMD_RUN_DIR": str(run_dir),
    }
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{LIB}"; {func} "$1" "$2"',
            "_",
            str(REPO),
            getpass.getuser(),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return r, unit_dir, calls


def test_install_writes_both_units_and_enables_the_timer(tmp_path):
    r, unit_dir, calls = _install(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    service = (unit_dir / "nettrades-backup.service").read_text()
    assert f"ExecStart={REPO}/scripts/backup.sh --auto --remote" in service
    assert f"User={getpass.getuser()}" in service
    assert (unit_dir / "nettrades-backup.timer").exists()
    assert calls == [
        "daemon-reload",
        "enable --now nettrades-backup.timer nettrades-backup-console.timer"
        " nettrades-model-console.timer nettrades-service-console.timer"
        " nettrades-wireguard-console.timer nettrades-keycloak-mail-console.timer"
        " nettrades-training-console.timer",
    ]


def test_install_twice_changes_nothing_the_second_time(tmp_path):
    _install(tmp_path)
    before = {p.name: p.stat().st_mtime_ns for p in (tmp_path / "units").iterdir()}
    (tmp_path / "systemctl.log").unlink()
    r, unit_dir, calls = _install(tmp_path)
    assert r.returncode == 0, r.stderr
    after = {p.name: p.stat().st_mtime_ns for p in unit_dir.iterdir()}
    assert before == after
    # The timer is still enabled (in case someone disabled it), but nothing
    # is reloaded.
    assert calls == [
        "enable --now nettrades-backup.timer nettrades-backup-console.timer"
        " nettrades-model-console.timer nettrades-service-console.timer"
        " nettrades-wireguard-console.timer nettrades-keycloak-mail-console.timer"
        " nettrades-training-console.timer"
    ]


def test_install_without_systemd_skips_with_a_message(tmp_path):
    r, unit_dir, calls = _install(tmp_path, systemd_running=False)
    assert r.returncode == 0, r.stderr
    assert list(unit_dir.iterdir()) == []
    assert calls == []
    assert "systemd" in (r.stdout + r.stderr)
    assert "backup.sh" in (r.stdout + r.stderr)


OLD_CRON = f"0 2 * * * {REPO}/scripts/backup.sh >> /var/log/x/backup.log 2>&1"


def test_with_systemd_the_timer_replaces_an_earlier_cron_line(tmp_path):
    (tmp_path / "crontab.txt").write_text(
        f"15 3 * * * /usr/bin/other-job\n{OLD_CRON}\n"
    )
    r, unit_dir, calls = _install(tmp_path, func="nettrades_schedule_backups")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (unit_dir / "nettrades-backup.timer").exists()
    table = (tmp_path / "crontab.txt").read_text()
    assert "scripts/backup" not in table, "the backup must not run twice"
    assert "/usr/bin/other-job" in table, "other cron jobs are kept"


def test_without_systemd_a_cron_line_runs_the_backup_unattended(tmp_path):
    (tmp_path / "crontab.txt").write_text(f"{OLD_CRON}\n")
    for _ in range(2):  # twice: still one line
        r, unit_dir, calls = _install(
            tmp_path, systemd_running=False, func="nettrades_schedule_backups"
        )
        assert r.returncode == 0, r.stdout + r.stderr
    lines = (tmp_path / "crontab.txt").read_text().splitlines()
    assert lines == [
        f"0 2 * * * {REPO}/scripts/backup.sh --auto --remote",
        f"* * * * * {REPO}/scripts/backup-console.py >/dev/null 2>&1",
        f"* * * * * {REPO}/scripts/model-console.py >/dev/null 2>&1",
        f"* * * * * {REPO}/scripts/service-console.py >/dev/null 2>&1",
        f"* * * * * {REPO}/scripts/keycloak-mail-console.py >/dev/null 2>&1",
        f"* * * * * {REPO}/scripts/training-console.py >/dev/null 2>&1",
    ]
    assert list(unit_dir.iterdir()) == [] and calls == []


def test_phase_2_schedules_backups_through_the_library_only():
    text = (REPO / "scripts" / "phase-deploy.sh").read_text()
    assert "lib/backup-timer.sh" in text
    schedule = text.index('nettrades_schedule_backups "$PROJECT_ROOT"')
    assert schedule < text.index("mark_phase_complete 2")
    code = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
    assert "crontab" not in code, "cron is handled by nettrades_schedule_backups"
