#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/install-spoke.sh
# PURPOSE:
#   The old name of scripts/install-node.sh (ADR-031). It starts the new
#   script with the same options, for one release, so that a note or a program
#   that has the old name still works.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# =============================================================================
set -euo pipefail

echo "scripts/install-spoke.sh has a new name: scripts/install-node.sh" >&2
exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install-node.sh" "$@"
