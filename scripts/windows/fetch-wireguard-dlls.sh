#!/bin/bash
# =============================================================================
# FILE: scripts/windows/fetch-wireguard-dlls.sh
# PURPOSE:
#   Ensures the WireGuard DLLs (tunnel.dll and wireguard.dll) are present.
#   If they are not, it calls build-wireguard-dlls.sh to build them from source.
# USAGE:
#   scripts/windows/fetch-wireguard-dlls.sh [amd64|x86|arm64 ...]
#     The architectures that are needed; without any, all three. The Windows
#     installer needs amd64 (launcher/package.json, prebuild:win).
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_DIR="$SCRIPT_DIR/../../nettrades-netsvc"

NEEDED=("$@")
(( $# )) || NEEDED=(amd64 x86 arm64)

all_present=true
for arch in "${NEEDED[@]}"; do
    [[ "$arch" =~ ^(amd64|x86|arm64)$ ]] || { echo "ERROR: unknown architecture $arch" >&2; exit 1; }
    if [[ ! -f "$SERVICE_DIR/$arch/tunnel.dll" ]] || [[ ! -f "$SERVICE_DIR/$arch/wireguard.dll" ]]; then
        all_present=false
        break
    fi
done

if [[ "$all_present" == "true" ]]; then
    echo "✅ WireGuard DLLs for ${NEEDED[*]} are already present. Skipping build."
    exit 0
fi

echo "--- WireGuard DLLs are missing. Starting build process..."
bash "$SCRIPT_DIR/build-wireguard-dlls.sh"
