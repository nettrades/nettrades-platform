#!/bin/bash
# =============================================================================
# FILE: scripts/lib/gpu_detect.sh
# =============================================================================
# PURPOSE:
#   Centralized GPU hardware detection for NETTRADES deployment scripts.
# =============================================================================

detect_primary_ip() {
    # Uses ip route to find the IP of the interface handling the default route.
    # This is significantly more reliable than `hostname -I` which may list
    # Docker bridge IPs or unconfigured interfaces.
    local ip=""
    ip=$(ip route get 1.1.1.1 2>/dev/null | awk '{print $7; exit}')
    if [[ -z "$ip" ]]; then
        ip=$(hostname -I 2>/dev/null | awk '{print $1}')
    fi
    echo "${ip:-127.0.0.1}"
}

detect_gpu_vendor() {
    if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
        echo "nvidia"
    elif command -v rocminfo >/dev/null 2>&1 && rocminfo >/dev/null 2>&1; then
        echo "amd"
    else
        echo "none"
    fi
}

# select_inference_backend ENGINE: which engine Phase 6 sets up. llama.cpp runs
# the model on the graphics card or in ordinary memory, and Phase 2 has started
# it. vLLM and Dynamo are engines that an administrator asks for with
# INFERENCE_ENGINE (ADR-024, ADR-045): they need the full weights of a model,
# several times as large as the file of llama.cpp.
select_inference_backend() {
    case "${1:-auto}" in
        vllm | dynamo) echo "$1" ;;
        *) echo "llamacpp" ;;
    esac
}
