#!/bin/bash
# =============================================================================
# FILE: scripts/deploy-v100-vllm.sh
# =============================================================================
# PURPOSE:
#   DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE
#   Deploy the V100 server as a pure vLLM inference endpoint (dynamo track).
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

if [[ -z "${MODEL_DIR:-}" ]]; then
    if [[ -d "$PROJECT_ROOT/deploy/docker/dynamo-data/models" ]]; then
        MODEL_DIR="$PROJECT_ROOT/deploy/docker/dynamo-data/models"
    else
        MODEL_DIR="/opt/nettrades/models"
    fi
fi
MODEL_FILE="${MODEL_FILE:-${MODEL_NAME:-deepseek-7b}}"
MODEL_PATH="${MODEL_PATH:-${MODEL_DIR}/${MODEL_FILE}}"

# Volta (V100) compatible vLLM fork
VLLM_IMAGE="${VLLM_IMAGE:-xidear126/1cat-vllm-sm70:latest}"
VLLM_PORT="${VLLM_PORT:-8000}"
DYNAMO_API_KEY="${DYNAMO_API_KEY:-}"
VLLM_MAX_LEN="${VLLM_MAX_LEN:-8192}"
VLLM_TP_SIZE="${VLLM_TP_SIZE:-4}"

MARKER="$PROJECT_ROOT/.vllm-ready"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log_info()    { echo -e "${BLUE}[INFO]${NC}    $*"; }
log_success() { echo -e "${GREEN}[OK]${NC}      $*"; }
log_warning() { echo -e "${YELLOW}[WARN]${NC}    $*"; }
log_error()   { echo -e "${RED}[ERROR]${NC}   $*"; }

if [[ -f "$MARKER" && "${1:-}" != "--force" ]]; then
    log_info "V100 vLLM already deployed. Use --force to redeploy."
    exit 0
fi

log_info "Verifying V100 hardware…"
if ! command -v nvidia-smi >/dev/null 2>&1; then
    log_error "nvidia-smi not found. Install NVIDIA drivers first."
    exit 1
fi

GPU_COUNT=$(nvidia-smi --query-gpu=count --format=csv,noheader | head -1 | tr -d ' ')
[[ "$GPU_COUNT" != "4" ]] && log_warning "Expected 4 GPUs, found $GPU_COUNT."

nvidia-smi --query-gpu=index,name,memory.total,compute_cap --format=csv,noheader | \
    while read -r line; do log_info "    $line"; done

COMPUTE_CAP=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1 | tr -d ' ')
[[ "$COMPUTE_CAP" != "7.0" ]] && log_warning "Compute capability is $COMPUTE_CAP, not 7.0."

log_info "Verifying NVLink…"
NV_LINKS=$(nvidia-smi nvlink --status 2>/dev/null | grep -c "Active" || true)
NV_LINKS=$(printf '%s' "$NV_LINKS" | tr -d '[:space:]')
NV_LINKS=${NV_LINKS:-0}
if [[ "$NV_LINKS" -eq 0 ]]; then
    log_warning "No active NVLink links detected. (Expected on V100-PCIE models)."
else
    log_success "NVLink active: $NV_LINKS links"
fi

if ! command -v docker >/dev/null 2>&1; then
    log_error "Docker not found."
    exit 1
fi

log_info "Pulling $VLLM_IMAGE…"
docker pull "$VLLM_IMAGE"

mkdir -p "$MODEL_DIR"
if [[ ! -d "$MODEL_PATH" ]]; then
    log_warning "Model directory $MODEL_PATH does not exist."
    exit 1
fi
log_success "Model found at $MODEL_PATH"

log_info "Stopping any existing vLLM container…"
docker rm -f vllm-demo 2>/dev/null || true

# A key generated here is kept in a private file, never shown: a terminal's
# scroll-back or a captured session log would keep it. Put it in
# deploy/docker/.env as DYNAMO_API_KEY so the Coordinator can call vLLM.
KEY_FILE="${DYNAMO_API_KEY_FILE:-$HOME/.nettrades/dynamo-api-key}"
KEY_SOURCE="DYNAMO_API_KEY (as given)"
if [[ -z "$DYNAMO_API_KEY" ]]; then
    DYNAMO_API_KEY=$(openssl rand -hex 32)
    ( umask 077; mkdir -p "$(dirname "$KEY_FILE")" && printf '%s\n' "$DYNAMO_API_KEY" > "$KEY_FILE" )
    KEY_SOURCE="$KEY_FILE (mode 600)"
    log_warning "No DYNAMO_API_KEY set: generated one into $KEY_FILE"
fi

log_info "Launching vLLM…"
# The 1Cat-vLLM image is a slim build whose ENTRYPOINT is 'tail -f /dev/null'
# (a keep-alive pattern). If we don't override it, the image feeds our
# '--model', '--tensor-parallel-size', etc. into 'tail' instead of vLLM,
# and the container logs fill with 'tail: unrecognized option --model'.
# Override with 'python3' and launch vLLM's OpenAI-compatible server
# explicitly via 'python3 -m vllm.entrypoints.openai.api_server'.
# The key reaches vLLM through its environment (VLLM_API_KEY, read by the
# OpenAI-compatible server), not its command line, which every local user
# can read in the process list. "-e NAME" without a value passes it on.
VLLM_API_KEY="$DYNAMO_API_KEY" docker run -d \
    --name vllm-demo \
    -e VLLM_API_KEY \
    --gpus all \
    --restart unless-stopped \
    -p "${VLLM_PORT}:8000" \
    -e VLLM_DTYPE=half \
    -e VLLM_ATTENTION_BACKEND=XFORMERS \
    -v "${MODEL_DIR}:/models:ro" \
    --entrypoint python3 \
    "$VLLM_IMAGE" \
    -m vllm.entrypoints.openai.api_server \
    --model "/models/$(basename "$MODEL_PATH")" \
    --tensor-parallel-size "$VLLM_TP_SIZE" \
    --dtype half \
    --enforce-eager \
    --max-model-len "$VLLM_MAX_LEN" \
    --served-model-name "$MODEL_FILE"

log_info "Waiting for vLLM to become ready (this can take 3-5 minutes to load 15GB into VRAM)…"
for i in {1..60}; do
    # The key goes to curl on standard input (--config -), not its command line.
    if printf 'header = "Authorization: Bearer %s"\n' "$DYNAMO_API_KEY" \
            | curl -sf --config - "http://localhost:${VLLM_PORT}/v1/models" >/dev/null 2>&1; then
        log_success "vLLM is ready"
        break
    fi
    sleep 5
    if [[ $i -eq 60 ]]; then
        log_error "vLLM did not become ready in 5 minutes."
        log_info "Check logs: docker logs vllm-demo --tail 50"
        exit 1
    fi
done

touch "$MARKER"
V100_IP=$(hostname -I | awk '{print $1}')

echo ""
echo "════════════════════════════════════════════════════════════════════"
echo "  V100 vLLM Hub ready"
echo "════════════════════════════════════════════════════════════════════"
echo ""
echo "  Endpoint:        http://${V100_IP}:${VLLM_PORT}/v1"
echo "  Model:           $MODEL_FILE"
echo "  Tensor parallel: $VLLM_TP_SIZE"
echo "  API key:         in $KEY_SOURCE"
echo ""
