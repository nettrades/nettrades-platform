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
#   ssh_login_key_present   0 if a user other than root (root can't sign in
#                           over SSH) has a key in ~/.ssh/authorized_keys.
#   nettrades_ask_ssh_key <user> <home>   asks the person for their public
#                           key and lets <user> sign in with it. Enter goes on
#                           without one.
#   ssh_answers <host> <port> [<seconds>]   0 if an SSH server answers there,
#                           at once or within that time. It is only greeted:
#                           nobody signs in.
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

ssh_login_key_present() {
    local home f
    for home in "${NETTRADES_HOMES:-/home}"/*; do
        f="$home/.ssh/authorized_keys"
        if sudo test -s "$f" && sudo grep -qE '^(ssh-|ecdsa-|sk-)' "$f"; then
            return 0
        fi
    done
    return 1
}

nettrades_ask_ssh_key() {
    local user="$1" home="$2" group line keys="$2/.ssh/authorized_keys"
    echo ""
    echo "Do you want to sign in to this computer from outside its network? Then it"
    echo "needs your public SSH key. On your own computer, this shows it:"
    echo "  cat ~/.ssh/id_ed25519.pub      (or make one first: ssh-keygen -t ed25519)"
    for _ in 1 2 3; do
        read -rp "Paste the public key, or press Enter to go on without: " line || line=""
        line="$(sed 's/^[[:space:]]*//; s/[[:space:]]*$//' <<< "$line")"
        if [[ -z "$line" ]]; then
            echo "No key added. You can add it later to $keys."
            return 0
        fi
        # A public key starts with its type. ssh-keygen also reads private
        # keys, which must not end up in this file.
        if [[ "$line" =~ ^(ssh-|ecdsa-|sk-) ]] && ssh-keygen -l -f - <<< "$line" &> /dev/null; then
            group="$(id -gn "$user")"
            sudo install -d -m 700 -o "$user" -g "$group" "$home/.ssh"
            sudo touch "$keys"
            if ! sudo grep -qxF "$line" "$keys"; then
                # A last line without a line end would swallow the new key.
                if [[ -n "$(sudo tail -c 1 "$keys")" ]]; then echo | sudo tee -a "$keys" > /dev/null; fi
                echo "$line" | sudo tee -a "$keys" > /dev/null
            fi
            sudo chown "$user:$group" "$keys"
            sudo chmod 600 "$keys"
            echo "$user can now sign in with this key."
            return 0
        fi
        echo "That is not a public key. It is one line that starts with ssh-ed25519, ssh-rsa or ecdsa-."
    done
    echo "No key added. You can add it later to $keys."
}

ssh_answers() {
    local until=$((SECONDS + ${3:-0}))
    # bash -c, so that `timeout` can end it; the server says "SSH-2.0-..."
    # as soon as somebody connects.
    until timeout 5 bash -c 'exec 3<> "/dev/tcp/$1/$2" && read -r hello <&3 && [[ "$hello" == SSH-* ]]' \
            ssh_answers "$1" "$2" 2> /dev/null; do
        ((SECONDS < until)) || return 1
        sleep 1
    done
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
