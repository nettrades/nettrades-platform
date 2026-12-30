#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/build-node-bundle.sh
# PURPOSE:
#   Builds the per-platform Node bundle the Launcher ships (issue #70):
#
#     launcher/resources/node/<os>-<arch>/
#       nettrades-node[.exe]     Go daemon (static, CGO_ENABLED=0)
#       llama-server[.exe], rpc-server[.exe] + libs
#                                pinned llama.cpp release, SHA-256 checked
#       wireguard.dll, tunnel.dll  Windows only, if fetched; the installer needs them
#       model-catalog.json       the tested models, for "nettrades-node get"
#       python.zip               Python as WebAssembly, SHA-256 checked, for the
#                                code that a model writes
#       VERSION
#
#   electron-builder copies resources/node/${os}-${arch} to <resources>/node
#   (launcher/package.json extraResources); node-daemon.js finds the daemon
#   there and the daemon finds llama-server next to itself.
#
# USAGE:
#   scripts/build-node-bundle.sh <target> [version]
#     target: linux-x64 | linux-arm64 | mac-arm64 | win-x64 | all
#   scripts/build-node-bundle.sh engine <target> <folder>
#     puts only the engine into a folder; needs no Go (install-node.sh)
#   scripts/build-node-bundle.sh bundle <target> <folder>
#     builds the bundle into another folder, which is emptied first, for this
#     computer: lib/node-alone.sh starts the engine instead of the last check,
#     which is about other computers and needs binutils
#   LLAMA_CACHE=<dir> reuses downloaded archives (still hash-checked).
#
#   win-x64 is built in WSL or in Git Bash. It also ships the Visual C++
#   runtime, which comes with Visual Studio or its free Build Tools:
#   scripts/build-node-bundle.sh vc-runtime
#     prints the folder it is taken from; VCRT_DIR=<dir> sets another.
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
VERSION="$(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null || echo dev)"
# The version can be given for a bundle in its usual folder.
if [[ "$TARGET" != engine && "$TARGET" != bundle && -n "${2:-}" ]]; then VERSION="$2"; fi

die() { echo "ERROR: $*" >&2; exit 1; }
# Windows runners and installs name the interpreter "python"; elsewhere "python3".
PY="${PYTHON:-$(command -v python3 || command -v python || true)}"
[[ -n "$PY" ]] || die "python3 not found"
[[ "$VERSION" =~ ^[A-Za-z0-9._+-]{1,64}$ ]] || die "bad version string"

lock_get() { # <target> <field>
    "$PY" -I -c '
import json, sys
llama = json.load(open(sys.argv[1], encoding="utf-8"))["llama_cpp"]
asset = llama["assets"].get(sys.argv[2], {})
value = {**asset, "base": llama["base_url"]}.get(sys.argv[3])
if value is None:
    sys.exit(3)
sys.stdout.write(value if isinstance(value, str) else "yes")' "$LOCK" "$1" "$2"
}
sha256_of() {
    if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d" " -f1; else shasum -a 256 "$1" | cut -d" " -f1; fi
}

# The Microsoft Visual C++ runtime. The engine's DLLs import these three, which
# a clean Windows 10/11 does not have (found by check-node-bundle.py).
# Microsoft permits shipping the copies in Visual Studio's VC\Redist folder.
VC_DLLS=(msvcp140.dll vcruntime140.dll vcruntime140_1.dll)

has_vc_dlls() { # <folder>
    local d
    for d in "${VC_DLLS[@]}"; do [[ -f "$1/$d" ]] || return 1; done
}

# A Windows path as this shell has it: C:\x is /mnt/c/x in WSL, /c/x in Git Bash.
unix_path() {
    if command -v wslpath >/dev/null; then wslpath -u "$1"
    elif command -v cygpath >/dev/null; then cygpath -u "$1"
    else return 1; fi
}

# The folders of every Visual Studio on this Windows, one per line: those in
# its usual places, <year or version>/<edition>, and those that vswhere knows.
# Microsoft keeps vswhere in the same folder for every version, but it is not
# on the PATH. WSL can be set up so that it can't start it.
visual_studios() {
    local base folder
    for base in 'C:\Program Files' 'C:\Program Files (x86)'; do
        base="$(unix_path "$base")/Microsoft Visual Studio" || return 0
        for folder in "$base"/*/*; do echo "$folder"; done
        if [[ -x "$base/Installer/vswhere.exe" ]]; then
            { "$base/Installer/vswhere.exe" -products '*' -property installationPath 2>/dev/null || true; } \
                | tr -d '\r' | while IFS= read -r folder; do unix_path "$folder"; done
        fi
    done
}

# Prints the folder with the runtime: $VCRT_DIR, or the newest there is.
vc_runtime() {
    local studio folder version newest
    if [[ -n "${VCRT_DIR:-}" ]]; then
        has_vc_dlls "$VCRT_DIR" || die "VCRT_DIR ($VCRT_DIR) must have ${VC_DLLS[*]}"
        echo "$VCRT_DIR"
        return
    fi
    newest="$(visual_studios | while IFS= read -r studio; do
        for folder in "$studio"/VC/Redist/MSVC/*/x64/Microsoft.VC*.CRT; do
            version="${folder%/x64/*}"
            if has_vc_dlls "$folder"; then printf '%s\t%s\n' "${version##*/}" "$folder"; fi
        done
    done | sort -V | tail -1)"
    [[ -n "$newest" ]] || die "Visual C++ runtime not found (${VC_DLLS[*]}). On Windows, install Visual Studio or its free Build Tools with \"Desktop development with C++\", or set VCRT_DIR to a folder that has them."
    echo "${newest#*$'\t'}"
}

# The engine of the pinned release: llama-server, rpc-server and what they need.
engine_into() { # <target> <folder>
    local target="$1" out="$2" exe="" file sha base
    if [[ "$target" == win-* ]]; then exe=".exe"; fi
    file="$(lock_get "$target" file)" || die "no lock entry for $target"
    sha="$(lock_get "$target" sha256)"
    base="$(lock_get "$target" base)"
    [[ "$file" =~ ^llama-b[0-9]+-bin-[a-z0-9-]+\.(tar\.gz|zip)$ ]] || die "unexpected asset name $file"
    [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || die "bad sha256 for $target"
    [[ "$base" =~ ^https://github\.com/ggml-org/llama\.cpp/releases/download/b[0-9]+/$ ]] || die "unexpected base_url"

    mkdir -p "$out" "$CACHE"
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
    # Keep the server, its libraries (symlinks preserved) and rpc-server, which
    # a GPU worker runs; drop the other tools. The NODE looks for "rpc-server".
    (cd "$src" && find . -maxdepth 1 \( -name "llama-server$exe" -o -name '*.so*' -o -name '*.dylib' \
        -o -name '*.dll' -o -name 'LICENSE*' \) -print0 | xargs -0 -I{} cp -P {} "$out/")
    if [[ -f "$src/ggml-rpc-server$exe" ]]; then cp "$src/ggml-rpc-server$exe" "$out/rpc-server$exe"; fi
    rm -rf "$tmp"
}

# Python for the code that a model writes: one file for every platform.
python_into() { # <folder>
    local url sha archive
    read -r url sha < <("$PY" -I -c '
import json, sys
python = json.load(open(sys.argv[1], encoding="utf-8"))["python"]
print(python["url"], python["sha256"])' "$LOCK" | tr -d '\r')
    [[ "$url" =~ ^https://github\.com/brettcannon/cpython-wasi-build/releases/download/v[0-9.]+/python-[0-9.]+-wasi_sdk-[0-9]+\.zip$ ]] || die "unexpected address of Python"
    [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || die "bad sha256 for Python"
    mkdir -p "$1" "$CACHE"
    archive="$CACHE/${url##*/}"
    if [[ ! -f "$archive" ]] || [[ "$(sha256_of "$archive")" != "$sha" ]]; then
        curl -fsSL --proto '=https' --tlsv1.2 -o "$archive.part" "$url"
        [[ "$(sha256_of "$archive.part")" == "$sha" ]] || { rm -f "$archive.part"; die "${url##*/} isn't the pinned file"; }
        mv "$archive.part" "$archive"
    fi
    cp "$archive" "$1/python.zip"
}

# go.mod names the Go that the NODE needs. With GOTOOLCHAIN=auto an older Go
# fetches that one and checks it against Go's public checksum list, also where
# the person's own setting is "local". install-node.sh does the same.
build_one() { # <target> [folder]
    local target="$1" goos goarch exe="" vcrt=""
    case "$target" in
        linux-x64) goos=linux; goarch=amd64 ;;
        linux-arm64) goos=linux; goarch=arm64 ;;
        mac-arm64) goos=darwin; goarch=arm64 ;;
        win-x64) goos=windows; goarch=amd64; exe=".exe" ;;
        *) die "unknown target $target" ;;
    esac
    local out="${2:-$OUT_ROOT/$target}"
    if lock_get "$target" build >/dev/null; then
        # Engine built from pinned source (linux-arm64, see the lock file note).
        echo "== $target (engine from source)"
        rm -rf "$out" && mkdir -p "$out"
        (cd "$ROOT/nettrades-node" && CGO_ENABLED=0 GOOS=$goos GOARCH=$goarch GOTOOLCHAIN=auto \
            go build -trimpath -ldflags "-s -w -X main.Version=$VERSION" -o "$out/nettrades-node$exe" .)
        if [[ -n "${LLAMA_ARM64_BUILD:-}" ]]; then
            # Reuse an output of scripts/build-llama-arm64.sh (CI caching).
            cp -P "$LLAMA_ARM64_BUILD"/* "$out/"
        else
            "$ROOT/scripts/build-llama-arm64.sh" "$out"
        fi
        cp "$ROOT/launcher/model-catalog.json" "$out/"
        python_into "$out"
        echo "$VERSION" > "$out/VERSION"
        echo "   $(find "$out" -mindepth 1 -maxdepth 1 | wc -l) files, $(du -sh "$out" | cut -f1) -> $out"
        if [[ "${NODE_BUNDLE_DEV:-}" != 1 ]]; then
            "$PY" "$ROOT/scripts/check-node-bundle.py" "$out" || die "$target bundle has unsatisfied dependencies (see above)"
        fi
        return
    fi
    echo "== $target"
    # First, because the steps below take minutes. A release bundle without
    # the runtime is refused.
    if [[ "$goos" == windows ]] && ! vcrt="$(vc_runtime)"; then
        [[ "${NODE_BUNDLE_DEV:-}" == 1 ]] || die "$target needs it (see above). NODE_BUNDLE_DEV=1 builds without it, to test on a computer that has it."
        echo "WARN: Visual C++ runtime not bundled (NODE_BUNDLE_DEV=1): llama-server.exe will not start on a clean Windows"
    fi
    rm -rf "$out" && mkdir -p "$out" "$CACHE"

    # 1. Daemon
    (cd "$ROOT/nettrades-node" && CGO_ENABLED=0 GOOS=$goos GOARCH=$goarch GOTOOLCHAIN=auto \
        go build -trimpath -ldflags "-s -w -X main.Version=$VERSION" -o "$out/nettrades-node$exe" .)

    # 2. The engine, the list of tested models, and Python
    engine_into "$target" "$out"
    cp "$ROOT/launcher/model-catalog.json" "$out/"
    python_into "$out"

    # 3. Windows: the Visual C++ runtime, next to the engine.
    if [[ -n "$vcrt" ]]; then
        echo "   Visual C++ runtime from $vcrt"
        cp "${VC_DLLS[@]/#/$vcrt/}" "$out/"
    fi

    # 4. WireGuard (Windows only; optional)
    if [[ "$goos" == windows ]]; then
        for d in wireguard.dll tunnel.dll; do
            if [[ -f "$ROOT/nettrades-node/amd64/$d" ]]; then cp "$ROOT/nettrades-node/amd64/$d" "$out/"
            else echo "WARN: $d missing (run scripts/windows/fetch-wireguard-dlls.sh); WireGuard will be unavailable"; fi
        done
    fi
    echo "$VERSION" > "$out/VERSION"
    echo "   $(find "$out" -mindepth 1 -maxdepth 1 | wc -l) files, $(du -sh "$out" | cut -f1) -> $out"

    # 5. Every library the bundle needs must be bundled or part of the OS.
    if [[ "${NODE_BUNDLE_DEV:-}" != 1 && -z "${2:-}" ]]; then
        "$PY" "$ROOT/scripts/check-node-bundle.py" "$out" || die "$target bundle has unsatisfied dependencies (see above)"
    fi
}

[[ -n "$TARGET" ]] || die "usage: $0 <linux-x64|linux-arm64|mac-arm64|win-x64|all|vc-runtime> [version], or $0 engine|bundle <target> <folder>"
if [[ "$TARGET" != vc-runtime && "$TARGET" != engine ]]; then
    command -v go >/dev/null || die "Go is needed to build the NODE. Install it (Ubuntu: sudo apt install golang-go; others: https://go.dev/dl) and start again."
fi
if [[ "$TARGET" == vc-runtime ]]; then
    vc_runtime
elif [[ "$TARGET" == engine ]]; then
    [[ $# -eq 3 ]] || die "usage: $0 engine <target> <folder>"
    engine_into "$2" "$3"
elif [[ "$TARGET" == bundle ]]; then
    [[ $# -eq 3 && "$3" == /* ]] || die "usage: $0 bundle <target> <folder>, with the full path of the folder"
    [[ "$2" == linux-x64 ]] || die "bundle: linux-x64 is the one that can be installed from a script"
    build_one "$2" "$3"
elif [[ "$TARGET" == all ]]; then
    for t in linux-x64 linux-arm64 mac-arm64 win-x64; do build_one "$t"; done
else
    build_one "$TARGET"
fi
