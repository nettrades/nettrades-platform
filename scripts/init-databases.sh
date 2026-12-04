#!/bin/bash
# =============================================================================
# FILE: scripts/init-databases.sh
# =============================================================================
# PURPOSE:
#   It ensures odoo, nettrades_infra, and checkpoints exist, applies pgcrypto 
#   and vector, and loads init-infra.sql.
#   Database Initialization of the three-database split (ADR-001, ADR-002, ADR-003).
#   Creates and initialises the two additional databases. Does NOT change
#   any code that currently reads/writes to `odoo` — the running stack is
#   unaffected. Database Initialization (checkpointer) and (operational writes) are
#   separate, deferred changes.
#
# USAGE:
#   ./scripts/init-databases.sh              # create + apply schema
#   ./scripts/init-databases.sh --dry-run    # show what would run
#   ./scripts/init-databases.sh --rollback   # drop the two databases
#   ./scripts/init-databases.sh --clean-orphans
#       # drop the ~30 raw-SQL nettrades_* tables from the odoo database
#       # that were created by the pre-2026-11-16 init-db.sql and are no
#       # longer maintained by anything.
# =============================================================================
#
# SPDX-License-Identifier: BUSL-1.1 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (BUSL-1.1 -> Open RAIL-S) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yaml"
INIT_INFRA="$DEPLOY_DIR/init-infra.sql"

# -----------------------------------------------------------------------------
# Auto-detect GPU and pick the compose invocation
# -----------------------------------------------------------------------------
if command -v nvidia-smi &>/dev/null && nvidia-smi &>/dev/null; then
    export COMPOSE_CMD="$DOCKER_CMD compose \
        -f $PROJECT_ROOT/deploy/docker/docker-compose.yaml \
        -f $PROJECT_ROOT/deploy/docker/docker-compose.gpu.yaml"
    export LLAMA_CPP_IMAGE="ghcr.io/ggml-org/llama.cpp:server-cuda"
    export LLAMA_ASR_IMAGE="ghcr.io/ggml-org/llama.cpp:server-cuda"
    export LLAMA_N_GPU_LAYERS=99
    log_info "GPU detected (nvidia-smi OK) — using CUDA overlay"
else
    export COMPOSE_CMD="$DOCKER_CMD compose \
        -f $PROJECT_ROOT/deploy/docker/docker-compose.yaml"
    export LLAMA_CPP_IMAGE="ghcr.io/ggml-org/llama.cpp:server"
    export LLAMA_ASR_IMAGE="ghcr.io/ggml-org/llama.cpp:server"
    export LLAMA_N_GPU_LAYERS=0
    log_info "No GPU detected — CPU-only mode (llama.cpp :server image, -ngl 0)"
fi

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
        --clean-orphans)  MODE="clean_orphans" ;;
        -h|--help)
            sed -n '3,30p' "$0"
            exit 0
            ;;
        *) log_error "Unknown argument: $arg"; exit 1 ;;
    esac
done

[[ -f "$COMPOSE_FILE" ]]  || { log_error "Compose file not found: $COMPOSE_FILE"; exit 1; }
cd "$DEPLOY_DIR"

if ! docker compose ps postgres 2>/dev/null | grep -q "Up"; then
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
# --clean-orphans
# -----------------------------------------------------------------------------
if [[ "$MODE" == "clean_orphans" ]]; then
    log_warn "This drops the raw-SQL nettrades_* tables from the odoo database."
    log_warn "These tables were created by the pre-2026-11-16 init-db.sql."
    log_warn "They duplicate ORM-managed tables and are not read by anything."
    log_warn "Per ADR-001, they should be removed."
    echo
    log_info "Tables that will be dropped (if they exist):"
    ORPHANS=(
        nettrades_users nettrades_companies nettrades_projects
        nettrades_good_answers nettrades_votes
        nettrades_ask_someone_requests nettrades_ask_someone_offers
        nettrades_gpu_nodes nettrades_gpu_bookings nettrades_gpu_usage_logs
        nettrades_bridge_routes nettrades_job_matches nettrades_proposals
        nettrades_fairness_scores nettrades_notifications
        nettrades_research_projects nettrades_queue_tasks
        nettrades_self_improving_config nettrades_leads
        nettrades_chatbot_conversations nettrades_pwa_cache
        nettrades_secrets nettrades_secrets_audit
    )
    for t in "${ORPHANS[@]}"; do echo "  - $t"; done
    echo
    read -rp "Type 'DROP' to continue: " confirm
    [[ "$confirm" == "DROP" ]] || { log_info "Aborted."; exit 0; }

    for t in "${ORPHANS[@]}"; do
        docker exec "$PG_CONTAINER" psql -U odoo -d odoo \
            -c "DROP TABLE IF EXISTS $t CASCADE;" >/dev/null 2>&1 || true
    done
    log_success "Orphan tables dropped from odoo database."
    log_info "Note: nettrades_secrets and nettrades_secrets_audit now live in"
    log_info "nettrades_infra. Re-run without --clean-orphans to ensure they exist."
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
    log_info "Orphans in odoo database:"
    ORPHANS=(nettrades_users nettrades_companies nettrades_projects
             nettrades_good_answers nettrades_votes
             nettrades_ask_someone_requests nettrades_ask_someone_offers
             nettrades_gpu_nodes nettrades_gpu_bookings nettrades_gpu_usage_logs
             nettrades_bridge_routes nettrades_job_matches nettrades_proposals
             nettrades_fairness_scores nettrades_notifications
             nettrades_research_projects nettrades_queue_tasks
             nettrades_self_improving_config nettrades_leads
             nettrades_chatbot_conversations nettrades_pwa_cache
             nettrades_secrets nettrades_secrets_audit)
    count=0
    for t in "${ORPHANS[@]}"; do
        exists=$(docker exec "$PG_CONTAINER" psql -U odoo -d odoo -tAc \
            "SELECT to_regclass('public.$t') IS NOT NULL;" 2>/dev/null | tr -d '[:space:]')
        if [[ "$exists" == "t" ]]; then count=$((count + 1)); fi
    done
    echo "  $count orphan tables present (run --clean-orphans to drop them)"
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

[[ -f "$INIT_INFRA" ]] || { log_error "init-infra.sql not found: $INIT_INFRA"; exit 1; }

log_info "Applying init-infra.sql to nettrades_infra..."
docker exec -i "$PG_CONTAINER" psql -U odoo -d nettrades_infra \
    -v ON_ERROR_STOP=1 < "$INIT_INFRA" >/dev/null
log_success "init-infra.sql applied"

table_count=$(docker exec "$PG_CONTAINER" psql -U odoo -d nettrades_infra -tAc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';" \
    | tr -d '[:space:]')
log_success "nettrades_infra contains $table_count tables"

expected=10
[[ "$table_count" == "$expected" ]] \
    && log_success "All $expected expected tables present" \
    || log_warn "Expected $expected tables, found $table_count — inspect with: docker exec $PG_CONTAINER psql -U odoo -d nettrades_infra -c '\dt'"

echo
log_success "Phase 1a complete."
echo
echo "Next steps (deferred to Database Initialization/ sessions):"
echo "  1. Add three connection pools to src/core/app.py"
echo "  2. Point the checkpointer at the checkpoints database"
echo "  3. Add writes from src/core/node_health.py to nettrades_infra.nettrades_rpc_node"
echo "  4. Add writes from src/core/rpc_scheduler.py to nettrades_infra.nettrades_rpc_cluster"
echo "  5. Add a secrets loader reading from nettrades_infra.nettrades_secrets"
echo
echo "Rollback:   $0 --rollback"
echo "Cleanup:    $0 --clean-orphans"
echo