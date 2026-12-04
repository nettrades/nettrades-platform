#!/bin/bash
# =============================================================================
# FILE: scripts/destroy-rebuild.sh
# =============================================================================
# PURPOSE: DESTROYS the current NETTRADES deployment and rebuilds from scratch.
#
#   1. Refuses to run if ENVIRONMENT=production
#   2. Shows exactly what will be destroyed (containers, volumes, data dirs)
#   3. Requires typing 'DESTROY' to proceed
#   4. Tears down stack + volumes, backs up .env, clears phase markers
#   5. Runs ./scripts/nettrades-setup.sh all --force --auto
#   6. Runs ./scripts/verify-deployment.sh
#
# USE WHEN: testing a clean-install pipeline after significant check-ins,
#           or recovering from a corrupted local state.
#
# DO NOT USE: against a production deployment, or any deployment with live
#             user data you care about.
#
# USAGE:
#   ./scripts/destroy-rebuild.sh           # interactive confirmation
#   ./scripts/destroy-rebuild.sh --yes     # skip confirmation (CI/automation)
# =============================================================================
# SPDX-License-Identifier: BUSL-1.1 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (BUSL-1.1 -> Open RAIL-S) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
ENV_FILE="$DEPLOY_DIR/.env"

CONFIRM="${1:-}"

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

# ─── Guard 1: production refusal ──────────────────────────────────────────
if [[ -f "$ENV_FILE" ]]; then
    DEPLOYED_ENV=$(grep '^ENVIRONMENT=' "$ENV_FILE" 2>/dev/null | cut -d= -f2- | tr -d "\"' " || echo "development")
    if [[ "$DEPLOYED_ENV" == "production" ]]; then
        echo "⛔ REFUSING TO RUN: deployment environment is 'production'." >&2
        echo "   This script destroys all data and rebuilds from scratch." >&2
        echo "   If you are certain, edit .env to set ENVIRONMENT=development first." >&2
        exit 1
    fi
fi

# ─── Guard 2: show before-state ──────────────────────────────────────────
if [[ "$CONFIRM" != "--yes" ]]; then
    echo "═══════════════════════════════════════════════════════════════════════════"
    echo "  RESET DEPLOYMENT — DESTRUCTIVE OPERATION"
    echo "═══════════════════════════════════════════════════════════════════════════"
    echo
    echo "  Containers that will be stopped and removed:"
    if cd "$DEPLOY_DIR" 2>/dev/null; then
        docker compose ps --format '    - {{.Name}} ({{.State}})' 2>/dev/null || echo "    (none running)"
    fi
    echo
    echo "  Volumes that will be deleted:"
    docker volume ls --filter "name=docker_" --format '{{.Name}}' 2>/dev/null \
        | grep -vE '^docker_openbao_(data|audit)$' \
        | sed 's/^/    - /' \
        || echo "    (none found)"
    echo
    echo "  Volumes that will be preserved (not destroyed):"
    docker volume ls --filter "name=docker_" --format '{{.Name}}' 2>/dev/null \
        | grep -E '^docker_openbao_(data|audit)$' \
        | sed 's/^/    - /' \
        || echo "    (none found)"
    echo
    echo "  Data directories that will be preserved (not destroyed):"
    for d in "$DEPLOY_DIR"/odoo-data "$DEPLOY_DIR"/dynamo-data "$DEPLOY_DIR"/traefik-data \
             "$DEPLOY_DIR"/prometheus-data "$DEPLOY_DIR"/grafana-data "$DEPLOY_DIR"/secrets; do
        if [[ -d "$d" ]]; then
            echo "    - $d ($(du -sh "$d" 2>/dev/null | cut -f1))"
        fi
    done
    echo
    echo "  The current .env will be backed up to .env.bak.<timestamp>"
    echo "  Phase markers will be cleared."
    echo "  Runtime artifacts (hub-manifest.json, rpc.env) will be regenerated."
    echo
    echo "═══════════════════════════════════════════════════════════════════════════"
    echo
    read -rp "Type 'DESTROY' to confirm, or anything else to abort: " ans
    [[ "$ans" == "DESTROY" ]] || { echo "Aborted. No changes made."; exit 0; }
fi

# ─── Guard 3: estimate runtime ────────────────────────────────────────────
echo
echo "═══════════════════════════════════════════════════════════════════════════"
echo "  Destruction confirmed. Beginning rebuild."
echo "  Estimated time: 20-45 minutes (depends on whether models are cached)."
echo "═══════════════════════════════════════════════════════════════════════════"
echo

# ─── Tear down ───────────────────────────────────────────────────────────
echo "▶ [1/4] Tearing down stack..."
cd "$DEPLOY_DIR"
docker compose down --remove-orphans || true

# Step 2: remove only the volumes we intend to remove. This list
# deliberately omits docker_openbao_data and docker_openbao_audit:
# the vault must survive a rebuild, or every operator secret is lost.
for _vol in \
    docker_asr_models \
    docker_dynamo_data \
    docker_grafana_data \
    docker_langgraph_data \
    docker_odoo_data \
    docker_postgres_data \
    docker_prometheus_data \
    docker_valkey_data
do
    docker volume rm "$_vol" 2>/dev/null || true
done
unset _vol


# ─── Back up .env ────────────────────────────────────────────────────────
echo "▶ [2/4] Backing up .env..."
if [[ -f "$ENV_FILE" ]]; then
    BACKUP="$ENV_FILE.bak.$(date +%Y%m%d_%H%M%S)"
    mv "$ENV_FILE" "$BACKUP"
    echo "     Backed up to: $BACKUP"
else
    echo "     (no .env to back up)"
fi

# ─── Clear markers ───────────────────────────────────────────────────────
echo "▶ [3/5] Clearing phase markers..."
rm -f "$PROJECT_ROOT"/.phase-*-complete

# ─── Ensure rpc.env is a proper file (not a stale directory) ─────────────
# If a previous failed deploy left rpc.env as a directory (Docker creates
# one as a fallback when a bind-mount source file is missing), phase-deploy
# will fail with "cat: Is a directory" when it tries to write the content.
# Remove whatever is there — file or directory — so phase-deploy can
# recreate it cleanly.
echo "▶ [4/5] Clearing rpc.env (Docker may have left a directory)..."
rm -rf "$DEPLOY_DIR/rpc.env"
echo "     rpc.env will be recreated by phase-deploy.sh"

# ─── Rebuild ─────────────────────────────────────────────────────────────
echo "▶ [5/5] Running full setup (this takes 20-45 minutes)..."
cd "$PROJECT_ROOT"
./scripts/nettrades-setup.sh all --force --auto

# ─── Verify ──────────────────────────────────────────────────────────────
echo
echo "▶ Running verification..."
./scripts/verify-deployment.sh

echo
echo "═══════════════════════════════════════════════════════════════════════════"
echo "  Reset complete."
echo "═══════════════════════════════════════════════════════════════════════════"
echo
echo "  Access the services:"
echo "    NETTRADES UI:  http://localhost:3002"
echo "    Odoo:          http://localhost:8069"
echo "    LangGraph:     http://localhost:8000"
echo "    Grafana:       http://localhost:3001"
echo "    Prometheus:    http://localhost:9090"
echo