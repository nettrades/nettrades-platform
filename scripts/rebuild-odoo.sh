#!/bin/bash
# =============================================================================
# FILE: scripts/rebuild-odoo.sh
# =============================================================================
# PURPOSE: Apply Odoo source changes to the running stack WITHOUT destroying
#          data. Rebuilds the Odoo image, recreates the container, reinstalls
#          all 14 NETTRADES modules, and runs verification.
#
# USE WHEN: You edited any file in odoo-modules/, third-party/, or
#           Dockerfile.odoo and want the running stack to reflect the change.
#           Databases and volumes are preserved.
#
# DO NOT USE: When you need a completely fresh install (use destroy-rebuild.sh
#             for that), or when the stack is so broken the container won't
#             start (also destroy-rebuild.sh).
#
# USAGE:
#   ./scripts/rebuild-odoo.sh
#   ./scripts/rebuild-odoo.sh --skip-build     # skip image rebuild
#   ./scripts/rebuild-odoo.sh --skip-modules   # skip module reinstall
#   ./scripts/rebuild-odoo.sh --verify-only    # just run verify-deployment
#
# TIME: 5-15 minutes (fast when the build layer cache is warm, slower if you
#       changed Dockerfile.odoo itself).
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source=lib/published-host.sh
source "$SCRIPT_DIR/lib/published-host.sh"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"

SKIP_BUILD=false
SKIP_MODULES=false

for arg in "$@"; do
    case "$arg" in
        --skip-build)    SKIP_BUILD=true ;;
        --skip-modules)  SKIP_MODULES=true ;;
        --verify-only)   SKIP_BUILD=true; SKIP_MODULES=true ;;
        -h|--help)       sed -n '2,32p' "$0"; exit 0 ;;
        *) echo "Unknown arg: $arg" >&2; exit 1 ;;
    esac
done

cd "$DEPLOY_DIR"

# ─── Guard: refuse to run in production ───────────────────────────────────
if [[ -f ".env" ]]; then
    DEPLOYED_ENV=$(grep '^ENVIRONMENT=' .env 2>/dev/null | cut -d= -f2- | tr -d "\"' " || echo "development")
    if [[ "$DEPLOYED_ENV" == "production" ]]; then
        echo "⛔ REFUSING TO RUN: ENVIRONMENT=production in .env" >&2
        echo "   This script rebuilds and reinstalls Odoo modules." >&2
        exit 1
    fi
fi

# ─── Guard: ensure the stack is up ────────────────────────────────────────
if ! grep -q '"State":"running"' < <(docker compose ps postgres --format json 2>/dev/null); then
    echo "⛔ postgres is not running." >&2
    echo "   For a fresh install, use ./scripts/destroy-rebuild.sh" >&2
    exit 1
fi

# ─── Step 1: Rebuild the Odoo image ───────────────────────────────────────
if [[ "$SKIP_BUILD" == "true" ]]; then
    echo "▶ [1/4] Skipping image rebuild (--skip-build)"
else
    echo "▶ [1/4] Rebuilding Odoo image (--no-cache)..."
    docker compose build --no-cache odoo
fi

# ─── Step 2: Recreate the container ──────────────────────────────────────
echo "▶ [2/4] Recreating Odoo container..."
docker compose up -d --force-recreate odoo

echo "     Waiting for Odoo HTTP /web/health..."
for i in $(seq 1 45); do
    if curl -sf -o /dev/null --max-time 3 "http://$(published_host):8069/web/health"; then
        echo "     Odoo HTTP ready"
        break
    fi
    sleep 2
    if [[ $i -eq 45 ]]; then
        echo "     ⚠ Odoo did not respond within 90s — continuing anyway" >&2
    fi
done

# ─── Step 3: Reinstall modules ───────────────────────────────────────────
cd "$PROJECT_ROOT"
if [[ "$SKIP_MODULES" == "true" ]]; then
    echo "▶ [3/4] Skipping module reinstall (--skip-modules)"
else
    echo "▶ [3/4] Reinstalling all 14 NETTRADES modules..."
    ./scripts/install-modules.sh --force --auto
fi

# ─── Step 4: Verify ──────────────────────────────────────────────────────
echo "▶ [4/4] Running verification..."
./scripts/verify-deployment.sh

echo
echo "═══════════════════════════════════════════════════════════════════════════"
echo "  Odoo rebuild complete."
echo "═══════════════════════════════════════════════════════════════════════════"