"""Installing again keeps what an administrator changed on the computer (#613):
scripts/lib/keep-settings.sh, and the steps of phase-system.sh for SSH and the
administrators' VPN that use it. They run with a sudo, wg and ip of their own.
"""

import os
import subprocess

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"
PHASE = (SCRIPTS / "phase-system.sh").read_text(encoding="utf-8")
LOG = """
log_info() { echo "INFO $*"; }
log_success() { echo "SUCCESS $*"; }
log_warning() { echo "WARNING $*"; }
"""


@pytest.fixture
def shell(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, text in {
        "sudo": 'exec "$@"',
        "wg": 'cat "${@: -1}" > "$STATE/wg-got"; echo "$*" >> "$STATE/calls"',
        "ip": 'echo "ip $*" >> "$STATE/calls"',
    }.items():
        (stubs / name).write_text(f"#!/bin/bash\n{text}\n")
        (stubs / name).chmod(0o755)

    def run(code, stdin="", **env):
        r = subprocess.run(
            [
                "bash",
                "-c",
                f"set -euo pipefail\n{LOG}\n"
                f"source '{SCRIPTS}/lib/keep-settings.sh'\n{code}",
            ],
            input=stdin,
            env=os.environ
            | {
                "PATH": f"{stubs}:{os.environ['PATH']}",
                "STATE": str(tmp_path),
                "NETTRADES_SETTINGS_DIR": str(tmp_path / "settings"),
            }
            | env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode, r.stdout + r.stderr

    return run


@pytest.fixture
def write(shell, tmp_path):
    file = tmp_path / "00-nettrades.conf"

    def write(text):
        return *shell(f"nettrades_write_setting sshd '{file}'", text), file

    return write


def test_a_file_as_we_wrote_it_is_brought_up_to_date(write):
    assert write("one\n")[0] == 0
    code, _, file = write("two\n")
    assert (code, file.read_text()) == (0, "two\n")
    assert file.stat().st_mode & 0o777 == 0o644


def test_a_changed_file_stays_and_the_difference_is_named(write, tmp_path):
    _, _, file = write("one\n")
    file.write_text("mine\n")
    code, out, _ = write("two\n")
    assert (code, file.read_text()) == (3, "mine\n")
    advice = tmp_path / "settings" / "recommended" / "sshd"
    assert advice.read_text() == "two\n"
    assert f"WARNING {file} was changed on this computer" in out
    assert f"diff {file} {advice}" in out
    # Every time, not only once.
    assert write("two\n")[0] == 3


def test_a_removed_file_stays_away(write):
    _, _, file = write("one\n")
    file.unlink()
    code, out, _ = write("one\n")
    assert code == 3 and not file.exists()
    assert "was removed on this computer" in out


def test_who_takes_the_recommendation_gets_updates_again(write, tmp_path):
    _, _, file = write("one\n")
    file.write_text("mine\n")
    write("two\n")
    advice = tmp_path / "settings" / "recommended" / "sshd"
    file.write_text(advice.read_text())
    assert write("two\n")[0] == 0
    assert not advice.exists()
    assert write("three\n")[0] == 0
    assert file.read_text() == "three\n"


def test_a_first_installation_writes_over_what_is_there(write, tmp_path):
    (tmp_path / "00-nettrades.conf").write_text("from the distribution\n")
    code, _, file = write("one\n")
    assert (code, file.read_text()) == (0, "one\n")


# ---------------------------------------------------------------------------
# The administrators' VPN
# ---------------------------------------------------------------------------
VPN = PHASE[
    PHASE.index("admin_vpn_file() {") : PHASE.index(
        'if [[ "$WG_MODULE_AVAILABLE" == true ]]; then'
    )
]


@pytest.fixture
def vpn(shell, tmp_path):
    (tmp_path / "privatekey").write_text("not-a-real-key\n")

    def run():
        code, out = shell(
            f"PER_USER=true\nWG_ADMIN_DIR='{tmp_path}'\n{VPN}\n"
            "admin_vpn_file\nadmin_vpn_start"
        )
        assert code == 0, out
        assert "not-a-real-key" not in out
        return (tmp_path / "wg-got").read_text(), (tmp_path / "calls").read_text()

    return run


def test_the_vpn_gets_a_file_of_its_own_once(vpn, tmp_path):
    got, calls = vpn()
    assert "ListenPort = 51821" in got
    assert "ip addr add 10.10.10.1/24 dev wg0" in calls
    assert (tmp_path / "wg0.conf").stat().st_mode & 0o777 == 0o600


def test_the_people_in_the_vpn_stay_in_it(vpn, tmp_path):
    vpn()
    file = tmp_path / "wg0.conf"
    mine = (
        file.read_text().replace("51821", "443")
        + "Address = 10.20.0.1/24, fd00::1/64\nPostUp = echo hello\n"
        "[Peer]\nPublicKey = ada\nAllowedIPs = 10.20.0.2/32\n"
    )
    file.write_text(mine)
    got, calls = vpn()
    assert file.read_text() == mine
    assert "PublicKey = ada" in got and "ListenPort = 443" in got
    # `wg setconf` refuses the lines that are for wg-quick.
    assert "Address" not in got and "PostUp" not in got
    assert calls.splitlines()[-2] == "ip addr add 10.20.0.1/24 dev wg0"


def test_nothing_stops_the_vpn_that_runs():
    """Its people would lose their connection with every installation."""
    setup = (SCRIPTS / "nettrades-setup.sh").read_text(encoding="utf-8")
    assert "wireguard-go" not in setup
    runs = PHASE.index('pgrep -f "wireguard-go wg0"')
    assert runs < PHASE.index('sudo pkill -f "wireguard-go wg0"')


# -----------------------------------------------------------------------------
# The kernel's own WireGuard (#897)
# -----------------------------------------------------------------------------
KERNEL = PHASE[
    PHASE.index("kernel_wireguard() {") : PHASE.index("WG_MODULE_AVAILABLE=false")
]


def _stub(tmp_path, **programs):
    for name, text in programs.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/bash\n{text}\n")
        (tmp_path / "bin" / name).chmod(0o755)


@pytest.mark.parametrize("module", [True, False], ids=["module", "built_in"])
@pytest.mark.parametrize("has", [True, False])
def test_the_kernel_is_tried_out_as_root(shell, tmp_path, has, module):
    _stub(
        tmp_path,
        sudo='AS_ROOT=1 exec "$@"',
        modprobe=f'[[ -n "${{AS_ROOT:-}}" ]] && exit {0 if module else 1}; exit 1',
        ip='echo "ip $*" >> "$STATE/calls"\n'
        f'[[ -n "${{AS_ROOT:-}}" ]] && exit {0 if has else 2}; exit 1',
    )
    _, out = shell(f"{KERNEL}\nif kernel_wireguard; then echo HAS; else echo NOT; fi")
    assert out.split() == ["HAS" if has else "NOT"]
    calls = (tmp_path / "calls").read_text().splitlines()
    made = ["ip link add nt-wg-try type wireguard", "ip link delete nt-wg-try"]
    assert calls == (made if has else made[:1])


def test_the_vpn_moves_to_the_kernel_with_its_people(shell, tmp_path):
    """wireguard-go runs; its interface goes with it, and the file stays."""
    (tmp_path / "privatekey").write_text("not-a-real-key\n")
    people = (
        "[Interface]\nPrivateKey = not-a-real-key\nListenPort = 51821\n"
        "Address = 10.10.10.1/24\n\n[Peer]\nPublicKey = ada\nAllowedIPs = 10.10.10.2/32\n"
    )
    (tmp_path / "wg0.conf").write_text(people)
    (tmp_path / "userspace").touch()
    _stub(
        tmp_path,
        pgrep='[[ -e "$STATE/userspace" ]]',
        pkill='echo "pkill $*" >> "$STATE/calls"; rm -f "$STATE/userspace"',
        install='cat > "$STATE/loaded"; echo "install ${@: -1}" >> "$STATE/calls"',
        ip='echo "ip $*" >> "$STATE/calls"\n'
        'if [[ "$*" == "link show wg0" ]]; then'
        ' [[ -e "$STATE/userspace" || -e "$STATE/kernel" ]]; exit; fi\n'
        'if [[ "$*" == "link add wg0 type wireguard" ]]; then touch "$STATE/kernel"; fi',
    )
    start = PHASE.index("admin_vpn_file() {")
    section = PHASE[start : PHASE.index("elif ip link show wg0 &>/dev/null", start)]
    code = (
        f"PER_USER=true\nWG_MODULE_AVAILABLE=true\nWG_ADMIN_DIR='{tmp_path}'\n"
        f"{section}fi"
    )
    status, out = shell(code)
    assert status == 0, out
    calls = (tmp_path / "calls").read_text().splitlines()
    gone = calls.index("pkill -f wireguard-go wg0")
    assert gone < calls.index("ip link add wg0 type wireguard")
    assert "PublicKey = ada" in (tmp_path / "wg-got").read_text()
    assert (tmp_path / "wg0.conf").read_text() == people
    assert (tmp_path / "loaded").read_text() == "wireguard\n"
    assert "install /etc/modules-load.d/nettrades-wireguard.conf" in calls
    # The next run leaves it alone: nobody is cut off.
    (tmp_path / "calls").unlink()
    status, out = shell(code)
    assert status == 0 and "already exists" in out, out
    calls = (tmp_path / "calls").read_text()
    assert "pkill" not in calls and "link add" not in calls and "delete" not in calls
