#!/bin/bash
# =============================================================================
# FILE: scripts/release/build-updaters.sh
# PURPOSE:
#   Build the Coordinator's updater for every kind of processor, for a release.
#   One file each, with nothing beside it that a server would need.
#
#   Usage:  build-updaters.sh FOLDER      writes FOLDER/amd64 and FOLDER/arm64
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -euo pipefail

out="$(realpath -m "${1:?usage: build-updaters.sh FOLDER}")"
mkdir -p "$out"
cd "$(dirname "${BASH_SOURCE[0]}")/../../nettrades-updater"
for arch in amd64 arm64; do
    CGO_ENABLED=0 GOOS=linux GOARCH="$arch" go build -trimpath -o "$out/$arch" .
done
