#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/configure-hub-for-spokes.sh
# PURPOSE:
#   The old name of scripts/create-join-token.sh (ADR-031). It starts the new
#   script with the same options, for one release, so that a note or a program
#   that has the old name still works.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# =============================================================================
set -euo pipefail

echo "scripts/configure-hub-for-spokes.sh has a new name: scripts/create-join-token.sh" >&2
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/create-join-token.sh" "$@"
