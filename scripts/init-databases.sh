#!/bin/bash
# =============================================================================
# FILE: scripts/init-databases.sh
# =============================================================================
# PURPOSE:
#   Makes the two databases of the Coordinator when they are missing, and loads
#   the baseline schema (migration 0001):
#     nettrades_infra   the platform's state (ADR-002)
#     checkpoints       the conversations of the agents (ADR-003)
#   Later migrations are applied by the infra-migrate Compose service (ADR-041).
#   Running it again changes nothing.
#
# USAGE:
#   ./scripts/init-databases.sh              # create + apply schema
#   ./scripts/init-databases.sh --dry-run    # show what would run
#   ./scripts/init-databases.sh --rollback   # drop the two databases
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yaml"
INIT_INFRA="$DEPLOY_DIR/migrations/nettrades_infra/0001_baseline.sql"

# GPU detection is handled by phase-deploy.sh; this script only needs COMPOSE_FILE.

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log_info()    { echo -e "${BLUE}[INFO]${NC}  $*"; }
log_success() { echo -e "${GREEN}[OK]${NC}    $*"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
log_error()   { echo -e "${RED}[ERR]${NC}   $*"; }

MODE="apply"
for arg in "$@"; do
    case "$arg" in
        --dry-run)        MODE="dry_run" ;;
        --rollback)       MODE="rollback" ;;
        -h|--help)
            sed -n '3,18p' "$0"
            exit 0
            ;;
        *) log_error "Unknown argument: $arg"; exit 1 ;;
    esac
done

[[ -f "$COMPOSE_FILE" ]]  || { log_error "Compose file not found: $COMPOSE_FILE"; exit 1; }
cd "$DEPLOY_DIR"

if ! grep -q "Up" < <(docker compose ps postgres 2>/dev/null); then
    log_error "postgres is not running. Start it first:"
    log_error "  cd $DEPLOY_DIR && docker compose up -d postgres"
    exit 1
fi

PG_CONTAINER="$(docker compose ps -q postgres)"
log_info "postgres container: $PG_CONTAINER"

# -----------------------------------------------------------------------------
# --rollback
# -----------------------------------------------------------------------------
if [[ "$MODE" == "rollback" ]]; then
    log_warn "Rollback will DROP nettrades_infra and checkpoints databases."
    log_warn "Any data they contain (admin audit, saga state, secrets) will be lost."
    read -rp "Type 'DROP' to continue: " confirm
    [[ "$confirm" == "DROP" ]] || { log_info "Aborted."; exit 0; }

    docker exec "$PG_CONTAINER" psql -U odoo -d postgres -c "DROP DATABASE IF EXISTS checkpoints;" || true
    docker exec "$PG_CONTAINER" psql -U odoo -d postgres -c "DROP DATABASE IF EXISTS nettrades_infra;" || true
    log_success "Rollback complete."
    exit 0
fi

# -----------------------------------------------------------------------------
# --dry-run
# -----------------------------------------------------------------------------
if [[ "$MODE" == "dry_run" ]]; then
    log_info "Dry run. Would execute:"
    echo
    echo "  1. CREATE DATABASE nettrades_infra   (if missing)"
    echo "  2. CREATE DATABASE checkpoints       (if missing)"
    echo "  3. psql -d nettrades_infra < $INIT_INFRA"
    echo "  4. Verify: $(grep -c '^CREATE TABLE' "$INIT_INFRA" 2>/dev/null || echo '?') expected tables"
    echo
    exit 0
fi

# -----------------------------------------------------------------------------
# --apply (default)
# -----------------------------------------------------------------------------
log_info "Database Initialization"

infra_exists=$(docker exec "$PG_CONTAINER" psql -U odoo -d postgres -tAc \
    "SELECT 1 FROM pg_database WHERE datname='nettrades_infra'" 2>/dev/null || true)
ckpt_exists=$(docker exec "$PG_CONTAINER" psql -U odoo -d postgres -tAc \
    "SELECT 1 FROM pg_database WHERE datname='checkpoints'" 2>/dev/null || true)

if [[ -z "$infra_exists" ]]; then
    log_info "Creating nettrades_infra..."
    docker exec "$PG_CONTAINER" psql -U odoo -d postgres \
        -c "CREATE DATABASE nettrades_infra;" >/dev/null
    log_success "nettrades_infra created"
else
        log_info "nettrades_infra already exists — Ensuring schema exists (idempotent)"
fi

if [[ -z "$ckpt_exists" ]]; then
    log_info "Creating checkpoints..."
    docker exec "$PG_CONTAINER" psql -U odoo -d postgres \
        -c "CREATE DATABASE checkpoints;" >/dev/null
    log_success "checkpoints created"
else
    log_info "checkpoints already exists"
fi

[[ -f "$INIT_INFRA" ]] || { log_error "baseline schema not found: $INIT_INFRA"; exit 1; }

log_info "Applying the baseline schema (migration 0001) to nettrades_infra..."
docker exec -i "$PG_CONTAINER" psql -U odoo -d nettrades_infra \
    -v ON_ERROR_STOP=1 < "$INIT_INFRA" >/dev/null
log_success "baseline schema applied"

table_count=$(docker exec "$PG_CONTAINER" psql -U odoo -d nettrades_infra -tAc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';" \
    | tr -d '[:space:]')
log_success "nettrades_infra contains $table_count tables"

# At least: later migrations and nettrades_schema_migrations add tables.
expected=10
if [[ "$table_count" =~ ^[0-9]+$ ]] && (( table_count >= expected )); then
    log_success "At least $expected tables present"
else
    log_warn "Expected at least $expected tables, found $table_count — inspect with: docker exec $PG_CONTAINER psql -U odoo -d nettrades_infra -c '\dt'"
fi

echo
log_success "Phase 1a complete."
echo
echo "Rollback:   $0 --rollback"
echo "Cleanup:    $0 --clean-orphans"
echo