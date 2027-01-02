#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/check-macos-service.sh
# PURPOSE:
#   Installs the NODE as a service on a Mac, looks whether it answers, and
#   removes it (#101). The workflow node-bundles.yml runs it on a runner that is
#   thrown away. It refuses to run where a NODE is installed already.
#
#   The NODE has no engine here, so it doesn't answer questions. What is tested
#   is the service: a LaunchAgent that macOS accepts and starts.
#
# USAGE:   scripts/check-macos-service.sh
# EXITS:   0 - it works; 1 - it doesn't
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
set -euo pipefail

[[ "$(uname)" == Darwin ]] || { echo "This is for a Mac." >&2; exit 1; }
cd "$(dirname "${BASH_SOURCE[0]}")/../nettrades-node"

label=ai.nettrades.node
plist="$HOME/Library/LaunchAgents/$label.plist"
service="gui/$(id -u)/$label"
[[ ! -e "$plist" ]] || { echo "A NODE is installed here already; nothing was done." >&2; exit 1; }

bundle="$(mktemp -d)"
go build -o "$bundle/nettrades-node" .
# What it says about itself when something below fails.
told() {
    launchctl print "$service" || true
    tail -n 40 "$HOME/Library/Logs/NETTRADES/node.log" || true
}
trap told ERR

"$bundle/nettrades-node" install
plutil -lint "$plist"
plutil -extract AssociatedBundleIdentifiers raw "$plist"

answer() {
    local said=""
    for _ in $(seq 30); do
        if said="$(curl -fsS --max-time 2 http://127.0.0.1:47800/health)"; then break; fi
        sleep 1
    done
    echo "health: $said"
    [[ -n "$said" ]]
}
answer
echo "Installing it again, as an update does"
"$bundle/nettrades-node" install
answer

"$bundle/nettrades-node" uninstall
[[ ! -e "$plist" ]]
trap - ERR
# macOS lets it finish first.
for _ in $(seq 30); do
    launchctl print "$service" >/dev/null 2>&1 || break
    sleep 1
done
if launchctl print "$service" >/dev/null 2>&1; then
    echo "The service is still there." >&2
    exit 1
fi
echo "The service was installed, answered, and is gone."
