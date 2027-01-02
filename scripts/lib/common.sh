#!/bin/bash
# =============================================================================
# FILE: scripts/lib/common.sh
# =============================================================================
# PURPOSE:
#   Shared utility functions for all phase scripts.
#   Sourced by nettrades-setup.sh and all phase-*.sh scripts.
# =============================================================================

# Source logging if not already loaded
if [[ -z "${log_info:-}" ]]; then
    source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/logging.sh"
fi

# -----------------------------------------------------------------------------
# USER and HOME
# -----------------------------------------------------------------------------
# cloud-init, systemd units, `env -i` and some containers start a shell
# without them, and every phase runs under `set -u`, where reading an unset
# variable stops the script half way through its changes. Fill them in from
# the account that runs the script. Values that are set are kept.
if [[ -z "${USER:-}" ]]; then
    USER="$(id -un)"
fi
if [[ -z "${HOME:-}" ]]; then
    # With HOME unset, bash expands ~ to the account's home directory; with
    # HOME empty it would expand to nothing.
    unset HOME
    HOME=~
fi
export USER HOME

# -----------------------------------------------------------------------------
# Ctrl+C
# -----------------------------------------------------------------------------
# It ends the script, also when a program such as docker compose catches it and
# ends in its own way. To bash that would be any other failure, and the
# installation would try again or go on.
trap 'exit 130' INT


# -----------------------------------------------------------------------------
# OS Detection
# -----------------------------------------------------------------------------
detect_os() {
    if [[ "$OSTYPE" == "linux-gnu"* ]]; then
        echo "linux"
    elif [[ "$OSTYPE" == "darwin"* ]]; then
        echo "macos"
    elif [[ "$OSTYPE" == "msys" ]] || [[ "$OSTYPE" == "cygwin" ]] || [[ "$OSTYPE" == "win32" ]]; then
        echo "windows"
    else
        echo "unknown"
    fi
}

# -----------------------------------------------------------------------------
# Platform Detection (for cross-platform decisions)
# -----------------------------------------------------------------------------
detect_platform() {
    local os
    os=$(detect_os)
    if [[ "$os" == "linux" ]]; then
        if grep -qi "microsoft" /proc/version 2>/dev/null; then
            echo "wsl"
        else
            echo "linux"
        fi
    elif [[ "$os" == "darwin" ]]; then
        echo "macos"
    else
        echo "unknown"
    fi
}

# -----------------------------------------------------------------------------
# WSL Detection
# -----------------------------------------------------------------------------
detect_wsl() {
    if grep -qi "microsoft" /proc/version 2>/dev/null; then
        echo "true"
    else
        echo "false"
    fi
}

# -----------------------------------------------------------------------------
# GPU Detection
# -----------------------------------------------------------------------------
detect_gpu() {
    if command -v nvidia-smi &>/dev/null && nvidia-smi &>/dev/null; then
        return 0
    else
        return 1
    fi
}

get_gpu_name() {
    if detect_gpu; then
        nvidia-smi --query-gpu=name --format=csv,noheader | head -1
    else
        echo "none"
    fi
}

# -----------------------------------------------------------------------------
# Phase Marker Functions (idempotency)
# -----------------------------------------------------------------------------
get_phase_marker() {
    local phase="$1"
    echo "$PROJECT_ROOT/.phase-${phase}-complete"
}

phase_completed() {
    local phase="$1"
    local marker="$PROJECT_ROOT/.phase-${phase}-complete"
    if [[ -f "$marker" ]] && [[ "${FORCE:-false}" != "true" ]]; then
        return 0
    else
        return 1
    fi
}

mark_phase_complete() {
    local phase="$1"
    local marker
    marker=$(get_phase_marker "$phase")
    date -Iseconds > "$marker"
    log_success "Phase $phase completed"
}

# confirm_force_production PHASE
#   Before --force repeats a phase of an installation in production mode: one
#   question, because its services stop for some minutes. nettrades-setup.sh asks
#   it once for all phases, before the first change (FORCE_CONFIRMED).
confirm_force_production() {
    local what="$1" answer=""
    [[ "${FORCE:-false}" == true && "${ENVIRONMENT:-development}" == production ]] || return 0
    [[ "${FORCE_CONFIRMED:-false}" != true ]] || return 0
    [[ ! "$what" =~ ^[0-9]$ ]] || what="Phase $what"
    if [[ "${AUTO:-false}" == true ]]; then
        log_info "Production mode: --force repeats $what. The data stays."
        return 0
    fi
    echo ""
    echo "This installation is in production mode. --force repeats $what:"
    echo "the services stop for some minutes and start again. The data stays."
    read -r -p "Go on? [y/N]: " answer || answer=""
    [[ "$answer" =~ ^[Yy] ]] && return 0
    log_info "Nothing was changed."
    exit 1
}

# -----------------------------------------------------------------------------
# Checks for a valid domain name or IP address, forcing auto-detection
# -----------------------------------------------------------------------------

is_valid_domain_or_ip() {
    local domain="$1"
    # Accept IPs (IPv4), localhost, and valid domain names with dots
    if [[ "$domain" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || [[ "$domain" == "localhost" ]]; then
        return 0
    fi
    if [[ "$domain" =~ ^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?)*$ ]]; then
        return 0
    fi
    return 1
}

# -----------------------------------------------------------------------------
# Docker & Kubernetes Tool Checks
# -----------------------------------------------------------------------------
check_docker() {
    if ! command -v docker &>/dev/null; then
        log_error "Docker not found. Please install Docker."
        return 1
    fi
    local answer
    answer="$(docker info 2>&1 >/dev/null)" && return 0
    if grep -qi "permission denied" <<< "$answer"; then
        log_error "Docker is installed, but $(id -un) may not use it."
        log_error "Add yourself to the docker group, then run the same command again:"
        log_error "    sudo usermod -aG docker $(id -un)"
        log_error "The docker group gives the same rights as root on this computer."
    else
        log_error "Docker doesn't answer: ${answer:-no message}"
        log_error "Start it (sudo systemctl start docker, or Docker Desktop), then run the same command again."
    fi
    return 1
}

# Removes the containers of this installation whose service this version no
# longer has: Compose leaves them running, and they keep their ports. Their
# volumes stay. $1 is the folder of the Compose files; a service counts as known
# if any of them names it, so optional parts (docker-compose.*.yaml) stay.
nettrades_remove_retired_containers() {
    local dir="$1" id service
    while IFS=$'\t' read -r id service; do
        if [[ -n "$service" ]] && ! grep -qE "^  ${service}:" "$dir"/docker-compose*.yaml; then
            log_info "Removing the container of '$service': this version doesn't have it any more."
            docker rm -f "$id" > /dev/null < /dev/null || log_warning "Container $id could not be removed."
        fi
    done < <(docker ps -a --filter "label=com.docker.compose.project.working_dir=$dir" \
        --format '{{.ID}}\t{{.Label "com.docker.compose.service"}}' 2>/dev/null)
}


# -----------------------------------------------------------------------------
# Docker command wrapper — handles sudo when the current shell does not
# yet have the docker group active.
# -----------------------------------------------------------------------------
# The standard `usermod -aG docker $USER` does not affect the current
# shell. A user who just installed Docker and runs nettrades-setup.sh
# in the same session will hit:
#     permission denied while trying to connect to the docker API at
#     unix:///var/run/docker.sock
# on every docker command.
#
# This wrapper detects that situation once and uses `sudo docker` for
# the rest of the session. Phase scripts that source common.sh should
# call `docker_compose` and `docker_cmd` instead of the raw binary.
# -----------------------------------------------------------------------------
init_docker_cmd() {
    if [[ -n "${DOCKER_CMD:-}" ]]; then
        return 0
    fi
    if docker info &>/dev/null; then
        export DOCKER_CMD="docker"
    elif sudo -n docker info &>/dev/null 2>&1; then
        export DOCKER_CMD="sudo docker"
        # On standard error: the first use can be inside $(...), where the
        # message would become part of the value. A script that got these
        # functions from its parent has no log_warning.
        if declare -F log_warning >/dev/null; then
            log_warning "Docker requires sudo in this shell (you may not have picked up the docker group yet)." >&2
            log_warning "To avoid this next time: run 'newgrp docker' or log out and back in." >&2
        fi
    else
        # Neither form worked. Let the caller see the real error.
        export DOCKER_CMD="docker"
    fi
}

docker_cmd() {
    init_docker_cmd
    if [[ "${DOCKER_CMD:-docker}" == "sudo docker" ]]; then
        sudo docker "$@"
    else
        docker "$@"
    fi
}

docker_compose() {
    init_docker_cmd
    if [[ "${DOCKER_CMD:-docker}" == "sudo docker" ]]; then
        sudo docker compose "$@"
    else
        docker compose "$@"
    fi
}

# nettrades_gpu_in_docker: whether a container can use the NVIDIA GPU, asked
# by running nvidia-smi in one. When it can't, Docker's own last lines are
# printed, because the reason decides what helps: a missing right, a GPU
# that Docker doesn't see, or an image that couldn't be downloaded.
NETTRADES_GPU_TEST_IMAGE="nvidia/cuda:12.4.1-base-ubuntu22.04"
nettrades_gpu_in_docker() {
    local answer
    if answer="$(docker_cmd run --rm --gpus all "$NETTRADES_GPU_TEST_IMAGE" nvidia-smi 2>&1)"; then
        return 0
    fi
    tail -n 5 <<< "$answer"
    return 1
}
export -f init_docker_cmd
export -f docker_cmd
export -f docker_compose

# The choice is made when Docker is first used, not when this file is loaded:
# loading it must not call sudo, for example for --help. A script that calls
# docker_cmd in subshells runs init_docker_cmd itself first, so that Docker is
# asked once.

# -----------------------------------------------------------------------------
# Secret Generation
# -----------------------------------------------------------------------------
generate_secret() {
    openssl rand -base64 32 | tr -d '\n'
}

# =============================================================================
# SAFE SED REPLACEMENT – ROBUST VERSION USING PYTHON
# =============================================================================
# Replaces a line in a .env file with a new value, properly quoting the value.
# Handles ANY special character (including single quotes, backslashes, etc.)
# without breaking the shell or sed.
#
# Usage: safe_sed_replace <file> <key> <new_value>
# Example: safe_sed_replace .env POSTGRES_PASSWORD "p@ssw'ord"
# =============================================================================
safe_sed_replace() {
    local file="$1"
    local pattern="$2"
    local replacement="$3"
    # Use Python to safely replace the line.
    #
    # Two safety properties, both of which were missing in an earlier
    # version and caused a real .env corruption:
    #
    # 1. If the last line of the file has no trailing newline, the
    #    earlier version appended the new key on the same line. The fix
    #    is to normalise the file so every line ends with \n before
    #    processing, and to ensure the last written line also ends with
    #    \n.
    #
    # 2. Do not create a duplicate key. If the key is already present,
    #    replace it in place (the earlier version did this correctly).
    python3 -c "
import sys
file, pattern, repl = sys.argv[1], sys.argv[2], sys.argv[3]
with open(file, 'r') as f:
    text = f.read()

# Normalise: guarantee a trailing newline so appends go on their own line.
if text and not text.endswith('\n'):
    text += '\n'

lines = text.splitlines(keepends=True)
found = False
with open(file, 'w') as f:
    for line in lines:
        if line.startswith(pattern + '='):
            f.write(f'{pattern}={repr(repl)}\n')
            found = True
        else:
            f.write(line)
    if not found:
        f.write(f'{pattern}={repr(repl)}\n')
" "$file" "$pattern" "$replacement"
}

# -----------------------------------------------------------------------------
# WireGuard Helper Functions
# -----------------------------------------------------------------------------

# nettrades_retry WHAT COMMAND [ARGUMENT...]
# Runs a command that needs the network. When it fails, it is tried again
# after 10, 30 and 60 seconds; the last failure is the result. WHAT names it in
# the message, for example "Downloading the images".
nettrades_retry() {
    local what="$1" pause
    shift
    for pause in 10 30 60; do
        if "$@"; then return 0; fi
        log_warning "$what failed (see above). Trying again in $pause seconds..."
        sleep "$pause"
    done
    "$@"
}

# -----------------------------------------------------------------------------
# CPU Feature Detection
# -----------------------------------------------------------------------------

# -----------------------------------------------------------------------------
# GPU Vendor Detection (extended)
# -----------------------------------------------------------------------------

# Detect GPU vendor (nvidia, amd, intel, or none)
# Usage: detect_gpu_vendor
detect_gpu_vendor() {
    if command -v nvidia-smi &>/dev/null && nvidia-smi &>/dev/null; then
        echo "nvidia"
    elif command -v rocminfo &>/dev/null && rocminfo &>/dev/null; then
        echo "amd"
    elif command -v clinfo &>/dev/null && clinfo &>/dev/null; then
        # Check if Intel GPU
        # Read whole first: grep stops at the first match, and a clinfo that is
        # still writing then counts as a failure (pipefail).
        if grep -qi "intel" <<<"$(clinfo 2>/dev/null)"; then
            echo "intel"
        else
            echo "other"
        fi
    else
        echo "none"
    fi
}

# =============================================================================
# Domain Validation
# =============================================================================

validate_domain() {
    local domain="$1"
    # Basic domain validation: must not be localhost, IP, or contain dangerous chars
    if [[ -z "$domain" ]] || [[ "$domain" == "localhost" ]] || [[ "$domain" == "changeit" ]]; then
        return 1
    fi
    if [[ "$domain" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        return 1
    fi
    # Allow subdomains and hyphens
    if [[ "$domain" =~ ^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?)*$ ]]; then
        return 0
    fi
    return 1
}

# -----------------------------------------------------------------------------
# Session secret generator (used by the nettrades-ui session middleware)
# -----------------------------------------------------------------------------
# 32 random bytes, base64-encoded (44 characters with padding).
# Suitable for Starlette's SessionMiddleware secret_key.
generate_session_secret() {
    openssl rand -base64 32 | tr -d '\n'
}

# -----------------------------------------------------------------------------
# Read a value from deploy/docker/.env, stripping surrounding quotes.
# Usage: env_get LANGGRAPH_API_KEY
# -----------------------------------------------------------------------------
env_get() {
    local key="$1"
    local env_file="${2:-$PROJECT_ROOT/deploy/docker/.env}"
    grep "^${key}=" "$env_file" 2>/dev/null | cut -d= -f2- | tr -d "'\""
}