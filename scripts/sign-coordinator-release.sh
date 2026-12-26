#!/bin/bash
# =============================================================================
# FILE: scripts/sign-coordinator-release.sh
# =============================================================================
# PURPOSE:
#   Sign a release of the Coordinator before it is published (ADR-035,
#   ADR-041). Run on the maintainer's computer that holds the key, never in
#   the build system.
#
#   Usage:  sign-coordinator-release.sh DIR PRIVATE_KEY_FILE
#
#   DIR is what scripts/release/coordinator_release.py wrote. Prints what is
#   signed, writes coordinator-release.json.sig and checks it with the public
#   key. The bundle and every image are covered through their checksums.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
set -euo pipefail

dir="${1:?usage: sign-coordinator-release.sh DIR PRIVATE_KEY_FILE}"
key="${2:?usage: sign-coordinator-release.sh DIR PRIVATE_KEY_FILE}"
manifest="$dir/coordinator-release.json"
[[ -f "$manifest" ]] || { echo "sign-coordinator-release: no $manifest" >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
# The first line makes the signature good for a Coordinator's release only
# (nettrades-updater/internal/updater/manifest.go).
{ printf 'nettrades-coordinator-release-v1\n'; cat "$manifest"; } > "$work/text"
openssl pkeyutl -sign -rawin -inkey "$key" -in "$work/text" -out "$work/sig"
openssl pkey -in "$key" -pubout -out "$work/pub"
openssl pkeyutl -verify -rawin -pubin -inkey "$work/pub" -in "$work/text" -sigfile "$work/sig" > /dev/null
base64 -w0 < "$work/sig" > "$manifest.sig"
echo >> "$manifest.sig"
echo "Signed:"
cat "$manifest"
