#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/lib/compose-gpu.sh      (source me; do not execute)
# =============================================================================
# Chooses which compose files to use and exports COMPOSE_CMD / COMPOSE_FILE and
# LLAMA_N_GPU_LAYERS. The images and their versions stand in the compose files
# only; LLAMA_CPP_IMAGE and LLAMA_ASR_IMAGE in .env replace them. Replaces five copy-pasted blocks that had
# these problems:
#   * init-databases.sh called log_info before defining it (exit 127) and, like
#     check-health.sh / destroy-rebuild.sh, used $DOCKER_CMD under `set -u`
#     without defining it, so each failed on every standalone run.
#   * Detection looked at the host's `nvidia-smi` only.  If Docker has no NVIDIA
#     runtime, the overlay's device reservation makes `compose up` fail
#     ("could not select device driver nvidia"), which is exactly what the
#     overlay was introduced to avoid on CPU hosts.
#   * $PROJECT_ROOT was expanded unquoted, breaking paths containing spaces.
#
# Requires nothing: PROJECT_ROOT, DOCKER_CMD and log_info are all optional.
# Provides: nettrades_gpu_usable, nettrades_select_compose, nettrades_compose,
#           nettrades_fetch_images, COMPOSE_CMD (legacy string), COMPOSE_FILE, LLAMA_N_GPU_LAYERS,
#           NETTRADES_GPU.
# =============================================================================

: "${PROJECT_ROOT:=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
# With common.sh loaded, use its choice between docker and "sudo docker".
if declare -F init_docker_cmd >/dev/null 2>&1; then init_docker_cmd; fi
: "${DOCKER_CMD:=docker}"

_nt_log() {
    if declare -F log_info >/dev/null 2>&1; then log_info "$@"; else echo "[INFO]  $*"; fi
}

# True only if the host has a working NVIDIA driver AND Docker can run GPU
# containers (nvidia runtime registered).
nettrades_gpu_usable() {
    command -v nvidia-smi >/dev/null 2>&1 || return 1
    nvidia-smi >/dev/null 2>&1 || return 1
    # shellcheck disable=SC2086  # DOCKER_CMD may be "sudo docker"
    $DOCKER_CMD info --format '{{json .Runtimes}}' 2>/dev/null | grep -qi nvidia
}

# nettrades_dynamo_model_wanted ENGINE WITH_DYNAMO
# Succeeds when Phase 2 should download the Dynamo (vLLM) model, several GB
# that only an NVIDIA GPU can run:
#   - ENGINE "dynamo", or WITH_DYNAMO "true" (--with-dynamo): always;
#   - ENGINE "auto": only when nvidia-smi finds a working NVIDIA GPU;
#   - any other engine (llama.cpp only): never.
# When the download is skipped it says why and how to force it.
nettrades_dynamo_model_wanted() {
    local engine="${1:-auto}" with_dynamo="${2:-false}"
    if [[ "$with_dynamo" == true || "$engine" == dynamo ]]; then
        return 0
    fi
    if [[ "$engine" != auto ]]; then
        return 1
    fi
    if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
        return 0
    fi
    _nt_log "No NVIDIA GPU found: skipping the Dynamo (vLLM) model download; llama.cpp serves the models. Use --with-dynamo to download it anyway."
    return 1
}

nettrades_select_compose() {
    local dir="$PROJECT_ROOT/deploy/docker"
    local files=("$dir/docker-compose.yaml")
    if nettrades_gpu_usable; then
        files+=("$dir/docker-compose.gpu.yaml")
        export LLAMA_N_GPU_LAYERS=99
        export NETTRADES_GPU=1
        _nt_log "GPU detected (driver + Docker NVIDIA runtime) - using CUDA overlay"
    else
        export LLAMA_N_GPU_LAYERS=0
        export NETTRADES_GPU=0
        _nt_log "No usable GPU for Docker - CPU-only mode (-ngl 0)"
    fi

    # An installed release brings the images of its own services, so that
    # nothing is built here (scripts/release/coordinator_release.py).
    [[ ! -f "$dir/docker-compose.release.yaml" ]] || files+=("$dir/docker-compose.release.yaml")

    # An .env from before there were modules has no line for them. Without it
    # Compose would leave their services out, so what is on at first counts.
    if [[ -z "${COMPOSE_PROFILES+x}" && -f "$PROJECT_ROOT/scripts/modules.py" ]] \
        && ! grep -q '^COMPOSE_PROFILES=' "${NETTRADES_COMPOSE_DIR:-$dir}/.env" 2>/dev/null; then
        COMPOSE_PROFILES="$(python3 "$PROJECT_ROOT/scripts/modules.py" profiles)" || return 1
        export COMPOSE_PROFILES
    fi

    # Preferred interface: an array + wrapper function, which is safe for paths
    # containing spaces (a string cannot be word-split safely).
    NETTRADES_COMPOSE_ARGS=()
    local f
    for f in "${files[@]}"; do NETTRADES_COMPOSE_ARGS+=(-f "$f"); done

    # Legacy string for existing `$COMPOSE_CMD up ...` call sites.  It is only
    # correct when no path contains whitespace (that limitation predates this
    # helper); new code should call `nettrades_compose` instead.
    export COMPOSE_CMD="$DOCKER_CMD compose ${NETTRADES_COMPOSE_ARGS[*]}"

    # COMPOSE_FILE (colon-separated) is what plain `docker compose` honours when
    # no -f is given, e.g. someone running it by hand in this shell.
    local IFS=:
    export COMPOSE_FILE="${files[*]}"
}

# Usage: nettrades_compose up -d --no-deps llama-cpp
nettrades_compose() {
    # shellcheck disable=SC2086  # DOCKER_CMD may be "sudo docker"
    $DOCKER_CMD compose "${NETTRADES_COMPOSE_ARGS[@]}" "$@"
}

# nettrades_fetch_images: download and build every image of the stack. Used
# before anything is stopped or started, so the old version keeps running
# meanwhile and a network failure leaves nothing half done. Images that are
# here already are not downloaded again. Needs common.sh (nettrades_retry).
nettrades_fetch_images() {
    nettrades_retry "Downloading the images" \
        nettrades_compose pull --ignore-buildable --policy missing || return 1
    nettrades_retry "Building the images" nettrades_compose build
}

nettrades_select_compose
