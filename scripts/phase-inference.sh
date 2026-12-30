#!/bin/bash
# =============================================================================
# FILE: scripts/phase-inference.sh
# =============================================================================
# PURPOSE:
#   Phase 6: the engine that answers: llama.cpp, or the one that INFERENCE_ENGINE
#   in .env asks for.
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
export PROJECT_ROOT

source "$SCRIPT_DIR/lib/colors.sh"
source "$SCRIPT_DIR/lib/logging.sh"
source "$SCRIPT_DIR/lib/common.sh"
source "$SCRIPT_DIR/lib/gpu_detect.sh"
# shellcheck source=lib/installation-data.sh
source "$SCRIPT_DIR/lib/installation-data.sh"

ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"
[[ -f "$ENV_FILE" ]] || { log_error ".env not found. Run Phase 1."; exit 1; }

# An administrator's own model server stays, and then this computer needs no
# engine for it.
if OWN_MODEL_SERVER="$(nettrades_own_model_server "$ENV_FILE")"; then
    log_success "Your own model server stays: $OWN_MODEL_SERVER (LLM_BASE_URL in .env)"
    log_success "Phase 6 (Inference) completed. No engine was installed."
    exit 0
fi

V100_IP=$(detect_primary_ip)
INFERENCE_ENGINE="${INFERENCE_ENGINE:-$(env_get INFERENCE_ENGINE "$ENV_FILE" || true)}"
BACKEND=$(select_inference_backend "$INFERENCE_ENGINE")

log_step "The engine that answers"
log_info "Primary LAN IP: $V100_IP"
log_info "Selected backend: $BACKEND"

# Persist to .env
if grep -q "^INFERENCE_BACKEND=" "$ENV_FILE"; then
    sed -i "s#^INFERENCE_BACKEND=.*#INFERENCE_BACKEND=$BACKEND#" "$ENV_FILE"
else
    echo "INFERENCE_BACKEND=$BACKEND" >> "$ENV_FILE"
fi

# use_engine ADDRESS: the Coordinator asks the engine at this address from now on.
# Compose reads .env only when it makes a container, so a restart isn't enough.
# It also takes a value of the environment before the one in .env, and the
# installer has the old one there: hence the export.
use_engine() {
    export LLM_BASE_URL="$1"
    sed -i "s#^LLM_BASE_URL=.*#LLM_BASE_URL=$1#" "$ENV_FILE"
    # shellcheck source=lib/compose-gpu.sh
    source "$SCRIPT_DIR/lib/compose-gpu.sh"
    nettrades_compose up -d --no-deps langgraph-server
    log_success "The Coordinator asks the engine at $1"
}

case "$BACKEND" in
    vllm)
        log_step "Deploying vLLM (INFERENCE_ENGINE=vllm)"
        VLLM_PORT=8001 DYNAMO_API_KEY="$(grep '^DYNAMO_API_KEY=' "$ENV_FILE" | cut -d= -f2- | tr -d "'\"" || true)" \
            bash "$SCRIPT_DIR/deploy-v100-vllm.sh"

        # Wait for vLLM to actually serve /v1/models before we point the
        # consumers at it. The model load takes 2-5 minutes for a 7B on
        # four V100s; without this wait, create-join-token.sh
        # probes an endpoint that is still loading and marks the
        # dynamo_worker unreachable, which disables Tier 2.
        log_step "Waiting for vLLM to become healthy on port 8001..."
        _api_key=$(grep '^DYNAMO_API_KEY=' "$ENV_FILE" | cut -d= -f2- | tr -d "'\"" || true)
        _ready=false
        for _i in $(seq 1 60); do
            if curl -sf -o /dev/null -H "Authorization: Bearer ${_api_key}" \
                    "http://${V100_IP}:8001/v1/models"; then
                _ready=true
                break
            fi
            sleep 5
        done
        if [[ "$_ready" != "true" ]]; then
            log_error "vLLM did not become healthy within 5 minutes."
            log_error "Check: docker logs vllm-demo --tail 50"
            exit 1
        fi
        log_success "vLLM is serving on http://${V100_IP}:8001/v1"

        use_engine "http://${V100_IP}:8001/v1"
        ;;
    dynamo)
        # An administrator starts it (the Compose profile dynamo). Phase 2 has
        # looked whether it answers, and written the engine that does.
        log_info "Dynamo is started with its Compose profile. The Coordinator asks: $(env_get LLM_BASE_URL "$ENV_FILE")"
        ;;
    llamacpp)
        log_step "llama.cpp, on the graphics card when there is one"
        # llama.cpp is part of the standard docker stack, already started in Phase 2.
        use_engine "http://llama-cpp:8080/v1"
        ;;
esac

# Trigger the hub configuration to register the dynamo_worker with the correct IP
# GPU workers are added by the operator, one enrolment token each
# (scripts/create-join-token.sh, then install-node.sh on the
# worker). The install makes no token: none exists until one is asked for.

log_success "Phase 6 (Inference) completed. Backend: $BACKEND"