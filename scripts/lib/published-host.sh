#!/bin/bash
# =============================================================================
# FILE: scripts/lib/published-host.sh
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# PURPOSE: The address on which this computer itself reaches Odoo (8069) and
#   the Coordinator (8000, 8443). Docker publishes them on HUB_BIND_IP
#   (deploy/docker/.env) only, so with a LAN or WireGuard address there,
#   localhost doesn't answer.
#
#   published_host [ENV_FILE]    prints the address
# =============================================================================

published_host() {
    local env_file="${1:-$(dirname "${BASH_SOURCE[0]}")/../../deploy/docker/.env}" bind=""
    if [[ -f "$env_file" ]]; then
        bind="$({ grep -E '^HUB_BIND_IP=' "$env_file" || true; } | tail -1 | cut -d= -f2- | tr -d "\"' \r")"
    fi
    case "$bind" in
        "" | 0.0.0.0 | localhost) echo 127.0.0.1 ;;
        *) echo "$bind" ;;
    esac
}
