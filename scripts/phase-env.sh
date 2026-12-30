#!/bin/bash
# =============================================================================
# FILE: scripts/phase-env.sh
# =============================================================================
# PURPOSE:
#   Phase 1: writes deploy/docker/.env, the settings and secrets of the
#   Coordinator, from .env.example. Makes the Python environment (.venv) if it
#   isn't there yet.
#
#   Every password and key is generated. The only thing a person is asked is the
#   web address, and nettrades-setup.sh has asked that before it starts this
#   script (lib/web-address.sh).
#
#   An existing .env stays as it is. With --force --regenerate-secrets it is
#   written again: the web address is kept, everything else is new, and the old
#   file is copied to .env.backup.<date> first. Services that already run, and
#   the database, still have the old passwords then.
#
# USAGE:
#   ./phase-env.sh [--auto] [--force] [--regenerate-secrets]
#   Settings from the environment: DOMAIN, ADMIN_EMAIL, ENVIRONMENT,
#   NETTRADES_MODEL, WEB_BIND_IP, AUTO, FORCE, REGENERATE_SECRETS.
# =============================================================================

set -euo pipefail

# -----------------------------------------------------------------------------
# FIX: Set default for PER_USER to prevent "unbound variable" error
# -----------------------------------------------------------------------------
PER_USER="${PER_USER:-false}"
export PER_USER

# Set PROJECT_ROOT if not already set (for standalone execution)
if [ -z "${PROJECT_ROOT:-}" ]; then
    PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    export PROJECT_ROOT
fi

# -----------------------------------------------------------------------------
# Source shared libraries
# -----------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/lib/colors.sh"
source "$SCRIPT_DIR/lib/logging.sh"
source "$SCRIPT_DIR/lib/common.sh"
# shellcheck source=lib/web-address.sh
source "$SCRIPT_DIR/lib/web-address.sh"

# The settings of an .env that is about to be replaced, such as ENVIRONMENT and
# WEB_BIND_IP, stand in the new one too.
if [[ -f "$PROJECT_ROOT/deploy/docker/.env" ]]; then
    # shellcheck source=lib/installation-data.sh
    source "$SCRIPT_DIR/lib/installation-data.sh"
    nettrades_load_env "$PROJECT_ROOT/deploy/docker/.env"
fi

# -----------------------------------------------------------------------------
# Determine .env location based on PER_USER
# -----------------------------------------------------------------------------
if [[ "$PER_USER" == true ]]; then
    ENV_FILE="$HOME/.nettrades/deploy/docker/.env"
    mkdir -p "$(dirname "$ENV_FILE")"
else
    ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"
fi

# -----------------------------------------------------------------------------
# Parse arguments
# -----------------------------------------------------------------------------
AUTO="${AUTO:-false}"
FORCE="${FORCE:-false}"
REGENERATE_SECRETS="${REGENERATE_SECRETS:-false}"
export FORCE

# -----------------------------------------------------------------------------
# Production Safety Check
# -----------------------------------------------------------------------------
confirm_force_production "1"

# -----------------------------------------------------------------------------
# Phase marker
# -----------------------------------------------------------------------------
# Skip only when the secrets are already written: nettrades-setup.sh marks
# phase 1 done after the development environment, which doesn't write .env,
# so the marker alone doesn't mean .env exists.
if phase_completed 1 && [[ -f "$PROJECT_ROOT/deploy/docker/.env" ]]; then
    log_warning "Phase 1 already completed. Use --force to re-run."
    exit 0
fi

# -----------------------------------------------------------------------------
# Set up paths
# -----------------------------------------------------------------------------
ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"
ENV_EXAMPLE="$PROJECT_ROOT/deploy/docker/.env.example"
VENV_DIR="${VENV_DIR:-$PROJECT_ROOT/.venv}"
export VENV_DIR

# -----------------------------------------------------------------------------
# Auto-repair: strip trailing "\n" artefacts from .env.example
# -----------------------------------------------------------------------------
# A previous generation of .env.example ended with a literal two-character
# sequence `\` `n` on its own line (an artefact of an editor or sed that
# mis-handled a heredoc). When .env is sourced by bash, that line is parsed
# as the command `n`, producing:
#     /path/.env: line 416: n: command not found
# and, worse, causing some deployments to fail later because the sourced
# environment is incomplete.
#
# We repair the template in place before copying it to .env. The repair is
# idempotent: on a clean file it is a no-op. On a corrupted file it removes
# every line whose only content is the two characters \ and n, then ensures
# the file ends with exactly one newline.
if [[ -f "$ENV_EXAMPLE" ]]; then
    python3 - "$ENV_EXAMPLE" <<'PYEOF'
import sys
path = sys.argv[1]
with open(path) as f:
    text = f.read()

# Split into lines while keeping the newline terminators.
lines = text.splitlines(keepends=True)
# Drop any line whose stripped content is exactly the two chars \ and n.
cleaned = [ln for ln in lines if ln.strip() != r'\n']
out = "".join(cleaned)

# Guarantee exactly one trailing newline. `rstrip` + explicit append is
# safe even when the file was empty.
out = out.rstrip('\n') + '\n' if out else out

if out != text:
    with open(path, 'w') as f:
        f.write(out)
    print(f"[phase-env] repaired trailing \\n artefacts in {path}")
else:
    print(f"[phase-env] {path} is clean (no repair needed)")
PYEOF
fi

# =============================================================================
# VIRTUAL ENVIRONMENT IS MANDATORY – create it if missing
# =============================================================================
if [[ ! -d "$VENV_DIR" ]]; then
    log_info "Virtual environment not found at $VENV_DIR – creating it..."
    if ! python3 -c "import venv" 2>/dev/null; then
        log_error "python3-venv not installed. Please install it:"
        log_info "  Ubuntu/Debian: sudo apt install python3-venv"
        log_info "  macOS: brew install python3"
        exit 1
    fi
    python3 -m venv "$VENV_DIR"
    log_success "Virtual environment created at $VENV_DIR"
fi

# Activate venv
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

# -----------------------------------------------------------------------------
# Check if .env already exists
# -----------------------------------------------------------------------------
if [[ -f "$ENV_FILE" ]]; then
    log_warning ".env already exists at $ENV_FILE"

    # If --force is NOT used, exit safely (preserve existing secrets)
    if [[ "$FORCE" != true ]]; then
        log_info "To regenerate all secrets (which will break existing services), use --force and --regenerate-secrets."
        log_info "If you only need to update the password, edit the .env file manually."
        exit 0
    fi

    if [[ "$REGENERATE_SECRETS" != true ]]; then
        log_info "Use --regenerate-secrets to actually regenerate the secrets."
        log_info "Skipping regeneration."
        exit 0
    fi

    log_warning "You have requested to regenerate ALL secrets in .env."
    # If --auto is also used, regenerate silently (CI/CD)
    if [[ "$AUTO" == true ]]; then
        log_info "Auto mode with --force: regenerating secrets without confirmation."
    else
        # Interactive confirmation
        echo ""
        echo -e "${RED}WARNING: All secrets in .env are about to be generated again.${NC}"
        echo -e "${RED}Services that run now, and the database, keep the old ones and stop working together.${NC}"
        echo -e "${YELLOW}Go on? (type 'YES' to confirm)${NC}"
        read -r -p "> " final_confirm
        # Case-insensitive check
        if [[ "${final_confirm^^}" != "YES" ]]; then
            log_info "Aborted."
            exit 0
        fi
    fi

    BACKUP_ENV="${ENV_FILE}.backup.$(date +%Y%m%d_%H%M%S)"
    install -m 600 "$ENV_FILE" "$BACKUP_ENV"
    log_info "The current .env is kept as $BACKUP_ENV"
else
    log_info ".env not found – will create a new one."
fi

# The web address: given, or in the .env that is about to be replaced, or asked.
nettrades_web_address "$ENV_FILE" || exit 1

# -----------------------------------------------------------------------------
# Generate .env
# -----------------------------------------------------------------------------
log_step "Preparing .env file..."

# If .env exists as a directory (Docker Compose creates this when a
# bind-mount source file is missing), remove it so we can create the
# real file. This is the fix for the "cp: cannot create regular file
# '.../.env/.env.example': Permission denied" error.
if [[ -d "$ENV_FILE" ]]; then
    log_warning ".env exists as a directory (likely created by Docker Compose bind-mount). Removing it..."
    rm -rf "$ENV_FILE"
fi

# Written beside .env, and put in its place once it is complete: a person who
# cancels meanwhile has either no .env or a whole one, never half of one.
NEW_ENV="$ENV_FILE.new"

# Create from template if it exists
if [[ -f "$ENV_EXAMPLE" ]]; then
    # Readable by its owner only, before any secret goes in.
    install -m 600 "$ENV_EXAMPLE" "$NEW_ENV"
    log_success "Copied .env from template"
else
    log_error ".env.example not found at $ENV_EXAMPLE"
    exit 1
fi

# -----------------------------------------------------------------------------
# Generate secure secrets
# -----------------------------------------------------------------------------
log_step "Generating secure secrets..."

# =============================================================================
# Safe password generator (alphanumeric only, for compatibility)
# =============================================================================
generate_safe_password() {
    openssl rand -base64 24 | tr -d '+/=' | tr -d '\n' | cut -c1-24
}

generate_safe_api_key() {
    openssl rand -base64 48 | tr -d '+/=' | tr -d '\n' | cut -c1-48
}

# PostgreSQL's administrator account. Only services use it, so nobody has to
# choose or remember it.
POSTGRES_PASSWORD=$(generate_safe_password)

GRAFANA_PASSWORD=$(generate_safe_password)
PROMETHEUS_PASSWORD=$(generate_safe_password)
DYNAMO_API_KEY=$(generate_safe_api_key)   # NEW – replaces GPUStack

# NEW (2026-11): SESSION_SECRET signs the nettrades-ui admin session cookie.
# Auto-generated so no operator ever runs `openssl rand -base64 32` manually.
# Rotating this value invalidates all admin sessions; users simply re-login.
SESSION_SECRET=$(generate_session_secret)

# Generate LangGraph API key (strong, alphanumeric)
LANGGRAPH_API_KEY=$(generate_safe_api_key)

# -----------------------------------------------------------------------------
# Write secrets to .env using safe_sed_replace (handles special characters)
# -----------------------------------------------------------------------------
safe_sed_replace "$NEW_ENV" "POSTGRES_PASSWORD" "$POSTGRES_PASSWORD"
safe_sed_replace "$NEW_ENV" "GRAFANA_PASSWORD" "$GRAFANA_PASSWORD"
safe_sed_replace "$NEW_ENV" "PROMETHEUS_PASSWORD" "$PROMETHEUS_PASSWORD"

# The model to install, when the installer is told one (NETTRADES_MODEL, a
# download-model.sh key such as qwen3-0.6b; the staging workflow uses it).
# MODEL_FILE is that model's GGUF file name, so llama-cpp loads what
# phase-deploy.sh downloads. Without it, a new .env gets the best model of our
# catalogue for this computer, and a model that is in .env already stays (#618).
# The other services need about 6 GB of the memory, their images and data 60 GB
# of the disk, and speech recognition 2 GB of the graphics card.
for name in MODEL_NAME MODEL_FILE MODEL_SIZE_BYTES ASR_MODEL_FILE ASR_PROJECTOR_FILE; do
    # The .env that is about to be replaced (--regenerate-secrets).
    kept="$(sed -n "s/^$name=//p" "$ENV_FILE" 2>/dev/null | tail -1 | tr -d "'\"" || true)"
    if [[ -n "$kept" ]]; then safe_sed_replace "$NEW_ENV" "$name" "$kept"; fi
done
if [[ -z "${NETTRADES_MODEL:-}" ]] && grep -qE '^MODEL_NAME=[[:space:]]*$' "$NEW_ENV"; then
    if [[ "${INFERENCE_ENGINE:-}" == vllm ]]; then
        # The vLLM image for older cards (deploy-v100-vllm.sh) knows this one.
        NETTRADES_MODEL=deepseek-7b
    else
        # shellcheck source=lib/compose-gpu.sh
        source "$SCRIPT_DIR/lib/compose-gpu.sh"
        model_cards=""
        if nettrades_gpu_usable; then
            model_cards="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | paste -sd, -)"
        fi
        NETTRADES_MODEL="$(python3 "$SCRIPT_DIR/choose-model.py" --gpus "$model_cards" \
            --reserve-ram 6144 --reserve-gpu 2048 --reserve-disk 60000000000 | cut -d' ' -f1)"
    fi
fi
if [[ -n "${NETTRADES_MODEL:-}" ]]; then
    model_url="$(bash "$SCRIPT_DIR/download-model.sh" --model "$NETTRADES_MODEL" \
        --format gguf --print-sources 2>/dev/null | awk 'NR == 1 {print $1}')"
    if [[ "$model_url" != https://* ]]; then
        log_error "NETTRADES_MODEL=$NETTRADES_MODEL is not a model download-model.sh knows"
        exit 1
    fi
    safe_sed_replace "$NEW_ENV" "MODEL_NAME" "$NETTRADES_MODEL"
    safe_sed_replace "$NEW_ENV" "MODEL_FILE" "${model_url##*/}"
    model_bytes="$(python3 "$SCRIPT_DIR/choose-model.py" --size "$NETTRADES_MODEL")"
    if [[ -n "$model_bytes" ]]; then
        safe_sed_replace "$NEW_ENV" "MODEL_SIZE_BYTES" "$model_bytes"
    fi
    log_info "Model: $NETTRADES_MODEL (${model_url##*/})"
fi
# The one address of this computer for the web address, when it is told one.
if [[ -n "${WEB_BIND_IP:-}" ]]; then
    if [[ ! "$WEB_BIND_IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
        log_error "WEB_BIND_IP=$WEB_BIND_IP is not an IPv4 address"
        exit 1
    fi
    safe_sed_replace "$NEW_ENV" "WEB_BIND_IP" "$WEB_BIND_IP"
fi
safe_sed_replace "$NEW_ENV" "DYNAMO_API_KEY" "$DYNAMO_API_KEY"
safe_sed_replace "$NEW_ENV" "LANGGRAPH_API_KEY" "$LANGGRAPH_API_KEY"
safe_sed_replace "$NEW_ENV" "SESSION_SECRET" "$SESSION_SECRET"
# Record --production / --development, so the scripts that read .env
# (destroy-rebuild.sh) and the services see the real one.
safe_sed_replace "$NEW_ENV" "ENVIRONMENT" "${ENVIRONMENT:-development}"

# The modules of --modules (checked already). With them here, an installation
# that is interrupted and started again still knows the choice.
if [[ -n "${NETTRADES_INSTALL_MODULES:-}" ]]; then
    safe_sed_replace "$NEW_ENV" "COMPOSE_PROFILES" "$NETTRADES_INSTALL_MODULES"
fi

nettrades_save_web_address "$NEW_ENV"

# -----------------------------------------------------------------------------
# Set secure permissions
# -----------------------------------------------------------------------------
chmod 600 "$NEW_ENV"
mv -f "$NEW_ENV" "$ENV_FILE"
log_success ".env generated with secure secrets"

# -----------------------------------------------------------------------------
# Display important information (only in interactive mode, not auto)
# -----------------------------------------------------------------------------
if [[ "$AUTO" != true ]]; then
    echo ""
    # The generated passwords and keys are never shown: a terminal's
    # scroll-back, a shared screen or a captured session log would keep
    # them. They are in the .env file, made readable by its owner only above.
    echo -e "${YELLOW}Passwords and keys:${NC}"
    echo "  Generated into $ENV_FILE (readable by its owner only):"
    echo "  POSTGRES_PASSWORD, GRAFANA_PASSWORD, PROMETHEUS_PASSWORD, DYNAMO_API_KEY,"
    echo "  LANGGRAPH_API_KEY, SESSION_SECRET. Read one with: grep '^NAME=' $ENV_FILE"
    echo "  Keep a backup of the file somewhere private."
    echo ""
    echo -e "${YELLOW}Web address:${NC} https://$DOMAIN"
    if nettrades_public_name "$DOMAIN"; then
        echo "  Let's Encrypt gives its certificate, registered with $ADMIN_EMAIL."
    else
        echo "  Browsers warn about its certificate, because this computer made it itself."
        echo "  With a domain name there is no warning. You can change to one at any time:"
        echo "  ./scripts/nettrades-setup.sh coordinator --domain=ai.example.org"
    fi
    echo ""
fi

# -----------------------------------------------------------------------------
# Mark phase complete
# -----------------------------------------------------------------------------
mark_phase_complete 1
log_success "Phase 1 completed – .env generated"