#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/build-node-bundle.sh
# PURPOSE:
#   Builds the per-platform Node bundle the Launcher ships (issue #70):
#
#     launcher/resources/node/<os>-<arch>/
#       nettrades-netsvc[.exe]     Go daemon (static, CGO_ENABLED=0)
#       llama-server[.exe] + libs  pinned llama.cpp release, SHA-256 checked
#       wireguard.dll, tunnel.dll  Windows only, if fetched
#       VERSION
#
#   electron-builder copies resources/node/${os}-${arch} to <resources>/node
#   (launcher/package.json extraResources); node-daemon.js finds the daemon
#   there and the daemon finds llama-server next to itself.
#
# USAGE:
#   scripts/build-node-bundle.sh <target> [version]
#     target: linux-x64 | linux-arm64 | mac-arm64 | win-x64 | all
#   LLAMA_CACHE=<dir> reuses downloaded archives (still hash-checked).
#
# No shell string is ever built from the lock file: values are validated
# against strict patterns before use.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCK="$ROOT/launcher/node-runtime.lock.json"
OUT_ROOT="$ROOT/launcher/resources/node"
CACHE="${LLAMA_CACHE:-$ROOT/.cache/llama}"
TARGET="${1:-}"
VERSION="${2:-$(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null || echo dev)}"

die() { echo "ERROR: $*" >&2; exit 1; }
[[ "$VERSION" =~ ^[A-Za-z0-9._+-]{1,64}$ ]] || die "bad version string"

lock_get() { # <target> <field>
    node -e '
const l = require(process.argv[1]).llama_cpp, a = l.assets[process.argv[2]];
if (!a) process.exit(3);
const v = { file: a.file, sha256: a.sha256, base: l.base_url }[process.argv[3]];
if (v === undefined) process.exit(4);
process.stdout.write(v);' "$LOCK" "$1" "$2"
}

sha256_of() {
    if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d" " -f1; else shasum -a 256 "$1" | cut -d" " -f1; fi
}

build_one() {
    local target="$1" goos goarch exe=""
    case "$target" in
        linux-x64) goos=linux; goarch=amd64 ;;
        linux-arm64) goos=linux; goarch=arm64 ;;
        mac-arm64) goos=darwin; goarch=arm64 ;;
        win-x64) goos=windows; goarch=amd64; exe=".exe" ;;
        *) die "unknown target $target" ;;
    esac
    local out="$OUT_ROOT/$target"
    local file sha base
    file="$(lock_get "$target" file)" || die "no lock entry for $target"
    sha="$(lock_get "$target" sha256)"
    base="$(lock_get "$target" base)"
    [[ "$file" =~ ^llama-b[0-9]+-bin-[a-z0-9-]+\.(tar\.gz|zip)$ ]] || die "unexpected asset name $file"
    [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || die "bad sha256 for $target"
    [[ "$base" =~ ^https://github\.com/ggml-org/llama\.cpp/releases/download/b[0-9]+/$ ]] || die "unexpected base_url"

    echo "== $target"
    rm -rf "$out" && mkdir -p "$out" "$CACHE"

    # 1. Daemon
    (cd "$ROOT/nettrades-netsvc" && CGO_ENABLED=0 GOOS=$goos GOARCH=$goarch \
        go build -trimpath -ldflags "-s -w -X main.Version=$VERSION" -o "$out/nettrades-netsvc$exe" .)

    # 2. llama.cpp, hash-checked
    local archive="$CACHE/$file"
    if [[ ! -f "$archive" ]] || [[ "$(sha256_of "$archive")" != "$sha" ]]; then
        curl -fsSL --proto '=https' --tlsv1.2 -o "$archive.part" "$base$file"
        mv "$archive.part" "$archive"
    fi
    local got; got="$(sha256_of "$archive")"
    [[ "$got" == "$sha" ]] || { rm -f "$archive"; die "$file sha256 $got != pinned $sha"; }

    local tmp; tmp="$(mktemp -d)"
    if [[ "$file" == *.zip ]]; then
        python3 -I -c 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$archive" "$tmp"
    else
        tar -xzf "$archive" -C "$tmp"
    fi
    local src; src="$(dirname "$(find "$tmp" -name "llama-server$exe" -type f | head -1)")"
    [[ -n "$src" && -f "$src/llama-server$exe" ]] || die "llama-server not found in $file"
    # Keep the server and its libraries (symlinks preserved); drop the other tools.
    (cd "$src" && find . -maxdepth 1 \( -name "llama-server$exe" -o -name '*.so*' -o -name '*.dylib' \
        -o -name '*.dll' -o -name 'LICENSE*' \) -print0 | xargs -0 -I{} cp -P {} "$out/")
    rm -rf "$tmp"

    # 3. WireGuard (Windows only; optional)
    if [[ "$goos" == windows ]]; then
        for d in wireguard.dll tunnel.dll; do
            if [[ -f "$ROOT/nettrades-netsvc/amd64/$d" ]]; then cp "$ROOT/nettrades-netsvc/amd64/$d" "$out/"
            else echo "WARN: $d missing (run scripts/windows/fetch-wireguard-dlls.sh); WireGuard will be unavailable"; fi
        done
    fi
    echo "$VERSION" > "$out/VERSION"
    echo "   $(ls "$out" | wc -l) files, $(du -sh "$out" | cut -f1) -> $out"
}

[[ -n "$TARGET" ]] || die "usage: $0 <linux-x64|linux-arm64|mac-arm64|win-x64|all> [version]"
if [[ "$TARGET" == all ]]; then
    for t in linux-x64 linux-arm64 mac-arm64 win-x64; do build_one "$t"; done
else
    build_one "$TARGET"
fi
