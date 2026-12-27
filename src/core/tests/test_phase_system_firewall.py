"""Phase 0 turns the UFW firewall on, and says so only when it is on.

The step is run with a ufw, sudo and sshd of its own: a file holds what the
firewall is set to, so nothing on this computer changes.
"""

from __future__ import annotations

import os
import subprocess

import pytest

from conftest import REPO

SOURCE = (REPO / "scripts" / "phase-system.sh").read_text(encoding="utf-8")
STEP = SOURCE[
    SOURCE.index("# ufw_is_active:") : SOURCE.index(
        'log_step "Ensuring port 80 is open'
    )
]

UFW = """#!/bin/bash
# As the real one: only root (here: through sudo) gets an answer, and in
# English only with LC_ALL=C.
[[ -n "${AS_ROOT:-}" ]] || { echo "ERROR: You need to be root to run this script" >&2; exit 1; }
case "$*" in
    status)
        [[ "${LC_ALL:-}" == C ]] || { echo "Status: Aktiv"; exit 0; }
        if [[ "$(cat "$STATE/active")" == yes ]]; then
            echo "Status: active"
        else
            echo "Status: inactive"
        fi ;;
    "show added")
        echo "Added user rules (see 'ufw status' for running firewall):"
        cat "$STATE/rules" ;;
    "--force enable")
        echo enable >> "$STATE/calls"
        [[ -z "${ENABLE_FAILS:-}" ]] || exit 1
        echo yes > "$STATE/active" ;;
    allow*)
        [[ -z "${ALLOW_FAILS:-}" ]] || exit 1
        echo "$2" >> "$STATE/calls"
        echo "ufw allow $2 comment '$4'" >> "$STATE/rules" ;;
esac
"""
SUDO = '#!/bin/bash\nAS_ROOT=1 exec "$@"\n'
SSHD = '#!/bin/bash\necho "port ${SSHD_PORT:-22}"\n'
LOG = """
log_step() { :; }
log_info() { echo "INFO $*"; }
log_success() { echo "SUCCESS $*"; }
log_warning() { echo "WARNING $*"; }
"""
ON = "SUCCESS The UFW firewall is on"


@pytest.fixture
def firewall(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, text in {"ufw": UFW, "sudo": SUDO, "sshd": SSHD}.items():
        (stubs / name).write_text(text)
        (stubs / name).chmod(0o755)
    (tmp_path / "rules").write_text("")
    (tmp_path / "calls").write_text("")

    def run(active, rules=(), **env):
        """(what the step says, is the firewall on, what was changed)"""
        (tmp_path / "active").write_text("yes\n" if active else "no\n")
        if rules:
            (tmp_path / "rules").write_text("".join(f"{r}\n" for r in rules))
        base = {k: v for k, v in os.environ.items() if k != "SSH_CONNECTION"}
        r = subprocess.run(
            [
                "bash",
                "-c",
                f"set -euo pipefail\nPLATFORM=linux\n"
                f"SCRIPT_DIR='{REPO / 'scripts'}'\n{LOG}\n{STEP}",
            ],
            env=base
            | {
                "PATH": f"{stubs}:{base['PATH']}",
                "STATE": str(tmp_path),
                "NETTRADES_SETTINGS_DIR": str(tmp_path / "settings"),
            }
            | env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        return (
            r.stdout,
            (tmp_path / "active").read_text().strip() == "yes",
            (tmp_path / "calls").read_text().split(),
        )

    return run


PORTS = ["22/tcp", "80/tcp", "443/tcp", "51820/udp", "51821/udp"]


@pytest.mark.parametrize("language", ["C", "de_DE.UTF-8"])
@pytest.mark.parametrize("as_root", ["", "1"])
def test_a_firewall_that_is_off_is_turned_on(firewall, as_root, language):
    out, on, calls = firewall(active=False, AS_ROOT=as_root, LC_ALL=language)
    assert on
    assert ON in out
    # The rules come first: the SSH session in use goes on.
    assert calls == [*PORTS, "enable"]


@pytest.mark.parametrize("as_root", ["", "1"])
def test_a_firewall_that_is_on_stays_on(firewall, as_root):
    out, on, calls = firewall(active=True, AS_ROOT=as_root)
    assert on and "enable" not in calls
    assert ON in out


def test_the_ssh_ports_in_use_stay_open(firewall):
    _, _, calls = firewall(
        active=False, SSHD_PORT="2200", SSH_CONNECTION="192.0.2.1 5000 192.0.2.2 2022"
    )
    on = calls.index("enable")
    assert calls.index("2200/tcp") < on and calls.index("2022/tcp") < on


def test_running_again_adds_nothing(firewall):
    firewall(active=False)
    _, _, calls = firewall(active=True)
    assert calls == [*PORTS, "enable"]


@pytest.mark.parametrize(
    "rule",
    [
        "ufw allow from 192.0.2.7 to any port 22 proto tcp",
        "ufw allow from 192.0.2.0/24 to any port 22",
        "ufw allow from 192.0.2.0/24 to any app OpenSSH",
        "ufw limit 22/tcp comment 'SSH'",
        "ufw allow 22",
    ],
)
def test_an_administrators_rule_stays_as_it_is(firewall, rule):
    _, on, calls = firewall(active=False, rules=[rule])
    assert on
    assert calls == [*PORTS[1:], "enable"]


@pytest.mark.parametrize(
    "rule",
    [
        "ufw allow 9100/tcp comment 'floor 22 room'",
        "ufw allow 2222/tcp",
        "ufw deny out 22/tcp",
        "ufw route allow in on wg0 to any port 22 proto tcp",
        "ufw allow from 192.0.2.22 to any port 9100 proto tcp",
    ],
)
def test_other_rules_are_no_rule_for_ssh(firewall, rule):
    assert "22/tcp" in firewall(active=False, rules=[rule])[2]


def test_without_the_ssh_rule_the_firewall_stays_off(firewall):
    out, on, calls = firewall(active=False, ALLOW_FAILS="1")
    assert not on and "enable" not in calls
    assert "without its rule for SSH" in out
    assert ON not in out


def test_the_result_is_checked(firewall):
    out, on, _ = firewall(active=False, ENABLE_FAILS="1")
    assert not on
    assert "WARNING The UFW firewall is NOT on" in out
    assert ON not in out


# ---------------------------------------------------------------------------
# Installing again: what an administrator changed stays (#613)
# ---------------------------------------------------------------------------
def test_a_rule_that_was_removed_stays_away(firewall, tmp_path):
    firewall(active=False)
    before = (tmp_path / "calls").read_text().split()
    rules = (tmp_path / "rules").read_text().splitlines()
    out, on, calls = firewall(active=True, rules=[r for r in rules if "51821" not in r])
    assert on and calls == before
    assert "WARNING The firewall's rule for 51821/udp" in out
    assert "sudo ufw allow 51821/udp" in out


def test_a_firewall_that_was_turned_off_stays_off(firewall, tmp_path):
    firewall(active=False)
    before = (tmp_path / "calls").read_text().split()
    out, on, calls = firewall(active=False)
    assert not on and calls == before
    assert "was turned off on this computer, and stays off" in out
    assert "sudo ufw enable" in out
    assert ON not in out


def test_a_first_installation_that_stopped_is_finished(firewall):
    """The rules were made and the firewall didn't go on: no choice of a person."""
    firewall(active=False, ENABLE_FAILS="1")
    out, on, _ = firewall(active=False)
    assert on and ON in out


def test_a_new_ssh_port_gets_its_rule_also_later(firewall):
    firewall(active=False)
    _, _, calls = firewall(active=True, SSHD_PORT="2200")
    assert calls[-1] == "2200/tcp"
