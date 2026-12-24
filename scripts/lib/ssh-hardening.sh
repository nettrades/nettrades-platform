#!/bin/bash
# =============================================================================
# FILE: scripts/lib/ssh-hardening.sh
# PURPOSE: The SSH settings Phase 0 (phase-system.sh, section 12) writes, as
#          functions the tests can run (src/core/tests/
#          test_phase_system_ssh_static.py). Sourced; no side effects.
#
#   ssh_password_networks   stdin: `ip -o -4 addr show scope global`.
#                           Prints the networks password sign-in is allowed
#                           from, comma-separated: the WireGuard admin VPN
#                           (10.10.10.0/24) first, then each RFC 1918
#                           network (10/8, 172.16/12, 192.168/16) of this
#                           machine's own LAN interfaces.
#                           Left out: public addresses, and the interfaces
#                           of WireGuard (wg*, including the internal
#                           10.0.0.0/16), Docker (docker*, br-*, veth*) and
#                           other virtual networks.
#                           With NETTRADES_SSH_LAN_PASSWORDS=off, only the
#                           admin VPN: a cloud VPC subnet counts as the LAN,
#                           so a VPS in a shared VPC may want this.
#   ssh_client_address      the address of the SSH session running this
#                           script (SSH_CONNECTION, SSH_CLIENT, else
#                           `who -m`), or nothing for a local console.
#   address_in_networks <ip> <list>   0 if <ip> is in one of the networks.
#   nettrades_sshd_dropin <list>      the contents of
#                           /etc/ssh/sshd_config.d/00-nettrades.conf: no root
#                           login and no password sign-in, except password
#                           sign-in from <list>. sshd uses the first value it
#                           reads, and reads sshd_config.d/*.conf in order
#                           before sshd_config, so 00- comes before files
#                           such as 50-cloud-init.conf.
#   nettrades_fail2ban_jail the contents of
#                           /etc/fail2ban/jail.d/nettrades-sshd.conf: the
#                           sshd jail on port 22, from the systemd journal.
# =============================================================================

SSH_ADMIN_VPN_NET="10.10.10.0/24"

ssh_password_networks() {
    if [[ "${NETTRADES_SSH_LAN_PASSWORDS:-on}" == off ]]; then
        cat > /dev/null
        echo "$SSH_ADMIN_VPN_NET"
        return 0
    fi
    python3 -I -c '
import ipaddress, re, sys
skip = re.compile(r"^(lo|wg|docker|br-|veth|virbr|cni|flannel|cali|tun|tap|vxlan|kube)")
lan = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
nets = [sys.argv[1]]
for line in sys.stdin:
    f = line.split()
    if len(f) < 4 or f[2] != "inet" or skip.match(f[1].rstrip(":")):
        continue
    try:
        net = ipaddress.ip_interface(f[3]).network
    except ValueError:
        continue
    if any(net.subnet_of(r) for r in lan) and str(net) not in nets:
        nets.append(str(net))
print(",".join(nets))
' "$SSH_ADMIN_VPN_NET"
}

ssh_client_address() {
    local conn="${SSH_CONNECTION:-${SSH_CLIENT:-}}"
    if [[ -n "$conn" ]]; then
        echo "${conn%% *}"
        return 0
    fi
    # Through sudo, SSH_* may be gone: who -m shows "(address)" for a
    # remote session, nothing for a local console.
    who -m 2>/dev/null | sed -n 's/.*(\([0-9a-fA-F.:]*\)).*/\1/p' | head -1
}

address_in_networks() {
    python3 -I -c '
import ipaddress, sys
try:
    a = ipaddress.ip_address(sys.argv[1])
    sys.exit(0 if any(a in ipaddress.ip_network(n) for n in sys.argv[2].split(",") if n) else 1)
except ValueError:
    sys.exit(1)
' "$1" "$2"
}

nettrades_sshd_dropin() {
    cat <<EOF
# Written by NETTRADES Phase 0 (scripts/phase-system.sh). Read before the
# other files in this folder and before sshd_config: the first value wins.
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3

# Password sign-in only from the WireGuard admin VPN and this machine's
# own private LAN.
Match Address $1
    PasswordAuthentication yes
Match All
EOF
}

nettrades_fail2ban_jail() {
    cat <<'EOF'
# Written by NETTRADES Phase 0 (scripts/phase-system.sh).
[sshd]
enabled = true
port = 22
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
}
