#!/bin/bash
# =============================================================================
# FILE: scripts/configure-hub-for-spokes.sh
# =============================================================================
# PURPOSE:
#   On a Coordinator: creates a single-use enrolment token for one GPU
#   worker (ADR-047, #322) and writes it to a file only you can read. Copy
#   the file to the worker and run there:
#
#       sudo ./scripts/install-spoke.sh --coordinator=<THIS COORDINATOR> \
#           --token-file=<THE FILE>
#
#   The token is the Coordinator's join token: the enrolment token and the
#   certificate of the Coordinator's NODE authority, so the worker pins the
#   Coordinator at enrolment (#192). It is used once, expires (one hour by
#   default) and is stored on the Coordinator only as a hash.
#
# USAGE:
#   ./scripts/configure-hub-for-spokes.sh [--out=FILE] [--ttl=SECONDS]
#
#   --out=FILE      Where to write the token. Default: gpu-worker-token.txt
#                   in the current folder. Refused if the file exists.
#   --ttl=SECONDS   How long the token is valid: 60 to 86400. Default 3600.
#
# SECRETS:
#   The service key (LANGGRAPH_API_KEY in deploy/docker/.env) goes to curl on
#   its standard input, never on its command line, where other users could
#   read it in the process list. The token is written to the file (mode
#   600) and never printed.
#
# NEEDS:
#   The Coordinator running (deploy/docker), with NODE TLS set up
#   (scripts/init-node-tls.sh); curl and jq.
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

set -euo pipefail

die() { echo "ERROR: $*" >&2; exit 1; }

OUT="gpu-worker-token.txt"
TTL=3600
while [[ $# -gt 0 ]]; do
    case "$1" in
        --out=*) OUT="${1#*=}" ;;
        --out)   OUT="${2:-}"; shift ;;
        --ttl=*) TTL="${1#*=}" ;;
        --ttl)   TTL="${2:-}"; shift ;;
        -h|--help)
            awk '/^# PURPOSE:/ {on=1} /^# SPDX/ {exit} on {sub(/^# ?/, ""); print}' "$0"
            exit 0 ;;
        *) die "Unknown option: $1 (see --help)" ;;
    esac
    shift
done
if ! [[ "$TTL" =~ ^[0-9]+$ ]] || (( TTL < 60 || TTL > 86400 )); then
    die "--ttl must be 60 to 86400 seconds."
fi
[[ -n "$OUT" ]] || die "--out needs a file name."
[[ ! -e "$OUT" ]] || die "$OUT exists: choose another --out, or delete it first (a token is used once)."
command -v curl >/dev/null || die "curl is required."
command -v jq >/dev/null || die "jq is required."

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$SCRIPT_DIR/../deploy/docker/.env"
[[ -f "$ENV_FILE" ]] || die "$ENV_FILE not found: run this on the Coordinator, after nettrades-setup.sh."

# Read only the two settings needed, without running the file as a script.
# The value is read as Docker Compose reads it: one pair of surrounding
# quotes, single or double, is removed. phase-env.sh writes every generated
# secret in single quotes (KEY='...'); a key sent with its quotes would not
# match the one the Coordinator was started with.
env_value() {
    sed -n "s/^$1=//p" "$ENV_FILE" | tail -1 | tr -d '\r' \
        | sed -e "s/^'\(.*\)'$/\1/" -e 's/^"\(.*\)"$/\1/'
}
API_KEY="$(env_value LANGGRAPH_API_KEY)"
BIND_IP="$(env_value HUB_BIND_IP)"
BIND_IP="${BIND_IP:-127.0.0.1}"
[[ -n "$API_KEY" ]] || die "LANGGRAPH_API_KEY is not set in $ENV_FILE."
[[ "$BIND_IP" =~ ^[0-9.]+$ ]] || die "HUB_BIND_IP in $ENV_FILE is not an IPv4 address."

# Ask the Coordinator for the token. curl reads its header, with the key,
# from standard input (--config -), and the answer goes to a private
# temporary file that is removed on exit.
umask 077
ANSWER="$(mktemp)"
trap 'rm -f "$ANSWER"' EXIT
BODY="$(jq -cn --argjson ttl "$TTL" '{role: "rpc_worker", ttl_seconds: $ttl}')"
HTTP_CODE="$(printf 'header = "X-API-Key: %s"\n' "$API_KEY" | curl -sS --config - \
    -o "$ANSWER" -w '%{http_code}' --max-time 15 \
    -H 'Content-Type: application/json' --data "$BODY" \
    "http://${BIND_IP}:8000/nodes/enrolment-tokens")" \
    || die "The Coordinator's API at http://${BIND_IP}:8000 did not answer. Is the stack running (deploy/docker)?"
API_KEY=""
[[ "$HTTP_CODE" == "201" ]] || die "The Coordinator refused to create a token (HTTP $HTTP_CODE): $(jq -r '.detail // empty' "$ANSWER" 2>/dev/null | head -c 300)"

JOIN="$(jq -r '.join_token // empty' "$ANSWER")"
[[ -n "$JOIN" ]] || die "The Coordinator has no NODE TLS set up, so a GPU worker could not pin it. Run scripts/init-node-tls.sh, restart the stack, then run this again."
PIN="$(jq -r '.ca_pin // empty' "$ANSWER")"
EXPIRES="$(jq -r '.expires_at // empty' "$ANSWER")"

# The token file: created new, mode 600 (umask), never overwritten.
( set -o noclobber; printf '%s\n' "$JOIN" > "$OUT" ) || die "Could not create $OUT."
JOIN=""

echo "Enrolment token for one GPU worker written to: $OUT (mode 600)"
echo "  Valid until: ${EXPIRES}"
echo "  Coordinator fingerprint: ${PIN}"
echo "    (the worker shows the same fingerprint when it enrols)"
echo ""
echo "Copy $OUT to the worker (for example with scp), keep it private, and run there:"
echo "    sudo ./scripts/install-spoke.sh --coordinator=${BIND_IP} --token-file=$(basename "$OUT")"
if [[ "$BIND_IP" == "127.0.0.1" ]]; then
    echo ""
    echo "Note: HUB_BIND_IP is 127.0.0.1, so other computers can't reach this Coordinator."
    echo "      Set HUB_BIND_IP to this computer's LAN or WireGuard address in $ENV_FILE and restart the stack."
fi
