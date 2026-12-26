#!/bin/bash
# =============================================================================
# FILE: scripts/lib/go.sh
# PURPOSE:
#   The Go that builds the NODE program, until a release has it ready-made
#   (issue #639).
#
#   go_program FOLDER prints the path of a Go to use: the one on this computer
#   when it can fetch the version that nettrades-node/go.mod names (Go 1.21 and
#   later), else the pinned release below. That is downloaded into FOLDER, and
#   its SHA-256 is checked before it is unpacked. It needs no root, and works
#   where the system's own Go is too old (Debian 12, Ubuntu 22.04).
#
#   FOLDER is a cache: the download stays there, and a file that isn't the
#   pinned one is replaced by the next run.
#
#   To upgrade: the version and both digests from https://go.dev/dl/. It must
#   not be older than go.mod (src/core/tests/test_node_alone.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

GO_VERSION="1.26.12"
GO_SHA256_AMD64="625e6b3f7170876645a980a9c5813c1bba8b3182ba2d06f002b8dcbb599b9f1f"
GO_SHA256_ARM64="f9d17b1a3568a74cf5ff519f43de64dd6b90460fb0fc875324b3df8aba991428"

# go_new_enough PROGRAM
go_new_enough() {
    local v
    v="$(GOTOOLCHAIN=local "$1" env GOVERSION 2>/dev/null)" || return 1
    [[ "$v" =~ ^go1\.([0-9]+) ]] && (( BASH_REMATCH[1] >= 21 ))
}

go_program() {
    local folder="$1" own arch sha file
    for own in "$(command -v go || true)" /usr/local/go/bin/go; do
        if [[ -x "$own" ]] && go_new_enough "$own"; then echo "$own"; return 0; fi
    done
    own="$folder/go${GO_VERSION}/bin/go"
    if [[ -x "$own" ]]; then echo "$own"; return 0; fi
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64)  arch=amd64; sha="$GO_SHA256_AMD64" ;;
        Linux-aarch64) arch=arm64; sha="$GO_SHA256_ARM64" ;;
        *) echo "Go 1.21 or later is needed to build the NODE: https://go.dev/dl" >&2; return 1 ;;
    esac
    file="$folder/go${GO_VERSION}.linux-${arch}.tar.gz"
    mkdir -p "$folder"
    if ! echo "$sha  $file" | sha256sum -c --status - 2>/dev/null; then
        echo "Downloading Go ${GO_VERSION}, which builds the NODE program (65 MB)" >&2
        curl -fsSL --proto '=https' --tlsv1.2 --retry 3 -o "$file" "https://go.dev/dl/${file##*/}" \
            || { echo "Go could not be downloaded from go.dev." >&2; return 1; }
        if ! echo "$sha  $file" | sha256sum -c --status -; then
            echo "The Go that was downloaded is not the pinned one (SHA-256), so it isn't used." >&2
            return 1
        fi
    fi
    # Unpacked beside its place: a run that was cut off leaves no half there.
    mkdir -p "$folder/unpacking-${GO_VERSION}"
    tar -xzf "$file" -C "$folder/unpacking-${GO_VERSION}" --strip-components=1 || return 1
    mv -T "$folder/unpacking-${GO_VERSION}" "$folder/go${GO_VERSION}" || return 1
    echo "$own"
}
