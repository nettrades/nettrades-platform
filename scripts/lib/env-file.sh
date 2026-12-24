#!/bin/bash
# =============================================================================
# FILE: scripts/lib/env-file.sh
# =============================================================================
# PURPOSE: Make sure deploy/docker/.env exists before a deployment reads it.
#
#   nettrades_ensure_env PROJECT_ROOT
#     Runs scripts/phase-env.sh (which generates every secret and writes
#     .env) when .env is missing, whatever the phase markers say: on a clean
#     machine nettrades-setup.sh's phase 1 sets up the development
#     environment and marks phase 1 done without writing .env. An existing
#     .env is never touched. Returns 1 if phase-env.sh fails or .env is
#     still missing afterwards, so the deployment stops with the reason.
#     AUTO, exported by nettrades-setup.sh, is passed through, so --auto
#     never stops at a prompt.
#
#   Sourced by phase-deploy.sh. Prints nothing from .env.
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

nettrades_ensure_env() {
    local root="$1"
    local env_file="$root/deploy/docker/.env"
    [[ -f "$env_file" ]] && return 0
    echo "deploy/docker/.env not found: generating it (phase-env.sh)"
    if ! PROJECT_ROOT="$root" bash "$root/scripts/phase-env.sh"; then
        echo "phase-env.sh failed: .env was not written" >&2
        return 1
    fi
    if [[ ! -f "$env_file" ]]; then
        echo "phase-env.sh finished but $env_file does not exist" >&2
        return 1
    fi
    return 0
}
