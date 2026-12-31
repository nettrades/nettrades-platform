#!/bin/bash
# =============================================================================
# FILE: scripts/init-node-tls.sh
# =============================================================================
# PURPOSE:
#   Make, or renew, the certificate the Coordinator serves NODE traffic with
#   (issue #192, src/core/node_tls.py).
#
#   The first run makes the Coordinator's NODE certificate authority and a
#   server certificate for the addresses NODEs connect to. Later runs renew
#   the server certificate (do it at least once a year; it lasts 397 days)
#   or add addresses. The authority is kept, so enrolled NODEs need nothing.
#
#   Usage:  init-node-tls.sh [--take-over] [NAME ...]
#     --take-over  this installation is in force now, in place of the one on
#           another computer (#669). NODEs that have worked with this one refuse
#           the other. restore.sh does it when it restores a recovery kit.
#     NAME  an IP address or host name NODEs use to reach this Coordinator,
#           for example its WireGuard address. Without names the script uses
#           NODE_TLS_NAMES from deploy/docker/.env (comma separated), then
#           HUB_BIND_IP when that is not a loopback address.
#
#   The certificate is always valid for 127.0.0.1 and localhost too, so that a
#   NODE on this computer can enrol (https://127.0.0.1:8443). It needs TLS like
#   any other: Docker forwards its request, so the Coordinator can't see that
#   it came from this computer.
#
#   Files: deploy/docker/secrets/node-tls/ (mode 700, owned by this user),
#   mounted read-only into langgraph-server at /run/node-tls: the server
#   certificate and key, and the authority's certificate.
#   The authority's private key is in deploy/docker/secrets/node-tls-ca/
#   (mode 700), which no service mounts; only this script does, while it
#   issues the certificate. Back it up. It can be kept offline between
#   renewals: put ca.key back in that folder to renew.
#
#   The certificate is made inside the Coordinator's own image, so the host
#   needs no Python packages. It prints the pin; enrolment tokens carry it.
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DOCKER_DIR="$PROJECT_ROOT/deploy/docker"
# shellcheck source=scripts/lib/key-files.sh
source "$SCRIPT_DIR/lib/key-files.sh"
TLS_DIR="$DOCKER_DIR/secrets/node-tls"
CA_DIR="$DOCKER_DIR/secrets/node-tls-ca"
ENV_FILE="$DOCKER_DIR/.env"

# Read one KEY=value from .env without running it as shell code.
env_value() {
    [[ -f "$ENV_FILE" ]] || return 0
    { grep -E "^$1=" "$ENV_FILE" || true; } | tail -1 | cut -d= -f2- | tr -d '"'"'"' \r'
    return 0
}

# Always make the folder, owned by this user: if Docker made it on first
# start it would belong to root, and later runs could not write to it.
mkdir -p "$TLS_DIR" "$CA_DIR"
chmod 700 "$DOCKER_DIR/secrets" "$TLS_DIR" "$CA_DIR"

args=(init --dir /out --ca-dir /ca)
if [[ "${1:-}" == --take-over ]]; then
    args+=(--take-over)
    shift
fi
if [[ "${1:-}" == -* ]]; then
    echo "init-node-tls: unknown option $1. Usage: init-node-tls.sh [--take-over] [NAME ...]" >&2
    exit 2
fi
names=("$@")
if [[ ${#names[@]} -eq 0 ]]; then
    configured="$(env_value NODE_TLS_NAMES)"
    if [[ -n "$configured" ]]; then
        IFS=',' read -r -a names <<< "$configured"
    else
        bind="$(env_value HUB_BIND_IP)"
        case "$bind" in
            ""|127.*|localhost|::1) ;;
            *) names=("$bind") ;;
        esac
    fi
fi
if [[ ${#names[@]} -eq 0 ]]; then
    echo "init-node-tls: no NODE address set (NODE_TLS_NAMES or HUB_BIND_IP in .env)."
    echo "init-node-tls: NODEs can only enrol from this computer until one is set."
fi
for own in 127.0.0.1 localhost; do
    [[ " ${names[*]} " == *" $own "* ]] || names+=("$own")
done

for n in "${names[@]}"; do
    [[ -n "$n" ]] && args+=(--name "$n")
done

cd "$DOCKER_DIR"
pin="$(docker compose run --rm --no-deps -T \
    --user "$(id -u):$(id -g)" \
    -v "$TLS_DIR:/out" \
    -v "$CA_DIR:/ca" \
    langgraph-server python node_tls.py "${args[@]}")"

echo "NODE TLS certificate ready for: ${names[*]}"
echo "Pin (NODEs check it; enrolment tokens carry it): $pin"

# For the reminder on the administrator screen (#240). When the database isn't
# running yet, the next backup records it.
nettrades_record_key_files "$DOCKER_DIR" || true
