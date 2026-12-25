#!/bin/bash
# =============================================================================
# FILE: scripts/nettrades-setup.sh
# =============================================================================
# PURPOSE:
#   NETTRADES platform unified setup orchestrator.
#   Single entry point for installation, deployment, modules, monitoring.
#
# PHASES:
#   0 – System Preparation & Hardening
#   1 – Development Environment (with Python virtual environment)
#   2 – Single-VM Deployment (with NVIDIA Dynamo + llama.cpp fallback)
#   3 – Kubernetes Scaling
#   4 – Module Installation
#   5 – Monitoring Setup
#
# INFERENCE ARCHITECTURE:
#   - Primary: NVIDIA Dynamo (GPU-accelerated, distributed, includes vLLM)
#   - Fallback: llama.cpp (CPU, zero-dependency)
#   - Odoo provides the governance layer (users, models, GPU resources)
#   - LangGraph (custom app.py + uvicorn) orchestrates agents with state persistence
#
# USAGE:
#   ./nettrades-setup.sh <PROFILE> [options]   (CLI mode)
#   ./nettrades-setup.sh                       (asks what to install)
#   ./nettrades-setup.sh --help                Show help.
#
# QUESTIONS:
#   They all come before the first change to the computer: what to install (only
#   without a profile), the web address, and the password for sudo. After that
#   nobody has to stay at the terminal. --auto asks nothing.
#
# NEW OPTIONS:
#   --production        Set environment to production (applies hardening)
#   --development       Set environment to development (no hardening) [default]
#   --regenerate-secrets Fill in missing passwords and keys in .env
#   --reset-data        Delete all the data (asks first) and install again
#   --with-finetune     Install fine-tuning packages (torch, unsloth, axolotl)
#   --with-grove        Deploy Grove observability platform
#   --with-kai          Deploy KAI Scheduler for GPU scheduling (K8s)
#   --with-router       Install and configure the bridge module for routing
#   --with-cuvs         Install RAPIDS cuVS for GPU-accelerated vector search
#   --domain=ADDRESS    The web address: a domain name or an IP address
#   --platform          Override platform detection (linux, macos, wsl)
#
# UPDATES (2026-08):
#   - VIRTUAL ENVIRONMENT IS NOW MANDATORY – Phase 1 must create it.
#   - All Python scripts now run inside the venv.
#   - Added checks to ensure venv exists before any Python operations.
#   - Added --with-grove and --with-kai options for optional components.
#   - Added --with-router option for Sovereign AI Router mode.
#   - Added --domain option for production external access.
#   - Fixed gVisor installation with official repository and robust retries.
#   - Optimised line-ending fix with a marker to skip repeated runs.
#   - Improved Python virtual environment creation to ensure ensurepip is available.
#   - Added platform-based gVisor verification to skip on WSL reliably.
#   - FIXED: Moved PLATFORM detection before AUTO-FIX PERMISSIONS block.
#   - ADDED: --with-cuvs flag for RAPIDS cuVS installation.
#
# UPDATES (2026-10-21):
#   - FIXED: Moved line-ending fix to pre-flight hygiene to prevent early phase failures.
#   - FIXED: Added automatic installation of missing packages (curl, etc.) in --auto mode.
#   - FIXED: Added dynamic DOCKER_CMD detection (sudo vs no sudo) to handle group permissions.
#   - FIXED: Added macOS skip for gVisor installation (Docker Desktop is used instead).
#   - FIXED: Replaced log_debug with log_info to prevent unbound function errors.
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

set -euo pipefail

# -----------------------------------------------------------------------------
# Script setup and paths
# -----------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# -----------------------------------------------------------------------------
# Source shared libraries
# -----------------------------------------------------------------------------
# shellcheck source=lib/colors.sh
source "$SCRIPT_DIR/lib/colors.sh"
# shellcheck source=lib/logging.sh
source "$SCRIPT_DIR/lib/logging.sh"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"
# shellcheck source=lib/web-address.sh
source "$SCRIPT_DIR/lib/web-address.sh"
# shellcheck source=lib/installation-data.sh
source "$SCRIPT_DIR/lib/installation-data.sh"

# -----------------------------------------------------------------------------
# Detect platform early (needed for AUTO-FIX PERMISSIONS)
# -----------------------------------------------------------------------------
PLATFORM="$(detect_platform)"
OS="$(detect_os)"
export PLATFORM OS

# =============================================================================
# PREPARING THE COMPUTER
# =============================================================================
# Called from the main script once the command line has been read and checked,
# so a mistyped command, --help and --validate-config change nothing.
prepare_machine() {

# -----------------------------------------------------------------------------
# Robust Docker Command Prefix
# -----------------------------------------------------------------------------
# On Linux, if the user was just added to the docker group, the current shell 
# session hasn't picked up the group yet. We use sudo to ensure docker commands
# work immediately without requiring a logout/reboot.
if [[ "$OS" == "linux" ]]; then
    if [[ $EUID -eq 0 ]]; then
        DOCKER_CMD=(docker)
    elif ! docker info &>/dev/null; then
        DOCKER_CMD=(sudo docker)
    else
        DOCKER_CMD=(docker)
    fi
else
    DOCKER_CMD=(docker)
fi
export DOCKER_CMD

# =============================================================================
# PRE-FLIGHT HYGIENE — runs before Phase 0 on every profile and every machine.
# =============================================================================
# Three failure modes have been observed in the wild and are cheap to prevent
# here rather than let them abort the deploy mid-phase:
#
#   1. `deploy/docker/.env` is a DIRECTORY. Docker Compose creates this when
#      the bind-mount source `./.env` is missing at `docker compose up` time.
#      `rm -f` cannot remove a directory, so a naive cleanup leaves it in
#      place and every subsequent `cp` into it fails with
#      "cannot create regular file '.../.env/.env.example'".
#
#   2. `.env.example` ends with a literal two-character sequence `\` `n` on
#      its own line. When the copied `.env` is sourced by bash, that line is
#      parsed as the command `n`, producing:
#          /path/.env: line NNN: n: command not found
#      and leaving the environment partially populated.
#
#   3. A previous run left `wireguard-go` running. Phase 0 tries to `cp` the
#      new binary over `/usr/local/bin/wireguard-go` and fails with
#      "Text file busy".
#
# All three are repaired here, in-place, idempotently.
# =============================================================================

# ---- (1) Remove a stale .env directory -------------------------------------
if [[ -d "$PROJECT_ROOT/deploy/docker/.env" ]]; then
    log_warning "deploy/docker/.env is a directory (Docker Compose bind-mount artefact). Removing it."
    rm -rf "$PROJECT_ROOT/deploy/docker/.env"
    log_success "Stale .env directory removed."
fi

# ---- (2) Repair trailing "\n" artefacts in .env.example --------------------
if [[ -f "$PROJECT_ROOT/deploy/docker/.env.example" ]]; then
    python3 - "$PROJECT_ROOT/deploy/docker/.env.example" <<'PYEOF'
import sys
path = sys.argv[1]
with open(path) as f:
    text = f.read()
lines = text.splitlines(keepends=True)
cleaned = [ln for ln in lines if ln.strip() != r'\n']
out = "".join(cleaned)
out = out.rstrip('\n') + '\n' if out else out
if out != text:
    with open(path, 'w') as f:
        f.write(out)
    print(f"[preflight] repaired trailing \\n artefacts in {path}")
else:
    print(f"[preflight] {path} is clean")
PYEOF
fi

# ---- (3) Kill any running wireguard-go so the binary can be replaced -------
# Only attempt this on Linux where wireguard-go exists as a daemon. On WSL
# the userspace fallback is used, so this is safe.
if [[ "$PLATFORM" == "wsl" || "$PLATFORM" == "linux" ]]; then
    if pgrep -f "wireguard-go wg0" >/dev/null 2>&1; then
        log_info "Stopping stale wireguard-go process (binary will be replaced by Phase 0)."
        sudo pkill -f "wireguard-go wg0" 2>/dev/null || true
        # Give the kernel a moment to release the file handle before Phase 0
        # tries to overwrite the binary.
        sleep 1
        # Bring the interface down so the next start is clean.
        sudo ip link delete wg0 2>/dev/null || true
    fi
fi

# ---- (4) Fix Line Endings (CRLF to LF) -------------------------------------
# Windows transfers often leave CRLF line endings, which break bash scripts
# and Python files. We run this at the very top so no phase fails due to this.
if [[ ! -f "$PROJECT_ROOT/.line-endings-fixed" ]]; then
    if [[ -f "$PROJECT_ROOT/scripts/fix-line-endings.sh" ]]; then
        log_info "Pre-flight: Fixing line endings (converting to LF)..."
        bash "$PROJECT_ROOT/scripts/fix-line-endings.sh" --force >/dev/null 2>&1 || true
        touch "$PROJECT_ROOT/.line-endings-fixed"
        log_success "Line endings fixed."
    else
        log_warning "fix-line-endings.sh not found – skipping line ending fix"
    fi
else
    log_info "Line endings already fixed – skipping"
fi


# =============================================================================
# AUTO-FIX PERMISSIONS (WSL/Windows compatibility)
# =============================================================================
if [ "$PLATFORM" = "wsl" ]; then
    # Check if any files in the project are owned by root
    if grep -q . < <(find "$PROJECT_ROOT" -maxdepth 1 -user root 2>/dev/null); then
        log_info "Some project files are owned by root. Fixing permissions..."
        sudo chown -R "$(whoami):$(whoami)" "$PROJECT_ROOT"
        log_success "Permissions fixed."
    fi


    # Ensure .env has correct permissions
    if [ -f "$PROJECT_ROOT/deploy/docker/.env" ]; then
        # It holds the service secrets: readable by its owner only, as
        # Phase 1 (phase-env.sh) writes it.
        chmod 600 "$PROJECT_ROOT/deploy/docker/.env" 2>/dev/null || true
    fi

    # Ensure docker.sock is accessible (add user to docker group)

    if ! grep -q docker < <(groups); then
        log_info "Adding user to docker group..."
        # Ensure the docker group exists
        if ! getent group docker >/dev/null; then
            log_info "Docker group not found. Creating it..."
            sudo groupadd docker
        fi
        sudo usermod -aG docker "$(whoami)"
        log_info "You can use Docker without sudo from your next sign-in; this installation goes on right now (run_phase)."
    fi

fi

# =============================================================================
# On native Linux with a GPU, ensure the current user can access it.
# =============================================================================
if [[ "$PLATFORM" != "wsl" && "$OS" == "linux" ]]; then
    if grep -qiE "VGA.*(AMD|Radeon)|Display.*(AMD|Radeon)" < <(lspci 2>/dev/null); then
        if ! grep -qw render < <(groups "$(whoami)"); then
            log_info "Adding $(whoami) to the render and video groups (AMD GPU access)"
            sudo usermod -a -G render,video "$(whoami)" || true
        fi
    fi
fi

} # end of prepare_machine


# -----------------------------------------------------------------------------
# Read feature flags (early, for installer UI)
# -----------------------------------------------------------------------------
read_feature_flags

# -----------------------------------------------------------------------------
# Load .env if present (overrides environment)
# -----------------------------------------------------------------------------
if [ -f "$PROJECT_ROOT/deploy/docker/.env" ]; then
    set -a          # automatically export all sourced variables
    # Without the carriage returns a copy from Windows can have: they would
    # become part of the values.
    # shellcheck source=/dev/null
    source <(tr -d '\r' < "$PROJECT_ROOT/deploy/docker/.env")
    set +a
fi

# Default USE_UV to true if not set (user can override via .env or env var)
USE_UV="${USE_UV:-true}"
export USE_UV

# -----------------------------------------------------------------------------
# Python virtual environment setup – exported for all phases
# VIRTUAL ENVIRONMENT IS NOW MANDATORY.
# -----------------------------------------------------------------------------
VENV_DIR="${VENV_DIR:-$PROJECT_ROOT/.venv}"
export VENV_DIR

# -----------------------------------------------------------------------------
# Defaults
# -----------------------------------------------------------------------------
ENVIRONMENT="${ENVIRONMENT:-development}"
# Only the command line turns these two on, never a variable or .env.
REGENERATE_SECRETS=false
RESET_DATA=false
FORCE=false
UPGRADE=false
SKIP_INSTALLED=true
AUTO=false
WITH_FINETUNE=false
WITH_GROVE=false
WITH_KAI=false
WITH_ROUTER=false
WITH_CUVS=false
WITH_DYNAMO=false
DOMAIN=""
PHASES_LIST=""
PROFILE=""
INTERACTIVE=false
ENVIRONMENT_GIVEN=false
PLATFORM_OVERRIDE=""
VALIDATE_CONFIG=false

# -----------------------------------------------------------------------------
# Show help
# -----------------------------------------------------------------------------
show_help() {
    # The colour variables hold escape sequences as text (\033[...); %b
    # turns them into colours instead of printing them literally.
    local text
    text=$(cat << EOF
${GREEN}NETTRADES.AI – Unified Setup Orchestrator${NC}

${YELLOW}USAGE:${NC}
    ./nettrades-setup.sh <PROFILE> [options]   (CLI mode)
    ./nettrades-setup.sh                       (asks what to install)
    ./nettrades-setup.sh --help                Show help.

${YELLOW}TIERS (ADR-031):${NC}
    HUB          nettrades.ai or a data centre: accounts and marketplaces (not installed here)
    Coordinator  one per network: identity, policy, routing, audit (profile: coordinator)
    NODE         one per computer: daemon and inference engine (profile: node; the
                 desktop NODE is installed with the NETTRADES Launcher)

${YELLOW}ENVIRONMENTS:${NC}
    --development   Development mode [default].
    --production    Production mode: recorded in .env (ENVIRONMENT=production), so
                    destroy-rebuild.sh and rebuild-odoo.sh refuse to run, the services
                    refuse DISABLE_AUTH=true, and --force asks once before it starts.
    Phase 0 hardens SSH and turns on the UFW firewall in both modes.

${YELLOW}PHASES:${NC}
    0  System Preparation & Hardening
    1  Development Environment (with Python virtual environment) – MANDATORY
    2  Single-VM Deployment (with NVIDIA Dynamo + llama.cpp fallback)
    3  Kubernetes Scaling
    4  Module Installation
    5  Monitoring Setup
    6  Inference Backend Deployment

${YELLOW}PROFILES (CLI):${NC}
    dev         : Phase 1 (development environment)
    deploy      : Phase 0 + Phase 1 + Phase 2 (single-VM deployment)
    k8s         : Phase 0 + Phase 1 + Phase 3 (Kubernetes scaling)
    monitoring  : Phase 5 (Prometheus & Grafana setup)
    modules     : Phase 4 (install/upgrade Odoo modules only)
    all         : Phase 0 + 1 + 2 + 4 + 5 + 6 (full deployment)
    coordinator : A Coordinator, the full stack – Phase 0,1,2,4,5,6 (old name: sub-hub)
    hub         : The same full stack – Phase 0,1,2,4,5,6 (old name for a Coordinator)
    node        : A GPU-worker NODE (requires --hub-host and --token-file) – delegates to
                  install-spoke.sh (old name: spoke)

${YELLOW}OPTIONS (CLI):${NC}
    --force               Repeat phases that are already completed, with the code that is
                          here now. The data, the passwords and .env stay.
    --upgrade             Upgrade existing modules instead of fresh install.
    --skip-installed      Skip already installed Odoo modules.
    --auto                Run in non-interactive mode (use defaults, no prompts).
    --interactive         Ask what to install, as without a profile.
    --regenerate-secrets  Fill in the passwords and keys in .env that are empty or still
                          have the template's value. The others stay. Brings --force.
    --reset-data          Delete ALL the data, after a question, and install again.
    --phases=LIST         Comma-separated list of phases (overrides profile).
    --with-finetune       Install large fine-tuning packages (torch, unsloth, axolotl).
    --with-grove          Deploy Grove observability platform (future scaling).
    --with-kai            Deploy KAI Scheduler for GPU scheduling (K8s).
    --with-cuvs           Install RAPIDS cuVS for GPU-accelerated vector search.
    --with-dynamo         Download the Dynamo (vLLM) model even without an NVIDIA GPU
                          (by default Phase 2 downloads it only when one is found).
    --domain=ADDRESS      The web address, a domain name or an IP address. Without it the
                          installation asks; Enter takes this computer's own address.
    --platform            Override platform detection (linux, macos, wsl).
    --validate-config     Validate all configuration files before deployment
    --hub-host=IP         Required for the 'node' profile. The Coordinator's LAN IP.
    --token-file=FILE     Required for the 'node' profile. File holding the registration token
                          from the Coordinator (chmod 600); "-" reads standard input.
    --inference-capability=rpc_worker|rpc_master|dynamo_worker|local_only

${YELLOW}EXAMPLES:${NC}
    ./nettrades-setup.sh                        # Asks what to install
    ./nettrades-setup.sh deploy --auto          # Automated deploy (development)
    ./nettrades-setup.sh deploy --production    # Deploy with production hardening
    ./nettrades-setup.sh all --force            # Full re-deployment (keeps data)
    ./nettrades-setup.sh all --with-finetune    # Include fine-tuning packages
    ./nettrades-setup.sh all --with-cuvs        # Include RAPIDS cuVS
    ./nettrades-setup.sh all --production --domain=ai.company.com  # External production
    ./nettrades-setup.sh k8s --with-kai         # Kubernetes with KAI Scheduler
    ./nettrades-setup.sh deploy --with-grove    # Deploy with Grove observability
EOF
)
    printf '%b\n' "$text"
}

# =============================================================================
# WHAT TO INSTALL (without a profile, or with --interactive)
# =============================================================================
# Asks and sets PROFILE, and changes nothing. Everything else has a default that
# fits a new computer, or an option (--help).
run_interactive() {
    local answer
    log_header "NETTRADES Setup"
    echo ""
    echo "What do you want to install on this computer?"
    echo ""
    echo "  1) Coordinator   the NETTRADES server of an organisation: the AI Router, the"
    echo "                   web chat, the administration and the monitoring"
    echo "  2) GPU worker    lends this computer's graphics cards to a Coordinator"
    echo "  3) Development   the Python environment for working on NETTRADES itself"
    echo ""
    echo "For a desktop or a laptop there is the NETTRADES Launcher (README.md)."
    while [[ -z "$PROFILE" ]]; do
        read -rp "Your choice [1]: " answer || answer=""
        case "${answer:-1}" in
            1) PROFILE=coordinator ;;
            2) PROFILE=node ;;
            3) PROFILE=dev ;;
            *) echo "Please type 1, 2 or 3." ;;
        esac
    done

    if [[ "$PROFILE" == coordinator && "$ENVIRONMENT_GIVEN" != true ]]; then
        # Whoever answers these questions installs for people. Production mode
        # protects their data: see --production in the help.
        ENVIRONMENT=production
    fi
    if [[ "$PROFILE" == node && ( -z "${HUB_HOST:-}" || -z "${TOKEN_FILE:-}" ) ]]; then
        echo ""
        echo "The Coordinator makes a token file for each GPU worker. On the Coordinator, run"
        echo "  ./scripts/configure-hub-for-spokes.sh"
        echo "and copy the file to this computer."
        read -rp "IP address of the Coordinator: " HUB_HOST || HUB_HOST=""
        read -rp "Path of the token file here: " TOKEN_FILE || TOKEN_FILE=""
        # Typed at a question, ~ stays as it is; the shell doesn't expand it.
        TOKEN_FILE="${TOKEN_FILE/#\~\//$HOME/}"
    fi
}

# ask_to_start: the last question of the wizard, once everything is known.
ask_to_start() {
    local answer
    echo ""
    echo -e "${YELLOW}This installation:${NC}"
    case "$PROFILE" in
        coordinator) echo "  A Coordinator, in $ENVIRONMENT mode, at https://$DOMAIN" ;;
        node | spoke) echo "  A GPU worker of the Coordinator at $HUB_HOST" ;;
        dev) echo "  The development environment in $VENV_DIR" ;;
        *) echo "  Profile $PROFILE" ;;
    esac
    echo "  It needs the internet, and your password for this computer (sudo)."
    echo "  Steps that are already finished are skipped (to repeat them: --force)."
    read -rp "Start? [Y/n]: " answer || answer=n
    if [[ "$answer" =~ ^[Nn] ]]; then
        log_info "Nothing was changed."
        exit 0
    fi
}

# =============================================================================
# THE PASSWORD FOR SUDO, asked once
# =============================================================================
# sudo forgets the password some minutes after its last use. Getting the images
# can take longer, and then the next phase would wait for a person who has left.
keep_sudo() {
    [[ "$OS" == linux && $EUID -ne 0 ]] || return 0
    if ! sudo -n true 2>/dev/null; then
        echo ""
        echo "Your password for this computer is needed to install programs and to set up"
        echo "the firewall. You are asked for it once."
        if ! sudo -v; then
            log_error "Without sudo nothing can be installed. Use an account that may use it."
            exit 1
        fi
    fi
    # It ends with this script: within a minute, if the script is killed.
    while kill -0 "$$" 2>/dev/null && sudo -n true; do sleep 50; done < /dev/null &> /dev/null &
    SUDO_KEEPER=$!
    trap 'kill "$SUDO_KEEPER" 2>/dev/null || true' EXIT
}


# ----------------------------------------------------------------------
# install_gvisor - Installs gVisor (runsc) and configures Docker runtime
# ----------------------------------------------------------------------
install_gvisor() {
    log_info "Installing gVisor (runsc) runtime for container sandboxing..."

    # Detect if we are running inside WSL2
    local is_wsl2=false
    if grep -q Microsoft /proc/version 2>/dev/null || grep -q WSL /proc/sys/fs/binfmt_misc/WSLInterop 2>/dev/null; then
        is_wsl2=true
    fi

    # On WSL2, gVisor is not recommended and we won't install it.
    if [ "$is_wsl2" = true ]; then
        log_info "WSL2 detected – skipping gVisor installation (use default runc runtime)."
        log_info "This is the recommended configuration for WSL2 to avoid network and performance issues."
        return 0
    fi

    # macOS uses Docker Desktop, which runs a Linux VM. gVisor cannot be installed natively on macOS.
    if [ "$OS" == "macos" ]; then
        log_info "macOS detected – skipping gVisor installation (Docker Desktop handles isolation)."
        return 0
    fi

    # ======================================================================
    # Non-WSL2 / Non-macOS: proceed with installation
    # ======================================================================

    # Check if runsc is already installed and registered with Docker
    if command -v runsc &>/dev/null && grep -q runsc < <("${DOCKER_CMD[@]}" info --format '{{json .Runtimes}}' 2>/dev/null); then
        log_success "gVisor already installed and configured."
        return 0
    fi

    # Try apt first (Ubuntu/Debian) – use the official repository method
    if command -v apt &>/dev/null; then
        log_info "Attempting to install runsc via official gVisor repository..."

        # Add the GPG key and repository
        local gpg_keyring="/usr/share/keyrings/gvisor-archive-keyring.gpg"
        if [[ ! -f "$gpg_keyring" ]]; then
            if curl -fsSL https://gvisor.dev/archive.key | sudo gpg --dearmor -o "$gpg_keyring" 2>/dev/null; then
                log_success "gVisor GPG key added."
            else
                log_warning "Failed to download GPG key. Trying alternative method..."
                curl -fsSL https://gvisor.dev/archive.key | sudo apt-key add - 2>/dev/null || {
                    log_error "Failed to add GPG key. Falling back to manual download."
                    # fall through
                }
            fi
        fi

        # Add repository (only if the keyring exists)
        if [ -f "$gpg_keyring" ]; then
            echo "deb [arch=$(dpkg --print-architecture) signed-by=$gpg_keyring] https://storage.googleapis.com/gvisor/releases release main" | \
                sudo tee /etc/apt/sources.list.d/gvisor.list > /dev/null
            log_success "gVisor repository added."
        fi

        # Update and install with retries
        local max_retries=3
        local attempt=1
        while [ $attempt -le $max_retries ]; do
            log_info "Attempt $attempt/$max_retries to install runsc via apt..."
            if sudo apt-get update -qq 2>/dev/null && sudo apt-get install -y runsc 2>/dev/null; then
                log_success "runsc installed via apt."                
                local runsc_path
                runsc_path=$(which runsc 2>/dev/null || echo "/usr/bin/runsc")
                configure_docker_runsc "$runsc_path"
                return 0
            fi
            attempt=$((attempt + 1))
            sleep 2
        done
        log_warning "apt installation failed after $max_retries attempts. Trying manual download..."
    fi

    # Fallback: manual download (with fixed URL)
    local arch
    arch=$(uname -m)
    case "$arch" in
        x86_64)  arch="amd64" ;;
        aarch64) arch="arm64" ;;
        *)       log_error "Unsupported architecture: $arch"; return 1 ;;
    esac

    local RUNSC_URL="https://storage.googleapis.com/gvisor/releases/release/latest/linux_${arch}/runsc"
    log_info "Downloading runsc from $RUNSC_URL..."

    if ! curl -fsSL -o /tmp/runsc "$RUNSC_URL"; then
        log_error "Failed to download runsc. Please install manually:"
        log_info "  curl -fsSL $RUNSC_URL -o /usr/local/bin/runsc"
        log_info "  chmod +x /usr/local/bin/runsc"
        return 1
    fi

    sudo mv /tmp/runsc /usr/local/bin/runsc
    sudo chmod +x /usr/local/bin/runsc

    configure_docker_runsc "/usr/local/bin/runsc"
}


# ----------------------------------------------------------------------
# configure_docker_runsc - Configures Docker to use the runsc runtime
# ----------------------------------------------------------------------
configure_docker_runsc() {
    local runsc_path="$1"
    local DOCKER_CONFIG="/etc/docker/daemon.json"

    # Create daemon.json if it doesn't exist
    if [[ ! -f "$DOCKER_CONFIG" ]]; then
        echo '{}' | sudo tee "$DOCKER_CONFIG" > /dev/null
    fi

    # Add runsc runtime using jq if available
    if command -v jq &>/dev/null; then
        sudo jq --arg path "$runsc_path" \
            '.runtimes += {"runsc": {"path": $path}}' \
            "$DOCKER_CONFIG" | sudo tee "$DOCKER_CONFIG.tmp" > /dev/null
        sudo mv "$DOCKER_CONFIG.tmp" "$DOCKER_CONFIG"
    else
        # Fallback: use sed to inject the runtime
        if ! grep -q '"runsc"' "$DOCKER_CONFIG"; then
            sudo sed -i.bak 's/}$/,"runtimes":{"runsc":{"path":"'"$runsc_path"'"}}}/' "$DOCKER_CONFIG"
        fi
    fi

    log_success "Docker daemon.json updated with runsc runtime."

    # Restart Docker - handle WSL properly
    log_info "Restarting Docker daemon..."
    if sudo systemctl restart docker 2>/dev/null; then
        sleep 5
    elif sudo service docker restart 2>/dev/null; then
        sleep 5
    else
        log_warning "Could not restart Docker automatically."
        log_info "Please restart Docker manually: sudo systemctl restart docker"
        if [[ "$AUTO" == true ]]; then
            # No one is there to press Enter: stop here with the next step.
            log_error "Auto mode: restart Docker, then re-run the same command."
            return 1
        else
            read -rp "Press Enter after Docker has been restarted..." -n1
            echo ""
        fi
    fi

    # Multiple verification attempts with retries
    local max_attempts=5
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        # Use DOCKER_CMD here to avoid permission issues if the user's shell hasn't updated its groups yet
        if grep -q runsc < <("${DOCKER_CMD[@]}" info --format '{{json .Runtimes}}' 2>/dev/null); then
            log_success "gVisor (runsc) is now registered as a Docker runtime."
            if "${DOCKER_CMD[@]}" run --rm --runtime=runsc hello-world &>/dev/null; then
                log_success "Test succeeded."
            else
                log_warning "Test failed, but runtime is registered."
            fi
            return 0
        fi
        attempt=$((attempt + 1))
        log_info "Waiting for Docker to register runsc... (attempt $attempt/$max_attempts)"
        sleep 3
    done

    log_error "runsc runtime not registered after $max_attempts attempts."
    log_info "Please check manually:"
    log_info "  ${DOCKER_CMD[*]} info --format '{{json .Runtimes}}'"
    log_info "  cat $DOCKER_CONFIG"
    return 1
}

# =============================================================================
# Install uv (fast Python package installer)
# =============================================================================
install_uv() {
    if command -v uv &>/dev/null; then
        log_success "uv already installed"
        return 0
    fi
    log_step "Installing uv (fast Python package installer)..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    # Ensure uv is in PATH for the current session (default install location is ~/.local/bin)
    export PATH="$HOME/.local/bin:$PATH"
    # Also add to .bashrc for future sessions
    if ! grep -qF "export PATH=\"\$HOME/.local/bin:\$PATH\"" ~/.bashrc 2>/dev/null; then
        echo "export PATH=\"\$HOME/.local/bin:\$PATH\"" >> ~/.bashrc
    fi
    # Verify installation
    if command -v uv &>/dev/null; then
        log_success "uv installed successfully"
        return 0
    else
        log_error "uv installation failed. Falling back to pip."
        return 1
    fi
}

# =============================================================================
# PHASE 1: Development Environment (with Python virtual environment)
# =============================================================================

setup_dev_environment() {
    local os
    os=$(detect_os)

    log_step "Setting up development environment..."

    # ============================================================
    # Python virtual environment setup – MANDATORY
    # ============================================================

    # Check if venv and ensurepip are available
    if ! python3 -c "import venv; import ensurepip" &>/dev/null; then
        log_error "python3-venv or ensurepip not fully installed. Please install:"
        log_info "  Ubuntu/Debian: sudo apt install python3.12-venv"
        log_info "  macOS: brew install python3"
        exit 1
    fi

    # Create virtual environment if it doesn't exist OR if FORCE is true
    if [[ ! -d "$VENV_DIR" ]] || [[ "$FORCE" == true ]]; then
        log_step "Creating Python virtual environment at $VENV_DIR..."
        python3 -m venv "$VENV_DIR"
        log_success "Virtual environment created"
    else
        log_info "Virtual environment already exists at $VENV_DIR (use --force to recreate)"
    fi

    # ============================================================
    # ACTIVATE VIRTUAL ENVIRONMENT – MANDATORY
    # ============================================================
    if [ ! -f "$VENV_DIR/bin/activate" ]; then
        log_error "Virtual environment activation file not found at $VENV_DIR/bin/activate"
        exit 1
    fi

    # shellcheck source=/dev/null
    source "$VENV_DIR/bin/activate"
    log_success "Virtual environment activated"

    # Verify venv is active
    if [ -z "${VIRTUAL_ENV:-}" ]; then
        log_error "Virtual environment not active. Please activate it manually: source $VENV_DIR/bin/activate"
        exit 1
    fi
    log_success "Virtual environment active at $VIRTUAL_ENV"

    # Upgrade pip inside the venv
    log_step "Upgrading pip in virtual environment..."
    pip install --upgrade pip
    log_success "pip upgraded"

    # ============================================================
    # Install qrcode for WireGuard QR code generation
    # ============================================================
    log_step "Installing qrcode for WireGuard QR generation..."
    pip install qrcode
    log_success "qrcode installed"

    # ============================================================
    # Make all scripts executable
    # ============================================================
    log_step "Making scripts executable..."
    chmod +x "$PROJECT_ROOT"/scripts/*.sh 2>/dev/null || true
    chmod +x "$PROJECT_ROOT"/scripts/lib/*.sh 2>/dev/null || true
    log_success "Scripts made executable"

    # Install uv only if USE_UV is true
    if [[ "$USE_UV" == "true" ]]; then
        if ! install_uv; then
            log_warning "uv installation failed; falling back to pip."
            USE_UV=false
            export USE_UV
        fi
    else
        log_info "USE_UV=false, skipping uv installation and using pip."
    fi

    # Install gVisor (runsc) now because it's needed for Odoo container
    install_gvisor || log_warning "gVisor installation failed; containers may fail to start."

    # =========================================================================
    # gVisor verification – skip on WSL2 using PLATFORM variable
    # =========================================================================
    if [ "$PLATFORM" = "wsl" ]; then
        log_info "WSL2 detected – skipping gVisor verification (using default runc runtime)."
    elif [ "$OS" == "macos" ]; then
        log_info "macOS detected – skipping gVisor verification."
    else
        # Use DOCKER_CMD to ensure permission bypass works if the shell hasn't refreshed
        if grep -q runsc < <("${DOCKER_CMD[@]}" info --format '{{json .Runtimes}}' 2>/dev/null); then
            log_success "Docker runtime 'runsc' is available."
        else
            log_error "Docker runtime 'runsc' is NOT available. Please check /etc/docker/daemon.json"
            exit 1
        fi
    fi

    # Define requirement files
    local base_req="$PROJECT_ROOT/requirements/requirements-base.txt"
    local dev_req="$PROJECT_ROOT/requirements/requirements-dev.txt"
    local finetune_req="$PROJECT_ROOT/requirements/requirements-finetune.txt"

    # Determine which requirements file to use for base
    local req_file="$dev_req"
    if [[ -f "$base_req" ]]; then
        req_file="$base_req"
    fi

    # Install base Python dependencies inside virtual environment
    if [[ -f "$req_file" ]]; then
        log_step "Installing base Python development dependencies from $(basename "$req_file")..."
        if [[ "$USE_UV" != false ]] && command -v uv &>/dev/null; then
            if ! uv pip install --verbose --index-url https://pypi.org/simple/ -r "$req_file"; then
                log_error "uv installation failed. Falling back to pip."
                pip install --verbose -r "$req_file" || {
                    log_error "Python base dependency installation failed."
                    exit 1
                }
            fi
        else
            pip install --verbose -r "$req_file" || {
                log_error "Python base dependency installation failed."
                exit 1
            }
        fi
    else
        log_warning "No base requirements file found – skipping."
    fi

    # Install fine-tuning dependencies if requested
    if [[ "$WITH_FINETUNE" == true ]]; then
        if [[ -f "$finetune_req" ]]; then
            log_step "Installing fine-tuning packages (torch, unsloth, axolotl) from $(basename "$finetune_req")..."
            if [[ "$USE_UV" != false ]] && command -v uv &>/dev/null; then
                if ! uv pip install --verbose --index-url https://pypi.org/simple/ -r "$finetune_req"; then
                    log_error "uv fine-tune installation failed. Falling back to pip."
                    pip install --verbose -r "$finetune_req" || {
                        log_error "Fine-tune dependency installation failed."
                        exit 1
                    }
                fi
            else
                pip install --verbose -r "$finetune_req" || {
                    log_error "Fine-tune dependency installation failed."
                    exit 1
                }
            fi
        else
            log_warning "requirements-finetune.txt not found – fine-tuning packages skipped."
        fi
    else
        log_info "Skipping fine-tuning packages (use --with-finetune or answer 'y' in interactive mode)."
    fi

    # Install RAPIDS cuVS if requested (handled in phase-env.sh, but we also handle here for completeness)
    # The main installation is done in phase-env.sh, but we pass the flag through.
    # phase-env.sh will handle the actual installation.
    if [[ "$WITH_CUVS" == true ]]; then
        log_info "RAPIDS cuVS installation will be handled in Phase 1 (phase-env.sh)."
    fi

    # NOTE: apt-mark hold python3-jwt removed – virtual environment provides isolation
    # NOTE: Odoo module installation has been moved to Phase 2/4.

    # ============================================================
    # Verify venv is still active
    # ============================================================
    if [ -z "${VIRTUAL_ENV:-}" ]; then
        log_error "Virtual environment was deactivated. Please re-activate it."
        exit 1
    fi

}

# =============================================================================
# MAIN SCRIPT
# =============================================================================

# Parse arguments
while [[ $# -gt 0 ]]; do
    case "$1" in
        --interactive) INTERACTIVE=true; shift ;;
        --force) FORCE=true; shift ;;
        --upgrade) UPGRADE=true; shift ;;
        --skip-installed) SKIP_INSTALLED=true; shift ;;
        --auto) AUTO=true; shift ;;
        --production) ENVIRONMENT="production"; ENVIRONMENT_GIVEN=true; shift ;;
        --development) ENVIRONMENT="development"; ENVIRONMENT_GIVEN=true; shift ;;
        --regenerate-secrets) REGENERATE_SECRETS=true; shift ;;
        --reset-data) RESET_DATA=true; shift ;;
        --with-finetune) WITH_FINETUNE=true; shift ;;
        --with-router)
            # The bridge module it installed is retired (ADR-039); routing is
            # the Coordinator's. Accepted so old commands still run.
            log_warning "--with-router no longer has any effect: the bridge module is retired."
            shift ;;
        --with-grove) WITH_GROVE=true; shift ;;
        --with-kai) WITH_KAI=true; shift ;;
        --with-cuvs) WITH_CUVS=true; shift ;;
        --with-dynamo) WITH_DYNAMO=true; shift ;;
        --per-user) PER_USER=true; shift ;;
        --validate-config) VALIDATE_CONFIG=true; shift ;;
        --platform)
            PLATFORM_OVERRIDE="$2"
            shift 2
            ;;
        --phases=*) PHASES_LIST="${1#--phases=}"; shift ;;
        --domain=*)
            DOMAIN="${1#--domain=}"
            shift
            ;;
        --hub-host=*)              export HUB_HOST="${1#*=}"; shift ;;
        --hub-host)                export HUB_HOST="$2"; shift 2 ;;
        --token-file=*)            export TOKEN_FILE="${1#*=}"; shift ;;
        --token-file)              export TOKEN_FILE="$2"; shift 2 ;;
        --token|--token=*)
            # The token is passed on as a file, never as an argument (#189).
            log_error "--token is no longer accepted: a secret on the command line can be read by every user in the process list (ps -ef)."
            log_error "Put the token in a file only you can read (chmod 600) and use --token-file=FILE, or --token-file=- to read it from standard input."
            exit 1 ;;
        --inference-capability=*)  export INFERENCE_CAPABILITY="${1#*=}"; shift ;;
        --inference-capability)    export INFERENCE_CAPABILITY="$2"; shift 2 ;;
        --help) show_help; exit 0 ;;
        -*)
            log_error "Unknown option: $1"
            show_help
            exit 1
            ;;
        *)
            if [ -z "$PROFILE" ]; then
                PROFILE="$1"
                shift
            else
                log_error "Extra argument: $1"
                show_help
                exit 1
            fi
            ;;
    esac
done

# --interactive asks questions and --auto must ask none: they can't be combined.
if [[ "$INTERACTIVE" == true && "$AUTO" == true ]]; then
    log_error "--interactive and --auto can't be used together."
    exit 1
fi
# Without a profile the person at the terminal is asked what to install.
if [[ -z "$PROFILE$PHASES_LIST" && "$AUTO" != true && "$VALIDATE_CONFIG" != true && -t 0 ]]; then
    INTERACTIVE=true
fi

if [[ "$REGENERATE_SECRETS" == "true" && "$FORCE" != "true" ]]; then
    log_warning "--regenerate-secrets requires --force to take effect."
    log_warning "Automatically enabling --force."
    FORCE=true
fi

export ENVIRONMENT REGENERATE_SECRETS RESET_DATA WITH_FINETUNE WITH_GROVE \
       WITH_KAI WITH_ROUTER WITH_CUVS DOMAIN VENV_DIR PER_USER \
       HUB_HOST TOKEN_FILE INFERENCE_CAPABILITY SUB_HUB_MODE

# Set PLATFORM for phase scripts (override if --platform given)
if [[ -n "$PLATFORM_OVERRIDE" ]]; then
    PLATFORM="$PLATFORM_OVERRIDE"
else
    PLATFORM="$(detect_platform)"
fi
export PLATFORM

# -----------------------------------------------------------------------------
# Check the command line before anything on this computer is changed
# -----------------------------------------------------------------------------
check_options() {
    case "$PROFILE" in
        "")
            if [[ -z "$PHASES_LIST" && "$INTERACTIVE" != true && "$VALIDATE_CONFIG" != true ]]; then
                log_error "No profile or --phases specified. Use --interactive or provide a profile."
                show_help
                exit 1
            fi
            ;;
        dev | hub | coordinator | sub-hub | deploy | k8s | monitoring | modules | all) ;;
        node | spoke) # spoke is the old name for a GPU-worker NODE
            if [[ -z "${HUB_HOST:-}" || -z "${TOKEN_FILE:-}" ]]; then
                log_error "The '$PROFILE' profile requires --hub-host and --token-file."
                log_info "Example: ./nettrades-setup.sh node --hub-host=192.168.1.10 --token-file=token.txt"
                exit 1
            fi
            ;;
        *)
            log_error "Unknown profile: $PROFILE"
            show_help
            exit 1
            ;;
    esac

    if [[ -n "$DOMAIN" ]] && ! is_valid_domain_or_ip "$DOMAIN"; then
        log_error "--domain: '$DOMAIN' is not a domain name or an IP address."
        exit 1
    fi

    local phase
    local -a requested=()
    # The added comma keeps an empty last item, so "0," is refused too.
    [[ -z "$PHASES_LIST" ]] || IFS=',' read -ra requested <<< "$PHASES_LIST,"
    for phase in "${requested[@]}"; do
        if [[ ! "$phase" =~ ^[0-6]$ ]]; then
            log_error "Invalid phase: $phase (--phases takes numbers from 0 to 6, separated by commas)"
            exit 1
        fi
    done
}

# -----------------------------------------------------------------------------
# --validate-config: read the configuration, change nothing
# -----------------------------------------------------------------------------
validate_configuration() {
    log_header "Validating Configuration"
    
    # Check .env file exists and has required variables
    if [[ -f "$PROJECT_ROOT/deploy/docker/.env" ]]; then
        log_success ".env file found"
        # Check for critical variables
        # shellcheck source=/dev/null
        source <(tr -d '\r' < "$PROJECT_ROOT/deploy/docker/.env")
        if [[ -z "${DOMAIN:-}" ]] || [[ "$DOMAIN" == "changeit" ]]; then
            log_error "DOMAIN is not properly configured in .env"
            exit 1
        fi
        if ! validate_domain "$DOMAIN"; then
            log_error "DOMAIN '$DOMAIN' is invalid. Must be a valid domain name."
            exit 1
        fi
        log_success "DOMAIN validation passed: $DOMAIN"
    else
        log_error ".env file not found at $PROJECT_ROOT/deploy/docker/.env"
        exit 1
    fi
    
    # Check phase markers for consistency
    for phase in 0 1 2 3 4 5; do
        if phase_completed $phase; then
            log_info "Phase $phase already completed"
        fi
    done
    
    log_success "Configuration validation passed"
    exit 0
}

# -----------------------------------------------------------------------------
# Environment preparation
# -----------------------------------------------------------------------------
prepare_environment() {
    local os
    os=$(detect_os)
    log_info "Detected OS: $os"
    log_info "Environment: $ENVIRONMENT"
    log_info "Platform: $PLATFORM"

    if [[ "$os" == "windows" ]]; then
        if [[ "$(detect_wsl)" == "false" ]]; then
            log_error "Windows detected but NOT inside WSL2."
            cat << EOF
${YELLOW}To enable WSL2:${NC}
  1. Open PowerShell as Administrator and run:
       dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart
       dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
       wsl --set-default-version 2
  2. Restart your computer.
  3. Install a Linux distribution from Microsoft Store (e.g., Ubuntu 22.04).
  4. Launch the WSL distribution and re-run this script from inside it.

${GREEN}For the best experience, we recommend running this script inside a WSL terminal.${NC}
EOF
            exit 1
        else
            log_success "Running inside WSL2."

            # Check for Docker Desktop integration
            if ! command -v docker &>/dev/null; then
                log_warning "Docker not found in WSL2."
                log_info "Please install Docker Desktop with WSL2 backend enabled."
                log_info "See: https://docs.docker.com/desktop/wsl/"
                if [[ "$AUTO" != true ]]; then
                    read -rp "Continue anyway? (y/N): " cont
                    [[ ! "$cont" =~ ^[Yy]$ ]] && exit 1
                fi
            else
                log_success "Docker found in WSL2."
            fi
        fi
    elif [[ "$os" == "macos" ]]; then
        log_success "Running on macOS."
        # Check if Homebrew is installed
        if ! command -v brew &>/dev/null; then
            log_warning "Homebrew not found. Installing Homebrew..."
            /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
            # Add Homebrew to PATH for this session
            echo "eval \"\$(/opt/homebrew/bin/brew shellenv)\"" >> ~/.zshrc
            eval "$(/opt/homebrew/bin/brew shellenv)"
        fi
        if ! command -v docker &>/dev/null; then
            log_warning "Docker not found. Please install Docker Desktop for macOS."
            log_info "See: https://docs.docker.com/desktop/mac/install/"
            if [[ "$AUTO" != true ]]; then
                read -rp "Continue anyway? (y/N): " cont
                [[ ! "$cont" =~ ^[Yy]$ ]] && exit 1
            fi
        fi
    elif [[ "$os" == "linux" ]]; then
        log_success "Running on native Linux."
    else
        log_error "Unsupported OS: $os"
        exit 1
    fi

    # Run global dependency checks
    check_dependencies
}

# -----------------------------------------------------------------------------
# Global Dependency Check
# -----------------------------------------------------------------------------
check_dependencies() {
    local os
    os=$(detect_os)
    local missing=()

    if [[ "$os" == "linux" ]]; then
        # command:package. ssh-keygen (openssh-client) is needed by Phase 0,
        # which makes or checks the SSH key before key-only sign-in.
        local pair cmd
        for pair in curl:curl wget:wget git:git jq:jq ssh-keygen:openssh-client; do
            cmd="${pair%%:*}"
            if ! command -v "$cmd" &>/dev/null; then
                missing+=("${pair#*:}")
            fi
        done
        if [[ ${#missing[@]} -gt 0 ]]; then
            # Installed without a question: the phases install much more
            # (Docker, Node.js, ...), and none of them works without these.
            log_info "Installing the tools this script needs: ${missing[*]}"
            if ! command -v apt-get &>/dev/null; then
                log_error "This computer has no apt-get. Install them yourself, then run the same command again: ${missing[*]}"
                exit 1
            fi
            sudo apt-get update -qq || true
            if ! sudo apt-get install -y "${missing[@]}"; then
                log_error "They could not be installed (see the messages above). Install them, then run the same command again:"
                log_error "  sudo apt-get install -y ${missing[*]}"
                exit 1
            fi
        fi
    fi

    # Python 3.10+ – attempt to install if missing
    if ! command -v python3 &>/dev/null; then
        log_error "Python3 not found. Please install Python 3.10 or higher."
        if [[ "$os" == "macos" ]]; then
            if command -v brew &>/dev/null; then
                log_info "Installing Python 3.12 via Homebrew..."
                brew install python@3.12
                export PATH="/usr/local/opt/python@3.12/bin:$PATH"
            else
                log_error "Homebrew not found. Please install Python 3.12 manually."
                exit 1
            fi
        else
            exit 1
        fi
    fi
    local py_version
    py_version=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
    if [[ "$(printf '%s\n' "3.10" "$py_version" | sort -V | head -n1)" != "3.10" ]]; then
        log_error "Python version $py_version detected. Need 3.10+."
        if [[ "$os" == "macos" ]]; then
            if command -v brew &>/dev/null; then
                log_info "Installing Python 3.12 via Homebrew..."
                brew install python@3.12
                export PATH="/usr/local/opt/python@3.12/bin:$PATH"
                # Re-check
                py_version=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
                if [[ "$(printf '%s\n' "3.10" "$py_version" | sort -V | head -n1)" != "3.10" ]]; then
                    log_error "Python version $py_version still detected after installation. Please install Python 3.12 manually."
                    exit 1
                fi
            else
                log_error "Homebrew not found. Please install Python 3.12 manually."
                exit 1
            fi
        else
            exit 1
        fi
    fi
    log_success "Python $py_version detected."

    # pip – try apt first (Ubuntu/Debian), then fallback to ensurepip
    if ! command -v pip3 &>/dev/null; then
        log_warning "pip3 not found. Attempting to install..."
        # Try apt first (Ubuntu/Debian)
        if command -v apt &>/dev/null; then
            sudo apt update -qq 2>/dev/null || true
            sudo apt install -y python3-pip 2>/dev/null || {
                log_error "Failed to install pip via apt. Please install manually."
                exit 1
            }
        # Fallback to ensurepip
        else
            python3 -m ensurepip --upgrade 2>/dev/null || {
                log_error "Failed to install pip. Please install manually."
                log_info "On Ubuntu/Debian: sudo apt install python3-pip"
                log_info "On macOS: brew install python3"
                exit 1
            }
        fi
        log_success "pip3 installed"
    else
        log_success "pip3 already installed"
    fi

    # Install build dependencies for Python packages (psycopg2, etc.)
    if [[ "$os" == "linux" ]] && command -v apt &>/dev/null; then
        log_step "Installing build dependencies (build-essential, python3-dev, libpq-dev)..."
        sudo apt update -qq 2>/dev/null || true
        sudo apt install -y build-essential python3-dev libpq-dev 2>/dev/null || {
            log_warning "Failed to install some build dependencies. Continuing anyway."
        }
    elif [[ "$os" == "macos" ]] && command -v brew &>/dev/null; then
        log_step "Installing build dependencies (postgresql) via Homebrew..."
        brew install postgresql 2>/dev/null || {
            log_warning "Failed to install postgresql via Homebrew. Continuing anyway."
        }
    fi
}

# =============================================================================
# For the NETTRADES Networking Service
# =============================================================================

# Part of the code for the NETTRADES Networking Service, a Go-based Windows service using the official 
# Go extended standard library golang.org/x/sys/windows/svc for NETTRADES WSL Port Forwarding
# Launcher's NSIS installer registers the service during installation. The deployment scripts call 
# phase-windows-service.sh

# The problem it solves:
# WSL2 is running in NAT mode. The WSL distro has a different IP address on a private virtual 
# subnet that only the Windows host can route to. The Windows host's vEthernet (WSL) adapter 
# is the only thing that can reach WSL. Other machines cannot reach it — that is why ping works. 
# (Other machines can reach the Windows host via ICMP at the Ethernet layer, but the TCP 
# connection to WSL from the other machines is impossible.
# Also after WSL restarts (e.g., after wsl --shutdown) it changes the WSL IP

# Windows 10 does not support mirrored networking
# networkingMode=mirrored — the single-line fix that makes WSL2 share the Windows 
# host's IP — is only available on Windows 11 22H2 and later. 
# It does not exist on Windows 10.  On Windows 10, WSL2 is locked into NAT mode.

# -----------------------------------------------------------------------------
# The command line is checked here. Everything below may change this computer.
# -----------------------------------------------------------------------------
check_options
if [[ "$VALIDATE_CONFIG" == true ]]; then
    validate_configuration
fi

# -----------------------------------------------------------------------------
# The questions. After the last one the installation needs nobody any more.
# -----------------------------------------------------------------------------
if [[ "$INTERACTIVE" == true && "$AUTO" != true ]]; then
    run_interactive
    check_options # the answers, like options
fi

# Determine phases
if [[ -n "$PHASES_LIST" ]]; then
    IFS=',' read -ra PHASES <<< "$PHASES_LIST"
elif [[ -n "$PROFILE" ]]; then
    case "$PROFILE" in
        dev)       PHASES=(1) ;;
        hub)       PHASES=(0 1 2 4 5 6) ;;
        coordinator|sub-hub) PHASES=(0 1 2 4 5 6); export SUB_HUB_MODE=true ;;
        node|spoke) PHASES=(2) ;;  # phase-deploy dispatches to install-spoke.sh
        deploy)    PHASES=(0 1 2) ;;
        k8s)       PHASES=(0 1 3) ;;
        monitoring) PHASES=(5) ;;
        modules)   PHASES=(4) ;;
        all)       PHASES=(0 1 2 4 5 6) ;;
        *)
            log_error "Unknown profile: $PROFILE"
            show_help
            exit 1
            ;;
    esac

else
    log_error "No phases defined."
    exit 1
fi

# Phase 2 installs what the profile says (phase-deploy.sh).
case "$PROFILE" in
    "") ;; # --phases without a profile
    node|spoke) export DETECTION_MODE=spoke ;;
    *) export DETECTION_MODE=hub ;;
esac

ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"

# --reset-data: Phase 2 deletes the data. Afterwards every phase has to run
# again, so it brings --force.
if [[ "$RESET_DATA" == true ]]; then
    if [[ "$PROFILE" == node || "$PROFILE" == spoke || " ${PHASES[*]} " != *" 2 "* ]]; then
        log_error "--reset-data deletes the data of a Coordinator: use it with coordinator, all or deploy."
        exit 1
    fi
    if ! nettrades_confirm_reset_data "$ENV_FILE"; then
        log_info "Nothing was changed."
        exit 1
    fi
    FORCE=true
    # Phase 2 doesn't ask again.
    export RESET_DATA_CONFIRMED=true
fi

# --force on an installation in production mode: one question for all phases.
if [[ "$FORCE" == true && "$RESET_DATA" != true ]]; then
    confirm_force_production "the installation"
fi
export FORCE_CONFIRMED=true

# The web address belongs to the services, which Phases 2 and 3 install. The
# first installation writes it into .env with everything else (phase-env.sh).
# Later, --domain changes it there.
if [[ "$PROFILE" != node && "$PROFILE" != spoke && " ${PHASES[*]} " == *" "[23]" "* ]]; then
    DOMAIN_GIVEN="$DOMAIN"
    nettrades_web_address "$ENV_FILE" || exit 1
    if [[ -n "$DOMAIN_GIVEN" && -f "$ENV_FILE" && "$DOMAIN" != "$(env_get DOMAIN "$ENV_FILE")" ]]; then
        safe_sed_replace "$ENV_FILE" DOMAIN "$DOMAIN"
        safe_sed_replace "$ENV_FILE" ADMIN_EMAIL "$ADMIN_EMAIL"
        log_info "The web address is now $DOMAIN. Services that run already take it over with:"
        log_info "  cd deploy/docker && docker compose up -d"
    fi
fi

if [[ "$INTERACTIVE" == true && "$AUTO" != true ]]; then
    ask_to_start
fi
keep_sudo

prepare_machine

# Register the Windows service (if on WSL)
if [[ "$PLATFORM" == "wsl" ]] && [[ -f "$SCRIPT_DIR/phase-windows-service.sh" ]]; then
    log_header "Registering Windows networking service"
    if bash "$SCRIPT_DIR/phase-windows-service.sh"; then
        log_success "NETTRADES Networking Service registered"
    else
        log_warning "Windows service registration failed"
        log_info "Run manually: ./scripts/phase-windows-service.sh"
    fi
fi


# =============================================================================
# Main execution
# =============================================================================

# Prepare environment (OS/WSL checks and dependencies)
prepare_environment

export PROJECT_ROOT FORCE UPGRADE SKIP_INSTALLED AUTO

log_header "NETTRADES.AI – Unified Setup"
log_info "Profile: ${PROFILE:-custom}"
log_info "Environment: $ENVIRONMENT"
log_info "Domain: ${DOMAIN:-none}"
log_info "Phases: ${PHASES[*]}"
log_info "Force: $FORCE"
log_info "Upgrade: $UPGRADE"
log_info "Auto: $AUTO"
log_info "With Fine-tuning: $WITH_FINETUNE"
log_info "With RAPIDS cuVS: $WITH_CUVS"
log_info "Virtual Environment: $VENV_DIR"
log_info "Platform: $PLATFORM"
echo ""

# -----------------------------------------------------------------------------
# run_phase SCRIPT: start a phase script, with the rights to use Docker
# -----------------------------------------------------------------------------
# Phase 0 installs Docker and adds the person to the docker group. Linux gives
# a group to new sessions only, so in this terminal `docker` would answer
# "permission denied" and the first installation on a new computer would stop
# here, until the person signs in again (in WSL: until it is restarted).
#
# `sg docker -c COMMAND` starts a command with the group, without a password,
# for people who are in it. It also makes docker the main group, so every new
# file would belong to it; the second `sg` puts the person's own group back,
# and docker stays as an extra one. Settings (FORCE, AUTO, ...) are exported
# above and go with it.
run_phase() {
    local script="$1" me main
    me="$(id -un)"
    main="$(id -gn)"
    if [[ "$OS" == "linux" && $EUID -ne 0 ]] && command -v sg &>/dev/null \
            && ! docker info &>/dev/null \
            && ! grep -qw docker <<< "$(id -nG)" \
            && grep -qw docker <<< "$(id -nG "$me" 2>/dev/null)"; then
        log_info "Using the docker group that this terminal gets at the next sign-in."
        # %q: the path can have spaces.
        sg docker -c "exec sg $(printf '%q' "$main") -c $(printf '%q' "exec bash $(printf '%q' "$script")")"
    else
        bash "$script"
    fi
}

# -----------------------------------------------------------------------------
# Run phases in sequence
# -----------------------------------------------------------------------------
for phase in "${PHASES[@]}"; do
    case $phase in
        0)
            log_header "Phase 0 — System Preparation & Hardening"
            run_phase "$SCRIPT_DIR/phase-system.sh"
            ;;
        1)
            log_header "Phase 1 — Development Environment"
            if phase_completed 1 && [[ "$FORCE" != true ]]; then
                log_warning "Phase 1 already completed. Use --force to re-run."
            else
                if ! setup_dev_environment; then
                    log_error "Phase 1 failed. Not marking as complete."
                    exit 1
                fi
                mark_phase_complete 1
            fi
            ;;
        2)
            log_header "Phase 2 — Single-VM Deployment"
            # Ensure VENV_DIR is available for phase-deploy.sh
            export VENV_DIR
            # Pass optional component flags to phase-deploy.sh
            export WITH_GROVE WITH_KAI WITH_FINETUNE WITH_ROUTER WITH_CUVS WITH_DYNAMO DOMAIN
            run_phase "$SCRIPT_DIR/phase-deploy.sh"
            ;;
        3)
            log_header "Phase 3 — Kubernetes Scaling"
            export VENV_DIR
            export WITH_GROVE WITH_KAI WITH_FINETUNE WITH_CUVS
            run_phase "$SCRIPT_DIR/phase-k8s.sh"
            ;;
        4)
            log_header "Phase 4 — Module Installation"
            export VENV_DIR
            export WITH_ROUTER DOMAIN
            run_phase "$SCRIPT_DIR/phase-modules.sh"
            ;;
        5)
            log_header "Phase 5 — Monitoring Setup"
            export VENV_DIR
            run_phase "$SCRIPT_DIR/phase-monitoring.sh"
            ;;
        6)
            log_header "Phase 6 — Inference Backend Deployment"
            run_phase "$SCRIPT_DIR/phase-inference.sh"
            ;;
        *)
            log_error "Invalid phase: $phase"
            exit 1
            ;;
    esac
done


# -----------------------------------------------------------------------------
# Post-setup: how to add a GPU worker to this Coordinator
# -----------------------------------------------------------------------------
# The install makes no enrolment token: a token lets one computer join, so
# it is made only when the operator adds a worker, and used once.
if [[ "${PHASES[*]}" =~ "2" ]]; then
    log_info "To add a GPU worker: run ./scripts/configure-hub-for-spokes.sh here, copy the"
    log_info "token file it writes to the worker, and run scripts/install-spoke.sh there."
fi

echo "To activate the Python virtual environment manually:"
echo "  source $VENV_DIR/bin/activate"