#!/bin/bash
# =============================================================================
# FILE: scripts/check-health.sh
# =============================================================================
set -u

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

COMPOSE="docker compose -f deploy/docker/docker-compose.yaml"

echo "Containers:"
$COMPOSE ps --format "table {{.Name}}\t{{.Status}}"

echo ""
echo "Service health:"
printf "Odoo:      "; curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8069/web/health
printf "LangGraph: "; curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/health

echo ""
echo "Modules:"
$COMPOSE exec -T postgres psql -U odoo -d odoo -c \
    "SELECT name, state FROM ir_module_module WHERE name LIKE 'nettrades_%' ORDER BY name;"

INSTALLED=$($COMPOSE exec -T postgres psql -U odoo -d odoo -t -c \
    "SELECT COUNT(*) FROM ir_module_module WHERE name LIKE 'nettrades_%' AND state='installed';" | tr -d ' ')
TOTAL=$($COMPOSE exec -T postgres psql -U odoo -d odoo -t -c \
    "SELECT COUNT(*) FROM ir_module_module WHERE name LIKE 'nettrades_%';" | tr -d ' ')
echo "Summary: $INSTALLED / $TOTAL installed"