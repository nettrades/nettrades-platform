"""Static checks for the Phase 0 SSH set-up in scripts/phase-system.sh.

Phase 0 configures one SSH service, port 22: key-only, no root login, and
password sign-in only from the WireGuard admin network (the Match Address
block). It sets up no second sshd, opens no other SSH port, and creates no
key without a passphrase. A machine set up by an earlier version has that
earlier second listener removed.
"""

import re
import subprocess

from conftest import REPO

TEXT = (REPO / "scripts" / "phase-system.sh").read_text()
LIB_PATH = REPO / "scripts" / "lib" / "ssh-hardening.sh"
LIB = LIB_PATH.read_text() if LIB_PATH.exists() else ""
# Comment lines are left out: only what the script runs or writes counts.
CODE = "\n".join(
    line for line in TEXT.splitlines() if not line.lstrip().startswith("#")
)


def test_no_root_login_is_ever_written():
    assert "PermitRootLogin yes" not in CODE.replace(
        "s/^PermitRootLogin yes/PermitRootLogin no/", ""
    )


def test_password_sign_in_is_written_only_by_the_dropin_match_block():
    # phase-system.sh itself writes no "PasswordAuthentication yes": the only
    # one is in the drop-in's Match block (scripts/lib/ssh-hardening.sh).
    writes = [
        line
        for line in CODE.splitlines()
        if "PasswordAuthentication yes" in line
        and "s/^PasswordAuthentication yes/PasswordAuthentication no/" not in line
    ]
    assert writes == []
    lib = [l for l in LIB.splitlines() if not l.lstrip().startswith("#")]
    hits = [i for i, l in enumerate(lib) if "PasswordAuthentication yes" in l]
    assert len(hits) == 1
    assert lib[hits[0] - 1].strip().startswith("Match Address "), lib[hits[0] - 1]
    assert lib[hits[0] + 1].strip() == "Match All"


def test_no_second_ssh_listener_or_port():
    assert not re.search(r"ufw\s+allow\s+2222", CODE)
    assert not re.search(r"^Port\s+2222", CODE, re.M)
    assert "-p 2222" not in CODE and "':2222 '" not in CODE
    assert not re.search(r"tee\s+/etc/ssh/sshd_config_rescue", CODE)
    assert not re.search(r"tee\s+/etc/systemd/system/ssh-rescue\.service", CODE)
    assert "systemctl enable ssh-rescue" not in CODE
    assert "systemctl start ssh-rescue" not in CODE


def test_an_earlier_second_listener_is_removed():
    assert "systemctl disable --now ssh-rescue.service" in CODE
    assert "rm -f /etc/systemd/system/ssh-rescue.service" in CODE
    assert "rm -f /etc/ssh/sshd_config_rescue" in CODE
    assert "ufw delete allow 2222/tcp" in CODE


def test_no_key_without_a_passphrase_is_created():
    assert not re.search(r"ssh-keygen[^\n]*-N\s+\"\"", CODE)


def _lib(call, stdin="", env=None):
    """Run one function of scripts/lib/ssh-hardening.sh."""
    r = subprocess.run(
        ["bash", "-c", f'source "{LIB_PATH}"; {call}'],
        input=stdin,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", **(env or {})},
        timeout=30,
    )
    return r.returncode, r.stdout.strip()


IP_ADDR = """2: eth0    inet 192.168.1.20/24 brd 192.168.1.255 scope global eth0
3: eth1    inet 203.0.113.7/24 brd 203.0.113.255 scope global eth1
4: wg-admin    inet 10.10.10.1/24 scope global wg-admin
5: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0
6: wg0    inet 10.0.0.1/16 scope global wg0
"""


def test_password_networks_are_the_admin_vpn_and_this_machines_private_lan():
    # Public addresses, Docker bridges and the internal WireGuard network
    # (10.0.0.0/16) are never included; the admin VPN always is.
    code, out = _lib("ssh_password_networks", IP_ADDR)
    assert code == 0
    assert out == "10.10.10.0/24,192.168.1.0/24"
    code, out = _lib(
        "ssh_password_networks", "2: eth0    inet 203.0.113.7/24 scope global eth0\n"
    )
    assert out == "10.10.10.0/24"


def test_lan_password_sign_in_can_be_turned_off():
    # A cloud VPC subnet counts as the private LAN; with
    # NETTRADES_SSH_LAN_PASSWORDS=off only the admin VPN allows passwords.
    code, out = _lib(
        "ssh_password_networks", IP_ADDR, env={"NETTRADES_SSH_LAN_PASSWORDS": "off"}
    )
    assert code == 0
    assert out == "10.10.10.0/24"
    code, out = _lib(
        "ssh_password_networks", IP_ADDR, env={"NETTRADES_SSH_LAN_PASSWORDS": "on"}
    )
    assert out == "10.10.10.0/24,192.168.1.0/24"
    assert "NETTRADES_SSH_LAN_PASSWORDS" in TEXT


def test_the_client_address_comes_from_the_ssh_session():
    assert _lib(
        "ssh_client_address",
        env={"SSH_CONNECTION": "198.51.100.4 50000 203.0.113.7 22"},
    ) == (0, "198.51.100.4")
    assert _lib("ssh_client_address", env={"SSH_CLIENT": "192.168.1.9 50000 22"}) == (
        0,
        "192.168.1.9",
    )


def test_address_in_networks():
    nets = "10.10.10.0/24,192.168.1.0/24"
    assert _lib(f"address_in_networks 10.10.10.7 {nets}")[0] == 0
    assert _lib(f"address_in_networks 192.168.1.9 {nets}")[0] == 0
    assert _lib(f"address_in_networks 198.51.100.4 {nets}")[0] != 0
    assert _lib(f"address_in_networks not-an-ip {nets}")[0] != 0


def test_the_dropin_turns_passwords_and_root_off_everywhere_but_the_listed_networks():
    code, out = _lib('nettrades_sshd_dropin "10.10.10.0/24,192.168.1.0/24"')
    assert code == 0
    lines = [l.strip() for l in out.splitlines() if l.strip() and not l.startswith("#")]
    head = lines[: lines.index("Match Address 10.10.10.0/24,192.168.1.0/24")]
    for want in (
        "PermitRootLogin no",
        "PasswordAuthentication no",
        "KbdInteractiveAuthentication no",
        "MaxAuthTries 3",
    ):
        assert want in head, want
    assert lines[-2:] == ["PasswordAuthentication yes", "Match All"]


def test_the_dropin_is_read_before_any_other():
    # sshd uses the first value it reads; Ubuntu reads sshd_config.d/*.conf
    # in order, before sshd_config (cloud images ship 50-cloud-init.conf).
    assert "/etc/ssh/sshd_config.d/00-nettrades.conf" in CODE


def test_the_effective_settings_are_checked_and_reverted_if_wrong():
    assert "sshd -T -C" in CODE
    assert "addr=203.0.113.1" in CODE  # an outside address: no password, no root
    assert "addr=10.10.10.2" in CODE  # the admin VPN: password allowed


def test_no_hardening_that_would_lock_out_the_session_running_it():
    # No user key, and the session comes from outside the password networks:
    # Phase 0 stops before changing SSH.
    harden = CODE.index("nettrades_write_setting sshd")
    before = CODE[:harden]
    assert "ssh_login_key_present" in before
    assert "address_in_networks" in before


def test_a_root_only_key_is_named_before_it_stops_working():
    # Run from the console with a key for root only: no root login means that
    # key stops working, so Phase 0 says so before writing the settings.
    harden = CODE.index("nettrades_write_setting sshd")
    before = CODE[:harden]
    assert "/root/.ssh/authorized_keys" in before
    assert "root's SSH key will stop working" in before


def test_fail2ban_watches_port_22():
    code, out = _lib("nettrades_fail2ban_jail")
    assert code == 0
    assert "[sshd]" in out and "enabled = true" in out and "port = 22" in out
    assert "/etc/fail2ban/jail.d/nettrades-sshd.conf" in CODE
    assert "fail2ban-client status sshd" in CODE


def test_the_ssh_port_is_found_in_a_long_list(tmp_path):
    """sshd -T writes some hundred lines, the port first. The line that reads
    it runs as phase-system.sh runs it: an error in a pipe ends the script."""
    sudo = tmp_path / "sudo"
    sudo.write_text(
        "#!/bin/bash\necho 'port 2022'\necho 'port 22'\n"
        'for i in {1..20000}; do echo "setting$i value" || exit 141; done\n'
    )
    sudo.chmod(0o755)
    line = re.search(r"^ *ssh_port=.*sshd -T.*$", CODE, re.M)
    assert line, "phase-system.sh asks sshd for its port"
    r = subprocess.run(
        ["bash", "-c", f'set -euo pipefail\n{line.group()}\necho "port=$ssh_port"'],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, "port=2022\n"), r.stderr
