#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/check-macos-engine.sh
# PURPOSE:
#   Looks whether llama-server finds the same graphics card with reduced rights
#   as without them, on a Mac (#246). When the rules are too strict, Metal only
#   says that there is none: the engine works then, and is slow, and nothing else
#   would show it.
#
# USAGE:   scripts/check-macos-engine.sh <folder of a built NODE>
#          for example launcher/resources/node/mac-arm64
# EXITS:   0 - the same card, and Metal is used; 1 - not
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
set -euo pipefail

[[ "$(uname)" == Darwin ]] || { echo "This is for a Mac." >&2; exit 1; }
node="$(cd "${1:?the folder of a built NODE}" && pwd)"

devices() { grep -A 9 'Available devices' <<<"$1" || true; }

free="$("$node/llama-server" --list-devices 2>&1)"
confined="$("$node/nettrades-node" sandbox-exec --read "$node" --graphics -- "$node/llama-server" --list-devices 2>&1)" \
    || { echo "$confined"; exit 1; }
echo "Without the sandbox:"; devices "$free"
echo "In the sandbox:"; devices "$confined"
[[ "$(devices "$free")" == *MTL* ]] || { echo "This Mac has no Metal to compare with." >&2; exit 1; }
# The free memory is another number each time.
plain() { devices "$1" | sed 's/, [0-9]* MiB free//'; }
[[ "$(plain "$free")" == "$(plain "$confined")" ]] || { echo "The sandbox hides the graphics card." >&2; exit 1; }
echo "The engine finds the same graphics card with reduced rights."
