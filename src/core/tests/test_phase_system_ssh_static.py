"""Static checks for the Phase 0 SSH set-up in scripts/phase-system.sh.

Phase 0 configures one SSH service, port 22: key-only, no root login, and
password sign-in only from the WireGuard admin network (the Match Address
block). It sets up no second sshd, opens no other SSH port, and creates no
key without a passphrase. A machine set up by an earlier version has that
earlier second listener removed.
"""

import re

from conftest import REPO

TEXT = (REPO / "scripts" / "phase-system.sh").read_text()
# Comment lines are left out: only what the script runs or writes counts.
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def test_no_root_login_is_ever_written():
    assert "PermitRootLogin yes" not in CODE.replace(
        "s/^PermitRootLogin yes/PermitRootLogin no/", ""
    )


def test_password_sign_in_only_inside_the_admin_network_match_block():
    lines = CODE.splitlines()
    hits = [i for i, line in enumerate(lines) if "PasswordAuthentication yes" in line]
    # The sed that turns "yes" into "no" is not a write of "yes".
    hits = [i for i in hits if "s/^PasswordAuthentication yes/PasswordAuthentication no/" not in lines[i]]
    assert hits, "the admin network block is expected"
    for i in hits:
        before = "\n".join(lines[max(0, i - 2) : i])
        assert "Match Address 10.10.10.0/24" in before, lines[i]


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


def test_password_sign_in_stays_until_someone_has_a_key():
    # Port 22 is made key-only only when a person can sign in with a key.
    harden = CODE.index("PasswordAuthentication no/")
    assert "ssh_login_key_present" in CODE[:harden]
