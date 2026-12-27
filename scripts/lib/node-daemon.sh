#!/bin/bash
# =============================================================================
# FILE: scripts/lib/node-daemon.sh
# PURPOSE:
#   build_node_daemon: builds the NODE daemon (nettrades-node) of a GPU worker
#   from this copy of the repository, as NODE_BIN in NODE_DIR. Sourced by
#   scripts/install-node.sh, which sets SCRIPT_DIR, REPO_ROOT, NODE_DIR and
#   NODE_BIN and has the log functions.
#
#   Built from this repository, so the daemon matches the installer. The Go
#   toolchain is the exact version go.mod names (GOTOOLCHAIN=auto), and every
#   module is checked against go.sum and the Go checksum database
#   (GOSUMDB=sum.golang.org); -mod=readonly refuses a go.mod or go.sum that
#   would need changing. The build runs in a clean environment, so settings
#   that change those checks can't come in from the caller's environment.
#   CGO_ENABLED=0: one static binary.
#
#   show_wireguard_key: --wireguard-key. The daemon makes the computer's key;
#   only the public half is shown.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

build_node_daemon() {
    local src="$REPO_ROOT/nettrades-node" version cache="/var/cache/nettrades/go" go
    [[ -f "$src/go.mod" ]] || die "The NODE daemon's source is not at $src: run this installer from a full copy of the repository."
    version="$(git -C "$REPO_ROOT" describe --tags --always --dirty 2>/dev/null || echo unknown)"
    [[ "$version" =~ ^[A-Za-z0-9._+-]+$ ]] || version="unknown"
    install -d -m 0700 "$cache" "$NODE_DIR"
    # shellcheck source=scripts/lib/go.sh
    source "$SCRIPT_DIR/lib/go.sh"
    go="$(go_program "$cache")" || die "The NODE daemon can't be built without Go (see above)."
    (
        cd "$src"
        env -i PATH="/usr/bin:/bin" HOME=/root \
            GOPATH="$cache/path" GOCACHE="$cache/build" GOMODCACHE="$cache/mod" \
            GOTOOLCHAIN=auto GOSUMDB=sum.golang.org GOPROXY=https://proxy.golang.org,direct \
            GOFLAGS=-mod=readonly CGO_ENABLED=0 \
            "$go" build -trimpath -ldflags "-s -w -X main.Version=${version}" -o "${NODE_BIN}.new" .
    ) || die "The NODE daemon did not build (see the go output above)."
    chmod 0755 "${NODE_BIN}.new"
    mv -f "${NODE_BIN}.new" "$NODE_BIN"
    log_success "nettrades-node ${version} installed in ${NODE_DIR}"
}

show_wireguard_key() {
    local key
    [[ $EUID -eq 0 ]] || die "This script must be run as root. Use: sudo $0 --wireguard-key"
    log_step "This computer's WireGuard key"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates git
    build_node_daemon
    key="$("$NODE_BIN" wireguard key)" || die "The key could not be made (see above)."
    echo ""
    echo "The WireGuard public key of this computer:"
    echo ""
    echo "    ${key}"
    echo ""
    echo "Give it to the Coordinator's administrator. The configuration you get back goes"
    echo "to --wireguard-config=FILE. It needs no PrivateKey: that one stays on this computer."
}
