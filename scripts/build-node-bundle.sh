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
# Windows runners and installs name the interpreter "python"; elsewhere "python3".
PY="${PYTHON:-$(command -v python3 || command -v python || true)}"
[[ -n "$PY" ]] || die "python3 not found"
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
    if node -e 'process.exit(require(process.argv[1]).llama_cpp.assets[process.argv[2]].build ? 0 : 1)' "$LOCK" "$target"; then
        # Engine built from pinned source (linux-arm64, see the lock file note).
        echo "== $target (engine from source)"
        rm -rf "$out" && mkdir -p "$out"
        (cd "$ROOT/nettrades-netsvc" && CGO_ENABLED=0 GOOS=$goos GOARCH=$goarch \
            go build -trimpath -ldflags "-s -w -X main.Version=$VERSION" -o "$out/nettrades-netsvc$exe" .)
        if [[ -n "${LLAMA_ARM64_BUILD:-}" ]]; then
            # Reuse an output of scripts/build-llama-arm64.sh (CI caching).
            cp -P "$LLAMA_ARM64_BUILD"/* "$out/"
        else
            "$ROOT/scripts/build-llama-arm64.sh" "$out"
        fi
        echo "$VERSION" > "$out/VERSION"
        echo "   $(find "$out" -mindepth 1 -maxdepth 1 | wc -l) files, $(du -sh "$out" | cut -f1) -> $out"
        if [[ "${NODE_BUNDLE_DEV:-}" != 1 ]]; then
            "$PY" "$ROOT/scripts/check-node-bundle.py" "$out" || die "$target bundle has unsatisfied dependencies (see above)"
        fi
        return
    fi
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
        "$PY" -I -c 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$archive" "$tmp"
    else
        tar -xzf "$archive" -C "$tmp"
    fi
    local src; src="$(dirname "$(find "$tmp" -name "llama-server$exe" -type f | head -1)")"
    [[ -n "$src" && -f "$src/llama-server$exe" ]] || die "llama-server not found in $file"
    # Keep the server and its libraries (symlinks preserved); drop the other tools.
    (cd "$src" && find . -maxdepth 1 \( -name "llama-server$exe" -o -name '*.so*' -o -name '*.dylib' \
        -o -name '*.dll' -o -name 'LICENSE*' \) -print0 | xargs -0 -I{} cp -P {} "$out/")
    rm -rf "$tmp"

    # 3. Windows: the Microsoft Visual C++ runtime, app-local. The upstream
    #    llama.cpp DLLs import msvcp140/vcruntime140/vcruntime140_1, which a
    #    clean Windows 10/11 does not have (found by check-node-bundle.py).
    #    Microsoft permits app-local deployment of these redistributable DLLs.
    #    Source: $VCRT_DIR, or the Visual Studio redist folder on a Windows
    #    build machine. A release bundle without them is refused.
    if [[ "$goos" == windows ]]; then
        local vcrt="${VCRT_DIR:-}"
        if [[ -z "$vcrt" ]] && command -v vswhere.exe >/dev/null 2>&1; then
            local vs; vs="$(vswhere.exe -latest -products '*' -property installationPath | tr -d '\r')"
            vcrt="$(find "$vs/VC/Redist/MSVC" -maxdepth 3 -type d -path '*/x64/Microsoft.VC*.CRT' 2>/dev/null | sort | tail -1)"
        fi
        local missing=0
        for d in msvcp140.dll vcruntime140.dll vcruntime140_1.dll; do
            if [[ -n "$vcrt" && -f "$vcrt/$d" ]]; then cp "$vcrt/$d" "$out/"; else missing=1; fi
        done
        if (( missing )); then
            if [[ "${NODE_BUNDLE_DEV:-}" == 1 ]]; then
                echo "WARN: Visual C++ runtime not bundled (NODE_BUNDLE_DEV=1): llama-server.exe will not start on a clean Windows"
            else
                die "Visual C++ runtime DLLs not found: set VCRT_DIR to a folder with msvcp140.dll, vcruntime140.dll, vcruntime140_1.dll (VS ...\\VC\\Redist\\MSVC\\<ver>\\x64\\Microsoft.VC143.CRT), or NODE_BUNDLE_DEV=1 for a dev build"
            fi
        fi
    fi

    # 4. WireGuard (Windows only; optional)
    if [[ "$goos" == windows ]]; then
        for d in wireguard.dll tunnel.dll; do
            if [[ -f "$ROOT/nettrades-netsvc/amd64/$d" ]]; then cp "$ROOT/nettrades-netsvc/amd64/$d" "$out/"
            else echo "WARN: $d missing (run scripts/windows/fetch-wireguard-dlls.sh); WireGuard will be unavailable"; fi
        done
    fi
    echo "$VERSION" > "$out/VERSION"
    echo "   $(find "$out" -mindepth 1 -maxdepth 1 | wc -l) files, $(du -sh "$out" | cut -f1) -> $out"

    # 5. Every library the bundle needs must be bundled or part of the OS.
    if [[ "${NODE_BUNDLE_DEV:-}" != 1 ]]; then
        "$PY" "$ROOT/scripts/check-node-bundle.py" "$out" || die "$target bundle has unsatisfied dependencies (see above)"
    fi
}

[[ -n "$TARGET" ]] || die "usage: $0 <linux-x64|linux-arm64|mac-arm64|win-x64|all> [version]"
if [[ "$TARGET" == all ]]; then
    for t in linux-x64 linux-arm64 mac-arm64 win-x64; do build_one "$t"; done
else
    build_one "$TARGET"
fi
