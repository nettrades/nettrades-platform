#!/bin/bash
# =============================================================================
# FILE: scripts/windows/fetch-wireguard-dlls.sh
# PURPOSE:
#   Puts tunnel.dll and wireguard.dll into nettrades-node/amd64, from where
#   scripts/build-node-bundle.sh takes them into the Windows installer. What
#   they are made of, and which versions, is in builder/Dockerfile.
#
#   Needs Docker. It takes a few minutes the first time, and nothing when the
#   files of these versions are there already.
# USAGE:
#   scripts/windows/fetch-wireguard-dlls.sh [amd64]
#     The Launcher and the NODE exist for 64-bit Windows on Intel and AMD only.
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILDER="$SCRIPT_DIR/builder"
OUT="$(cd "$SCRIPT_DIR/../.." && pwd)/nettrades-node/amd64"

[[ "${1:-amd64}" == amd64 && $# -le 1 ]] || { echo "ERROR: there is a NODE for amd64 only, not for: $*" >&2; exit 1; }

# What the files are made of. A new version makes them again.
source_id="$(cat "$BUILDER/Dockerfile" "$BUILDER/go.mod" "$BUILDER/go.sum" | sha256sum | cut -d' ' -f1)"
if [[ -s "$OUT/tunnel.dll" && -s "$OUT/wireguard.dll" && "$(cat "$OUT/SOURCE" 2>/dev/null)" == "$source_id" ]]; then
    echo "The WireGuard files for Windows are there already."
    exit 0
fi

command -v docker > /dev/null || { echo "ERROR: Docker makes the WireGuard files for Windows, and it is not installed." >&2; exit 1; }
echo "Making the WireGuard files for Windows. This takes a few minutes, once."
new="$(mktemp -d)"
trap 'rm -rf "$new"' EXIT
docker build --quiet --platform linux/amd64 --output "type=local,dest=$new" "$BUILDER"
for file in tunnel.dll wireguard.dll; do
    # "MZ": a program file of Windows, and not something else of that name.
    [[ "$(head -c 2 "$new/$file")" == MZ ]] || { echo "ERROR: $file was not made" >&2; exit 1; }
done
mkdir -p "$OUT"
if [[ ! -w "$OUT" ]]; then
    echo "ERROR: you can't write to $OUT. It is made again by this script, so remove it and start again:" >&2
    echo "  sudo rm -r '$OUT'" >&2
    exit 1
fi
# Old files are removed first: they can belong to another account, for example
# root when a container made them, and then can be replaced but not written to.
rm -f "$OUT/SOURCE" "$OUT/tunnel.dll" "$OUT/wireguard.dll"
cp "$new/tunnel.dll" "$new/wireguard.dll" "$OUT/"
echo "$source_id" > "$OUT/SOURCE" # last: without it, they are made again
echo "Done: $OUT"
