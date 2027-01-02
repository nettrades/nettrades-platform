#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/check-macos-tunnel.sh
# PURPOSE:
#   Installs the encrypted connection to a Coordinator on a Mac, looks at its
#   service, and removes it (#101). The workflow node-bundles.yml runs it on a
#   runner that is thrown away; it needs sudo, and refuses to run where there is
#   such a connection already.
#
#   No Coordinator answers here. What is tested is the service: launchd starts
#   it, it makes the interface with its address and route, it gives root up, and
#   nothing of it is left afterwards. That data goes through the tunnel is
#   tested in internal/wgtunnel.
#
# USAGE:   scripts/check-macos-tunnel.sh
# EXITS:   0 - it works; 1 - it doesn't
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
set -euo pipefail

[[ "$(uname)" == Darwin ]] || { echo "This is for a Mac." >&2; exit 1; }
cd "$(dirname "${BASH_SOURCE[0]}")/../nettrades-node"

label=ai.nettrades.wireguard
plist="/Library/LaunchDaemons/$label.plist"
[[ ! -e "$plist" ]] || { echo "There is a connection on this Mac already; nothing was done." >&2; exit 1; }

work="$(mktemp -d)"
go build -o "$work/nettrades-node" .
told() {
    sudo launchctl print "system/$label" || true
    sudo tail -n 40 /Library/Logs/NETTRADES/wireguard.log || true
    ifconfig -a | grep -A4 '^utun' || true
}
trap told ERR

# A key for this trial. Its other half is nowhere, so nobody answers.
other="$(head -c 32 /dev/urandom | base64)"
(umask 077; printf '[Interface]\nAddress = 10.90.0.2/32\n[Peer]\nPublicKey = %s\nEndpoint = 192.0.2.1:51820\nAllowedIPs = 10.90.0.0/24\n' "$other" > "$work/tunnel.conf")

route_is() { [[ "$(route -n get 10.90.0.1 2>/dev/null)" == *"interface: utun"* ]]; }

sudo "$work/nettrades-node" wireguard key
sudo "$work/nettrades-node" wireguard install --config-file "$work/tunnel.conf"
plutil -lint "$plist"
"$work/nettrades-node" wireguard status
route_is
[[ "$(ifconfig -a)" == *"inet 10.90.0.2"* ]]

pid="$(sudo launchctl print "system/$label" | awk '$1 == "pid" {print $3}')"
runs_as="$(ps -o user= -p "$pid" | tr -d ' ')"
echo "The service runs as $runs_as"
[[ "$runs_as" == nobody ]]
if cat "/Library/Application Support/NETTRADES/wireguard/private.key" >/dev/null 2>&1; then
    echo "Everybody can read the private key." >&2
    exit 1
fi

echo "Stopping and starting"
sudo "$work/nettrades-node" wireguard stop
if route_is; then echo "The route is still there." >&2; exit 1; fi
sudo "$work/nettrades-node" wireguard start
route_is

sudo "$work/nettrades-node" wireguard uninstall
trap - ERR
if route_is; then echo "The route is still there." >&2; exit 1; fi
for path in "$plist" "/Library/Application Support/NETTRADES/wireguard" "/Library/PrivilegedHelperTools/$label" \
    /Library/Logs/NETTRADES/wireguard.log /var/run/nettrades-wireguard; do
    if sudo test -e "$path"; then echo "Still there: $path" >&2; exit 1; fi
done
echo "The connection was installed, ran without root, and is gone."
