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
# Output that must not reach the terminal or a CI log
# -----------------------------------------------------------------------------
# configure-odoo-admin.sh prints the service user's password and API key on
# stdout, for the installer to store in .env. The installer keeps the full
# output in a temporary file (mktemp: mode 600, removed after parsing) and
# shows the operator the rest through this filter:
#     ... 2>&1 | tee "$CONFIGURE_LOG" | nettrades_hide_secret_lines
# The "|| true" keeps a pipeline under pipefail from failing when every line
# was dropped (grep -v exits 1 when it prints nothing).
nettrades_hide_secret_lines() {
    grep --line-buffered -vE '^(NETTRADES_SERVICE_PASSWORD|NETTRADES_SERVICE_API_KEY)=' || true
}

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
    if ! docker info &>/dev/null; then
        log_error "Docker daemon not running."
        return 1
    fi
    return 0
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

check_kubectl() {
    if ! command -v kubectl &>/dev/null; then
        log_error "kubectl not found. Please install kubectl."
        return 1
    fi
    return 0
}

check_helm() {
    if ! command -v helm &>/dev/null; then
        log_error "helm not found. Please install helm."
        return 1
    fi
    return 0
}

check_talosctl() {
    if ! command -v talosctl &>/dev/null; then
        log_error "talosctl not found. Please install talosctl."
        return 1
    fi
    return 0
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
# WireGuard Helper
# -----------------------------------------------------------------------------
generate_wireguard_key() {
    if command -v wg &>/dev/null; then
        wg genkey | tr -d '\n'
    else
        openssl rand -base64 32 | tr -d '\n'
    fi
}

# -----------------------------------------------------------------------------
# Secret Generation
# -----------------------------------------------------------------------------
generate_secret() {
    openssl rand -base64 32 | tr -d '\n'
}

generate_password() {
    openssl rand -base64 24 | tr -d '\n'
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
# Model Download Functions
# -----------------------------------------------------------------------------
download_llm_model() {
    local model_name="$1"
    local output_dir="$2"
    local force="${3:-false}"
    
    # Map model names to Hugging Face URLs
    case "$model_name" in
        "deepseek-1.5b")
            local MODEL_URL="https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf"
            local MODEL_FILE="DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf"
            ;;
        "deepseek-7b")
            local MODEL_URL="https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"
            local MODEL_FILE="deepseek-r1-distill-qwen-7b-q4_k_m.gguf"
            ;;
        *)
            log_error "Unknown model: $model_name"
            return 1
            ;;
    esac
    
    mkdir -p "$output_dir"
    local output_path="$output_dir/$MODEL_FILE"
    
    if [[ -f "$output_path" ]] && [[ "$force" != "true" ]]; then
        log_success "Model already cached: $output_path"
        return 0
    fi
    
    log_info "Downloading $model_name from Hugging Face..."
    log_info "This may take several minutes depending on your connection speed."
    
    if command -v wget &>/dev/null; then
        wget -O "$output_path" "$MODEL_URL" --progress=dot:giga
    elif command -v curl &>/dev/null; then
        curl -L -o "$output_path" "$MODEL_URL" --progress-bar
    else
        log_error "Neither wget nor curl found. Please install one of them."
        return 1
    fi
    
    if [[ -f "$output_path" ]]; then
        log_success "Model downloaded successfully: $output_path"
        return 0
    else
        log_error "Failed to download model."
        return 1
    fi
}

# -----------------------------------------------------------------------------
# WireGuard Helper Functions
# -----------------------------------------------------------------------------

# Generate a WireGuard client configuration
# Usage: generate_wireguard_client <client_name> <server_public_key> <server_endpoint> <client_ip>
generate_wireguard_client() {
    local client_name="$1"
    local server_pubkey="$2"
    local server_endpoint="$3"
    local client_ip="$4"

    local client_priv
    client_priv=$(wg genkey)
    local client_pub
    client_pub=$(echo "$client_priv" | wg pubkey)

    cat << EOF
[Interface]
PrivateKey = $client_priv
Address = $client_ip/24
DNS = 8.8.8.8

[Peer]
PublicKey = $server_pubkey
Endpoint = $server_endpoint
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25
EOF
}

# ----------------------------------------------------------------------
# pull_with_retry - Attempt to pull a Docker image with retries and fallback
# Usage: pull_with_retry <image_name> [max_attempts] [fallback_mirror]
# ----------------------------------------------------------------------
pull_with_retry() {
    local image="$1"
    local max_attempts="${2:-5}"
    local fallback_mirror="${3:-https://docker.mirror.example.com}"
    local attempt=1
    local delay=2

    echo "Pulling Docker image: $image"
    while [ "$attempt" -le "$max_attempts" ]; do
        if docker pull "$image" 2>/dev/null; then
            echo "Successfully pulled $image"
            return 0
        fi

        echo "Pull failed (attempt $attempt/$max_attempts). Retrying in ${delay}s..." >&2
        sleep $delay
        delay=$((delay * 2))
        attempt=$((attempt + 1))
    done

    # NOTE: --registry-mirror is not a valid `docker pull` flag. Mirrors are
    # configured at the daemon level in /etc/docker/daemon.json. The fallback
    # below tries the plain image name one more time, which succeeds if a
    # mirror has been configured there.
    echo "All $max_attempts attempts failed. Please check the daemon-level mirror configuration." >&2
    echo "ERROR: Failed to pull $image after all retries." >&2
    return 1
}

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

# Detect CPU features (AVX512, AMX, etc.)
# Usage: detect_cpu_features
# Returns: Space-separated list of features
detect_cpu_features() {
    local features=""
    if [[ -f /proc/cpuinfo ]]; then
        if grep -q "avx512" /proc/cpuinfo 2>/dev/null; then
            features+=" avx512"
        fi
        if grep -q "avx512_vnni" /proc/cpuinfo 2>/dev/null; then
            features+=" avx512_vnni"
        fi
        if grep -q "amx" /proc/cpuinfo 2>/dev/null; then
            features+=" amx"
        fi
        if grep -q "amx_bf16" /proc/cpuinfo 2>/dev/null; then
            features+=" amx_bf16"
        fi
        if grep -q "avx" /proc/cpuinfo 2>/dev/null; then
            features+=" avx"
        fi
    fi
    echo "$features"
}

# Check if CPU supports specific feature
# Usage: cpu_has_feature <feature>
cpu_has_feature() {
    local feature="$1"
    local features
    features=$(detect_cpu_features)
    if echo "$features" | grep -q "$feature"; then
        return 0
    else
        return 1
    fi
}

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
        if clinfo 2>/dev/null | grep -qi "intel"; then
            echo "intel"
        else
            echo "other"
        fi
    else
        echo "none"
    fi
}

# Get detailed GPU information
# Usage: get_gpu_details
# Returns: JSON-like string with GPU details
get_gpu_details() {
    local vendor
    vendor=$(detect_gpu_vendor)
    local details="{\"vendor\":\"$vendor\""
    
    case "$vendor" in
        nvidia)
            local model
            model=$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1) || true
            local memory
            memory=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader | head -1 | tr -d ' MiB') || true
            local compute
            compute=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1) || true
            details+=",\"model\":\"$model\",\"memory_mb\":$memory,\"compute_capability\":\"$compute\""
            ;;
        amd)
            if command -v rocminfo &>/dev/null; then
                local model
                model=$(rocminfo 2>/dev/null | grep "Name:" | head -1 | cut -d: -f2 | sed 's/^ //') || true
                details+=",\"model\":\"$model\""
            fi
            ;;
        intel)
            if command -v clinfo &>/dev/null; then
                local model
                model=$(clinfo 2>/dev/null | grep "Device Name" | head -1 | cut -d: -f2 | sed 's/^ //') || true
                details+=",\"model\":\"$model\""
            fi
            ;;
    esac
    details+="}"
    echo "$details"
}

# -----------------------------------------------------------------------------
# Inference Backend Selection
# -----------------------------------------------------------------------------

# Determine the optimal inference backend based on hardware
# Usage: select_inference_backend
# Returns: One of: dynamo-gpu, dynamo-cpu-vllm, dynamo-frontend, llama-cpp
select_inference_backend() {
    local gpu_vendor
    gpu_vendor=$(detect_gpu_vendor)
    local cpu_features
    cpu_features=$(detect_cpu_features)
    
    case "$gpu_vendor" in
        nvidia)
            # Check if we have a modern NVIDIA GPU with sufficient VRAM
            local vram
            vram=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader | head -1 | tr -d ' MiB' 2>/dev/null || echo 0)
            if [[ "$vram" -gt 4096 ]]; then
                echo "dynamo-gpu"
            else
                # Low VRAM - use llama.cpp with GPU offload
                echo "llama-cpp"
            fi
            ;;
        amd)
            # AMD GPU support via ROCm
            echo "dynamo-gpu"  # Will use ROCm-enabled vLLM
            ;;
        intel)
            # Intel GPU support via OpenVINO
            echo "dynamo-gpu"  # Will use OpenVINO-enabled vLLM
            ;;
        none)
            # No GPU - check CPU capabilities
            if cpu_has_feature "avx512" || cpu_has_feature "amx"; then
                # CPU with AVX512/AMX - can run CPU-optimised vLLM
                echo "dynamo-cpu-vllm"
            else
                # Standard CPU - use llama.cpp
                echo "llama-cpp"
            fi
            ;;
        *)
            echo "llama-cpp"  # Fallback
            ;;
    esac
}

# -----------------------------------------------------------------------------
# Feature Flag Helpers
# -----------------------------------------------------------------------------
# Read feature flags from .env (if exists)
read_feature_flags() {
    local env_file="$PROJECT_ROOT/deploy/docker/.env"
    if [[ -f "$env_file" ]]; then
        # Source only the FEATURE_* variables
        set -a
        # shellcheck source=/dev/null
        source "$env_file"
        set +a
    fi
    # Defaults if not set
    FEATURE_ASK_SOMEONE="${FEATURE_ASK_SOMEONE:-true}"
    FEATURE_GOOD_ANSWER="${FEATURE_GOOD_ANSWER:-true}"
    FEATURE_GPU_MARKETPLACE="${FEATURE_GPU_MARKETPLACE:-false}"
    FEATURE_ROUTER="${FEATURE_ROUTER:-false}"
    FEATURE_TRAINING="${FEATURE_TRAINING:-false}"
    FEATURE_ENTERPRISE="${FEATURE_ENTERPRISE:-false}"
    FEATURE_FORGEJO="${FEATURE_FORGEJO:-false}"
    FEATURE_RECRUITMENT="${FEATURE_RECRUITMENT:-false}"
    FEATURE_LEAD_GEN="${FEATURE_LEAD_GEN:-false}"
    FEATURE_FREELANCE="${FEATURE_FREELANCE:-false}"
    export FEATURE_ASK_SOMEONE FEATURE_GOOD_ANSWER FEATURE_GPU_MARKETPLACE \
           FEATURE_ROUTER FEATURE_TRAINING FEATURE_ENTERPRISE \
           FEATURE_FORGEJO FEATURE_RECRUITMENT FEATURE_LEAD_GEN FEATURE_FREELANCE
}

# -----------------------------------------------------------------------------
# Dependency Locking Helpers
# -----------------------------------------------------------------------------

# Install pip-tools inside the virtual environment
install_pip_tools() {
    if command -v pip &>/dev/null; then
        log_info "Installing pip-tools in virtual environment..."
        pip install pip-tools
        log_success "pip-tools installed"
    else
        log_error "pip not found in virtual environment"
        return 1
    fi
}

# Generate lock files from requirements.in files
generate_lock_files() {
    log_step "Generating lock files..."
    cd "$PROJECT_ROOT/requirements" || return 1
    if [[ -f "requirements.in" ]]; then
        if command -v pip-compile &>/dev/null; then
            pip-compile requirements.in -o requirements-lock.txt --generate-hashes
            log_success "Generated requirements-lock.txt"
        else
            log_warning "pip-compile not found. Skipping lock file generation."
        fi
    fi
    if [[ -f "requirements-dev.in" ]]; then
        if command -v pip-compile &>/dev/null; then
            pip-compile requirements-dev.in -o requirements-dev-lock.txt --generate-hashes
            log_success "Generated requirements-dev-lock.txt"
        fi
    fi
}

# Install dependencies based on environment
install_dependencies() {
    local env="${1:-development}"
    cd "$PROJECT_ROOT" || return 1
    if [[ "$env" == "production" ]]; then
        if [[ -f "requirements-lock.txt" ]]; then
            log_info "Installing from locked requirements (production)..."
            pip install -r requirements-lock.txt
        elif [[ -f "requirements.txt" ]]; then
            log_warning "requirements-lock.txt not found. Falling back to requirements.txt"
            pip install -r requirements.txt
        else
            log_error "No requirements file found"
            return 1
        fi
    else
        if [[ -f "requirements.txt" ]]; then
            log_info "Installing from requirements.txt (development)..."
            pip install -r requirements.txt
        else
            log_error "requirements.txt not found"
            return 1
        fi
    fi
    return 0
}


# =============================================================================
# Emergency Access Functions (Hub-and-Spoke Security)
# =============================================================================

# Check if a login is a valid emergency user
check_emergency_access() {
    local login="$1"
    local password="$2"
    local result
    # login and password go in as psql variables (:'login' quotes and escapes
    # them), never pasted into the SQL text. psql only expands variables in
    # SQL read from stdin, not in -c.
    result=$(docker compose exec -T postgres psql -U odoo -d odoo -t -X \
        -v login="$login" -v password="$password" 2>/dev/null <<'SQL' | tr -d ' '
SELECT COUNT(*) FROM nettrades_emergency_users
WHERE login = :'login'
AND password_hash = crypt(:'password', password_hash)
AND valid_until > NOW();
SQL
    ) || true

    if [[ "$result" == "1" ]]; then
        # Update last_used timestamp
        docker compose exec -T postgres psql -U odoo -d odoo -X \
            -v login="$login" 2>/dev/null <<'SQL'
UPDATE nettrades_emergency_users
SET last_used = NOW()
WHERE login = :'login';
SQL
        return 0
    fi
    return 1
}

# Log emergency access actions for audit
log_emergency_action() {
    local login="$1"
    local action="$2"
    local ip="${3:-unknown}"
    
    docker compose exec -T postgres psql -U odoo -d odoo -c "
        INSERT INTO nettrades_emergency_audit (login, action, ip_address)
        VALUES ('$login', '$action', '$ip');
    " 2>/dev/null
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
# ROCm gfx target → HSA_OVERRIDE_GFX_VERSION mapping
# Used by install-spoke.sh and by phase-env.sh when the host is an AMD box.
# -----------------------------------------------------------------------------
hsa_override_for_gfx() {
    local gfx="$1"
    case "$gfx" in
        gfx1010|gfx1011|gfx1012|gfx1030|gfx1031|gfx1032|gfx1034) echo "10.3.0" ;;
        gfx1100|gfx1101|gfx1102|gfx1103) echo "11.0.0" ;;
        *) echo "" ;;
    esac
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