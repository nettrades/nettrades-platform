#!/bin/bash
# =============================================================================
# FILE: scripts/testing/wireguard-tunnels.sh
# PURPOSE:
#   Tries scripts/wireguard-console.py (#626) with real WireGuard tunnels: a
#   server and two devices, each in a network of its own, in one container that
#   is gone afterwards. Nothing on this computer is changed. A list in a file
#   stands in for the Coordinator. It is tried as the user that systemd starts it
#   as, with nothing but the right to change the network.
#
#     1. both devices are added, connect, and are answered;
#     2. one is removed: it isn't answered any more, and the other one's
#        connection goes on without a new handshake;
#     3. the server restarts (its interface is gone): the same devices are there
#        again while the Coordinator is still away;
#     4. the network for computers is switched on: a computer connects in it, and
#        can't use the address of a device of the people. Off, it isn't answered;
#        on again, it is, with the settings that it has.
#
# USAGE:   scripts/testing/wireguard-tunnels.sh        (needs Docker, and a Linux
#          kernel with WireGuard)
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
set -euo pipefail

if [[ "${1:-}" != "--inside" ]]; then
    HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
    exec docker run --rm --privileged --tmpfs /work:exec -v "$HERE/scripts:/repo/scripts:ro" \
        "${TUNNELS_IMAGE:-ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09}" bash /repo/scripts/testing/wireguard-tunnels.sh --inside
fi

say() { echo "-- $*"; }
if ! command -v wg >/dev/null || ! command -v ping >/dev/null || ! command -v python3 >/dev/null; then
    say "getting the programs"
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends wireguard-tools iptables iproute2 iputils-ping python3 util-linux >/dev/null 2>&1
fi

umask 077
mkdir -p /work/scripts /work/home /work/credentials /work/bin
cp /repo/scripts/wireguard-console.py /work/scripts/
# In place of the Coordinator: it keeps the report and answers from a file. No
# file: it is away.
cat > /work/scripts/compose.sh <<'EOF'
cat > /work/home/report.json
cat /work/home/answer.json
EOF

for who in one two; do
    wg genkey > "/work/$who.key"
    wg pubkey < "/work/$who.key" > "/work/$who.pub"
done
wg genkey > /work/server.key
SERVER="$(wg pubkey < /work/server.key)"
printf '[Interface]\nPrivateKey = %s\nListenPort = 51821\nAddress = 10.10.10.1/24\n' "$(cat /work/server.key)" > /work/credentials/wg0.conf
chown -R nobody /work
chmod 600 /work/credentials/wg0.conf

# device NAME NUMBER: a network of its own, joined to the server's by a cable.
device() {
    ip netns add "$1"
    ip link add "cable$2" type veth peer name eth0 netns "$1"
    ip address add "192.0.2.$((2 * $2))/31" dev "cable$2"
    ip link set "cable$2" up
    ip -n "$1" address add "192.0.2.$((2 * $2 + 1))/31" dev eth0
    ip -n "$1" link set eth0 up
    ip -n "$1" link add wg0 type wireguard
    ip netns exec "$1" wg set wg0 private-key "/work/$1.key" peer "$SERVER" \
        endpoint "192.0.2.$((2 * $2)):51821" allowed-ips 10.10.10.0/24
    ip -n "$1" address add "10.10.10.$(($2 + 1))/24" dev wg0
    ip -n "$1" link set wg0 up
}
device one 1
device two 2

# console: as systemd starts it.
console() {
    env HOME=/work/home CREDENTIALS_DIRECTORY=/work/credentials setpriv --reuid=nobody --regid=nogroup --clear-groups \
        --inh-caps=-all,+net_admin --ambient-caps=-all,+net_admin --bounding-set=-all,+net_admin \
        --no-new-privs python3 /work/scripts/wireguard-console.py
}
# answer PEERS REMOVED: what the Coordinator says from now on.
answer() { echo "{\"peers\": [$1], \"remove\": [$2]}" | install -m 644 /dev/stdin /work/home/answer.json; }
answered() { ip netns exec "$1" ping -c 1 -W 3 10.10.10.1 >/dev/null; }
peer() { printf '{"key": "%s", "allowed": ["10.10.10.%s/32"]}' "$(cat "/work/$1.pub")" "$2"; }
fail() { echo "FAILED: $*" >&2; exit 1; }

answer "$(peer one 2), $(peer two 3)" ""
console
answered one || fail "the first device isn't answered"
answered two || fail "the second device isn't answered"
say "1. both devices are connected"

BEFORE="$(wg show wg0 latest-handshakes | grep -F "$(cat /work/two.pub)")"
sleep 2 # a new handshake would have another second
answer "$(peer two 3)" "\"$(cat /work/one.pub)\""
console
if answered one; then fail "the removed device is still answered"; fi
answered two || fail "the other device lost its connection"
[[ "$(wg show wg0 latest-handshakes)" == "$BEFORE" ]] || fail "the other device had to connect again"
say "2. one is removed, and the other one's connection went on"

ip link delete wg0
rm /work/home/answer.json
if console 2>/dev/null; then fail "it says that the Coordinator answered"; fi
# A device notices after 15 seconds without an answer that it has to begin again.
for _ in {1..10}; do
    if answered two; then break; fi
done
answered two || fail "after a restart the device isn't answered"
if answered one; then fail "after a restart the removed device is back"; fi
say "3. after a restart the same devices are there, before the Coordinator is"

# The computer gets its settings when the server has said what its key is.
second() { echo "{\"peers\": [$(peer two 3)], \"remove\": [], \"computers\": $1}" | install -m 644 /dev/stdin /work/home/answer.json; }
second '{"address": "10.100.0.1/16", "peers": [], "remove": []}'
console
NODES="$(wg show wg-nodes public-key)"
[[ "$NODES" != "$SERVER" ]] || fail "both networks have the same key"
wg genkey > /work/node.key
wg pubkey < /work/node.key > /work/node.pub
ip netns add node
ip link add cable3 type veth peer name eth0 netns node
ip address add 192.0.2.6/31 dev cable3
ip link set cable3 up
ip -n node address add 192.0.2.7/31 dev eth0
ip -n node link set eth0 up
ip -n node link add wg0 type wireguard
ip netns exec node wg set wg0 private-key /work/node.key peer "$NODES" endpoint 192.0.2.6:51820 allowed-ips 10.100.0.0/16,10.10.10.0/24
ip -n node address add 10.100.0.2/16 dev wg0
ip -n node link set wg0 up
ip -n node route add 10.10.10.0/24 dev wg0
second "{\"address\": \"10.100.0.1/16\", \"peers\": [{\"key\": \"$(cat /work/node.pub)\", \"allowed\": [\"10.100.0.2/32\"]}], \"remove\": []}"
console
from_node() { ip netns exec node ping -c 1 -W 3 "$@" >/dev/null; }
from_node 10.100.0.1 || fail "the computer isn't answered"
answered two || fail "the people's device lost its connection"
ip -n node address add 10.10.10.3/32 dev wg0
if from_node -I 10.10.10.3 10.10.10.1; then fail "the computer can use the address of a person's device"; fi
cp /work/home/answer.json /work/home/on.json
second null
console
if from_node 10.100.0.1; then fail "it is answered though the network is off"; fi
install -m 644 /work/home/on.json /work/home/answer.json
console
for _ in {1..10}; do
    if from_node 10.100.0.1; then break; fi
done
from_node 10.100.0.1 || fail "on again, the computer isn't answered"
say "4. a computer has a network of its own, off and on again"

if grep -qF -f /work/home/.nettrades/wireguard-console/wg-nodes.key /work/home/report.json; then fail "the report has the second private key"; fi
if grep -qF -f /work/server.key /work/home/report.json; then fail "the report has the private key"; fi
echo "PASSED"
