#!/bin/bash
# =============================================================================
# FILE: scripts/install-spoke.sh
# =============================================================================
# PURPOSE:
#   Installs a NETTRADES GPU worker on Ubuntu or Debian Linux (ADR-047): a
#   computer whose GPUs a Coordinator uses to split large models across
#   several machines (llama.cpp RPC).
#
#   On the Coordinator, create an enrolment token for the worker:
#
#       ./scripts/configure-hub-for-spokes.sh --out=worker-token.txt
#
#   Copy worker-token.txt to the worker (it is private: chmod 600), then on
#   the worker, from a copy of this repository:
#
#       sudo ./scripts/install-spoke.sh --coordinator=<COORDINATOR> \
#           --token-file=worker-token.txt
#
#   The installer:
#     1. installs the build tools and the GPU toolkits it needs;
#     2. builds rpc-server from the pinned llama.cpp release, with a backend
#        for every GPU found (CUDA, HIP, SYCL, Vulkan);
#     3. builds the NODE daemon (nettrades-netsvc, installed as
#        /opt/nettrades/node/nettrades-node) from this repository;
#     4. enrols the computer with the Coordinator: `nettrades-node enrol`
#        reads the token from standard input and pins the Coordinator's
#        certificate, so later connections go only to that Coordinator;
#     5. runs the daemon as the system service nettrades-node in the worker
#        role: one rpc-server per GPU, under its own account, listening on
#        one private address and admitting only the Coordinator; signed
#        heartbeats report the GPUs and the rpc-server addresses;
#     6. waits for the first signed heartbeat to be accepted.
#
#   An older install (the Python agent, nettrades-spoke.service) is stopped
#   and removed, with its configuration.
#
# MULTI-VENDOR BUILD:
#   rpc-server is built with every backend that matches a GPU on the host:
#     NVIDIA   : -DGGML_CUDA=ON
#     AMD      : -DGGML_HIP=ON -DGPU_TARGETS=<all detected gfx targets>
#     Intel    : -DGGML_SYCL=ON
#     Vulkan   : -DGGML_VULKAN=ON when libvulkan-dev is available
#   The RPC protocol doesn't depend on the backend, so CUDA and ROCm workers
#   can serve the same model.
#
# AMD GPUs THAT ROCm DOESN'T LIST:
#   Some consumer cards (for example RDNA2, gfx1031) work only with
#   HSA_OVERRIDE_GFX_VERSION set. The installer sets it in the service when
#   every AMD GPU found needs the same value, and warns when they differ.
#
# USAGE:
#   sudo ./scripts/install-spoke.sh --coordinator=ADDRESS [--token-file=FILE] [OPTIONS]
#
# SECRETS (#189):
#   The enrolment token and the WireGuard configuration are read from files
#   only you can read (chmod 600); the token can also come on standard input
#   ("-"). Neither is ever taken on the command line, where every user on the
#   computer can read it in the process list (ps -ef), and neither is logged.
#   The token is used once and not kept.
#
# OPTIONS:
#   --coordinator=ADDRESS      The Coordinator: a host name or IP address,
#                              or https://HOST[:PORT]. Port 8443 (its NODE
#                              listener) is used when none is given. Required.
#                              --hub-host=ADDRESS means the same.
#   --token-file=FILE          The enrolment token (first line), mode 600;
#                              "-" reads standard input. Needed the first time;
#                              on a computer that is already enrolled it can
#                              be left out, and the enrolment is kept.
#   --node-name=NAME           The name shown on the Coordinator. Default: this
#                              computer's host name.
#   --rpc-host=IP              The one address rpc-server listens on. Default:
#                              the WireGuard address with --wireguard-config,
#                              otherwise this computer's address on the route
#                              to the Coordinator. Must be a private address.
#   --rpc-port=PORT            The first rpc-server port (1024-65000). Default
#                              50052; further GPUs use the next ports.
#   --rpc-allow=IP             The only address rpc-server admits. Default: the
#                              Coordinator's address from the enrolment. Give
#                              it when the Coordinator reaches this computer
#                              from another address (for example over
#                              WireGuard).
#   --wireguard-config=FILE    A WireGuard configuration for this computer
#                              (wg-quick format, from the Coordinator's
#                              administrator), mode 600. Installed as the
#                              interface "nettrades" and started at boot;
#                              rpc-server then listens on its address. Use it
#                              when the worker and the Coordinator are not on
#                              the same private network.
#   --no-wireguard             No WireGuard (the default).
#   --skip-build               Reuse an rpc-server already built from the
#                              pinned release.
#   --help, -h                 Show this help.
#
# SUPPORTED OS:
#   Ubuntu 22.04 LTS, Ubuntu 24.04 LTS, Debian 12.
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
# Colours & logging
# -----------------------------------------------------------------------------
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; MAGENTA='\033[0;35m'; BOLD='\033[1m'; NC='\033[0m'

log_info()    { echo -e "${BLUE}[INFO]${NC}    $*"; }
log_success() { echo -e "${GREEN}[OK]${NC}      $*"; }
log_warning() { echo -e "${YELLOW}[WARN]${NC}    $*"; }
log_error()   { echo -e "${RED}[ERROR]${NC}   $*"; }
log_step() {
    echo ""
    echo -e "${MAGENTA}${BOLD}══════════════════════════════════════════════════════════════════${NC}"
    echo -e "${MAGENTA}${BOLD}  $*${NC}"
    echo -e "${MAGENTA}${BOLD}══════════════════════════════════════════════════════════════════${NC}"
}
die() { log_error "$*"; exit 1; }

# -----------------------------------------------------------------------------
# Defaults
# -----------------------------------------------------------------------------
COORDINATOR=""
TOKEN=""
NODE_NAME="$(hostname)"
RPC_HOST=""
RPC_PORT=50052
RPC_ALLOW=""
WG_CONFIG_FILE=""
SKIP_BUILD=false
# The NODE daemon and its data. The data folder holds the enrolment
# (coordinator.json), the NODE's private key and the daemon's API token;
# only root may read it (0700).
NODE_DIR="/opt/nettrades/node"
NODE_BIN="${NODE_DIR}/nettrades-node"
DATA_DIR="/var/lib/nettrades/node"
LLAMA_DIR="/opt/nettrades/llama.cpp"
RPC_CACHE_DIR="/var/lib/nettrades/rpc-cache"
# The Python agent's folders from older installs: removed in Step 6.
OLD_INSTALL_DIR="/opt/nettrades/spoke"
OLD_CONFIG_DIR="/etc/nettrades/spoke"
# rpc-server runs under this system account, never as root: the daemon (root,
# so it can set the firewall rule) starts each rpc-server under it
# (--rpc-account). rpc-server is the process that talks to the network, so it
# gets only what it needs: its cache folder and the GPU device groups.
# Created in Step 4.
RPC_USER="nettrades-rpc"
# The WireGuard interface for --wireguard-config.
WG_IFACE="nettrades"

# llama.cpp is built only from this reviewed release: the same tag and commit
# as launcher/node-runtime.lock.json (a test keeps the two equal). To upgrade,
# change the lock file and these two lines in one PR.
#   LLAMA_CPP_TAG     release name, used to fetch the source.
#   LLAMA_CPP_COMMIT  the commit that tag must point at. A tag can be moved;
#                     a commit hash cannot, so the commit is what is checked.
#   LLAMA_CHANGED     set to true in Step 4 when a different commit was
#                     checked out, so --skip-build cannot reuse an old binary.
LLAMA_CPP_REPO="https://github.com/ggml-org/llama.cpp"
LLAMA_CPP_TAG="b13047"
LLAMA_CPP_COMMIT="bfc7585f888b552474a0e9a5a5be441ed2b378e4"
LLAMA_CHANGED=false

# Vendor / backend state (populated by detection)
HAS_NVIDIA=false
HAS_AMD=false
HAS_INTEL=false
AMD_GFX_TARGETS=""
CMAKE_BACKEND_FLAGS=""

# -----------------------------------------------------------------------------
# Secrets (#189): read from a file only the user can read, or from standard
# input ("-"); the first line, without surrounding spaces. The value is
# printed only to the command substitution that captures it.
# -----------------------------------------------------------------------------
check_private_file() {
    local file="$1" what="$2" mode
    [[ -f "$file" ]] || { log_error "The $what file $file does not exist." >&2; exit 1; }
    mode="$(stat -c '%a' "$file")"
    if (( (8#$mode & 8#077) != 0 )); then
        log_error "The $what file $file can be read by other users (mode $mode). Run: chmod 600 $file" >&2
        exit 1
    fi
}

read_secret_file() {
    local file="$1" what="$2" line=""
    if [[ "$file" == "-" ]]; then
        IFS= read -r line || true
    else
        check_private_file "$file" "$what"
        IFS= read -r line < "$file" || true
    fi
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [[ -n "$line" ]] || { log_error "The $what is empty." >&2; exit 1; }
    printf '%s' "$line"
}

# -----------------------------------------------------------------------------
# Arg parsing
# -----------------------------------------------------------------------------
# A secret given on the command line is refused before any other argument is
# read, so nothing else (a file check) runs with it in the process list.
for arg in "$@"; do
    case "$arg" in
        --token|--token=*|--heartbeat-secret|--heartbeat-secret=*)
            log_error "${arg%%=*} is not accepted: a secret on the command line can be read by every user in the process list (ps -ef)."
            log_error "Put the enrolment token in a file only you can read (chmod 600) and use --token-file=FILE, or --token-file=- to read it from standard input."
            exit 1 ;;
    esac
done

while [[ $# -gt 0 ]]; do
    case "$1" in
        --coordinator=*|--hub-host=*) COORDINATOR="${1#*=}" ;;
        --coordinator|--hub-host)     COORDINATOR="${2:-}"; shift ;;
        --token-file=*)               TOKEN="$(read_secret_file "${1#*=}" "enrolment token")" ;;
        --token-file)                 TOKEN="$(read_secret_file "${2:-}" "enrolment token")"; shift ;;
        --node-name=*)                NODE_NAME="${1#*=}" ;;
        --node-name)                  NODE_NAME="${2:-}"; shift ;;
        --rpc-host=*)                 RPC_HOST="${1#*=}" ;;
        --rpc-host)                   RPC_HOST="${2:-}"; shift ;;
        --rpc-port=*)                 RPC_PORT="${1#*=}" ;;
        --rpc-port)                   RPC_PORT="${2:-}"; shift ;;
        --rpc-allow=*)                RPC_ALLOW="${1#*=}" ;;
        --rpc-allow)                  RPC_ALLOW="${2:-}"; shift ;;
        --wireguard-config=*)         WG_CONFIG_FILE="${1#*=}" ;;
        --wireguard-config)           WG_CONFIG_FILE="${2:-}"; shift ;;
        --no-wireguard)               : ;;
        --skip-build)                 SKIP_BUILD=true ;;
        --use-wireguard)
            die "--use-wireguard is replaced by --wireguard-config=FILE: the WireGuard configuration for this computer, from the Coordinator's administrator (mode 600)." ;;
        --heartbeat-secret-file|--heartbeat-secret-file=*)
            die "Shared heartbeat secrets are not used: the worker enrols with --token-file and signs its heartbeats with its own key." ;;
        --inference-capability=*|--inference-capability)
            if [[ "$1" == *=* ]]; then cap="${1#*=}"; else cap="${2:-}"; shift; fi
            [[ "$cap" == "rpc_worker" ]] \
                || die "This installer sets up an rpc_worker only (got: $cap). Dynamo engines are registered on the Coordinator as inference providers."
            ;;
        --max-workers|--max-workers=*)
            die "--max-workers is not supported: the daemon runs one rpc-server per GPU. To use fewer GPUs, hide the others with CUDA_VISIBLE_DEVICES or HIP_VISIBLE_DEVICES in the service." ;;
        --model-path|--model-path=*|--config-file|--config-file=*|--interactive)
            die "${1%%=*} is not used any more: the GPU worker gets its layers from the Coordinator." ;;
        -h|--help)
            # The header comment, from PURPOSE to the end of SUPPORTED OS.
            awk '/^# PURPOSE:/ {on=1} /^# SPDX/ {exit} on {sub(/^# ?/, ""); print}' "$0"
            exit 0 ;;
        *) die "Unknown option: $1 (see --help)" ;;
    esac
    shift
done

# -----------------------------------------------------------------------------
# Check the options before anything is installed
# -----------------------------------------------------------------------------
# The Coordinator's address: https only. A worker on another computer must
# reach the Coordinator's NODE listener over TLS, whose certificate the
# enrolment pins (#192); a plain http address would send the enrolment and
# every heartbeat in clear.
[[ -n "$COORDINATOR" ]] || die "--coordinator is required: the Coordinator's host name or IP address."
case "$COORDINATOR" in
    http://*) die "The Coordinator address must be https (its NODE listener, port 8443): got $COORDINATOR" ;;
    https://*) COORD_HOSTPORT="${COORDINATOR#https://}" ;;
    *) COORD_HOSTPORT="$COORDINATOR" ;;
esac
COORD_HOSTPORT="${COORD_HOSTPORT%/}"
# Host name or IPv4 address, then an optional port; nothing else, since the
# value reaches curl, the daemon and the service's command line.
if [[ ! "$COORD_HOSTPORT" =~ ^([A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)(:([0-9]{1,5}))?$ ]]; then
    die "Invalid Coordinator address: $COORDINATOR (use a host name or IP address, or https://HOST:PORT)"
fi
COORD_HOST="${BASH_REMATCH[1]}"
COORD_PORT="${BASH_REMATCH[4]:-8443}"
(( COORD_PORT >= 1 && COORD_PORT <= 65535 )) || die "Invalid Coordinator port: $COORD_PORT"
COORDINATOR_URL="https://${COORD_HOST}:${COORD_PORT}"

[[ "$NODE_NAME" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$ ]] \
    || die "Invalid --node-name: $NODE_NAME (letters, digits, . _ -; up to 63)"
if ! [[ "$RPC_PORT" =~ ^[0-9]+$ ]] || (( RPC_PORT < 1024 || RPC_PORT > 65000 )); then
    die "Invalid --rpc-port: $RPC_PORT (1024-65000)"
fi

ipv4_ok() { [[ "$1" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] \
    && (( BASH_REMATCH[1] <= 255 && BASH_REMATCH[2] <= 255 && BASH_REMATCH[3] <= 255 && BASH_REMATCH[4] <= 255 )); }
if [[ -n "$RPC_HOST" ]]; then
    # rpc-server has no authentication: it listens on one address only. The
    # daemon checks again that the address is private (LAN or WireGuard).
    if [[ "$RPC_HOST" == "0.0.0.0" ]] || ! ipv4_ok "$RPC_HOST"; then
        die "--rpc-host must be one address of this computer (an IPv4 address, never 0.0.0.0): got $RPC_HOST"
    fi
fi
if [[ -n "$RPC_ALLOW" ]] && ! ipv4_ok "$RPC_ALLOW"; then
    die "--rpc-allow must be the Coordinator's IPv4 address: got $RPC_ALLOW"
fi

# The WireGuard configuration: private, and a wg-quick file with an
# interface and a peer. Its address becomes rpc-server's address unless
# --rpc-host names another. Nothing from it is printed but the address.
WG_ADDRESS=""
if [[ -n "$WG_CONFIG_FILE" ]]; then
    check_private_file "$WG_CONFIG_FILE" "WireGuard configuration"
    if ! grep -q '^\[Interface\]' "$WG_CONFIG_FILE" || ! grep -q '^\[Peer\]' "$WG_CONFIG_FILE"; then
        die "The WireGuard configuration $WG_CONFIG_FILE needs an [Interface] and a [Peer] section."
    fi
    WG_ADDRESS="$(sed -n 's/^[[:space:]]*Address[[:space:]]*=[[:space:]]*\([0-9.]*\).*/\1/p' "$WG_CONFIG_FILE" | head -1)"
    ipv4_ok "$WG_ADDRESS" || die "The WireGuard configuration $WG_CONFIG_FILE has no IPv4 Address in [Interface]."
    [[ -n "$RPC_HOST" ]] || RPC_HOST="$WG_ADDRESS"
fi

log_info "Coordinator: ${COORDINATOR_URL}"
[[ -n "$WG_ADDRESS" && "$RPC_HOST" == "$WG_ADDRESS" ]] && log_info "rpc-server address: ${RPC_HOST} (WireGuard)"

# -----------------------------------------------------------------------------
# Root check
# -----------------------------------------------------------------------------
if [[ $EUID -ne 0 ]]; then
    log_error "This script must be run as root. Use: sudo $0 ..."
    exit 1
fi

# -----------------------------------------------------------------------------
# OS check
# -----------------------------------------------------------------------------
[[ -f /etc/os-release ]] || { log_error "/etc/os-release not found."; exit 1; }
# shellcheck source=/dev/null
source /etc/os-release
case "${ID:-}" in
    ubuntu|debian) : ;;
    *) log_warning "Designed for Ubuntu/Debian. Detected: ${ID:-unknown}. Proceeding." ;;
esac

# A token is needed only for the first enrolment: an enrolled computer keeps
# its enrolment when the installer runs again (an upgrade).
if [[ -z "$TOKEN" && ! -f "${DATA_DIR}/coordinator.json" ]]; then
    die "--token-file is required: this computer is not enrolled yet. Create a token on the Coordinator with ./scripts/configure-hub-for-spokes.sh."
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

log_step "NETTRADES GPU worker installer"
log_info "Coordinator:           $COORDINATOR_URL"
log_info "Name on the Coordinator: $NODE_NAME"
log_info "WireGuard:             $([[ -n "$WG_CONFIG_FILE" ]] && echo "yes, interface $WG_IFACE" || echo no)"
log_info "First rpc-server port: $RPC_PORT"

# =============================================================================
# Step 1 — System packages
# =============================================================================
log_step "Step 1: Installing system packages"

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq

PACKAGES=(
    build-essential
    cmake
    git
    curl
    wget
    ca-certificates
    pkg-config
    libssl-dev
    libcurl4-openssl-dev
    jq
    iproute2
    # The firewall rule that admits only the Coordinator to rpc-server (Step 7).
    nftables
    # The NODE daemon is built with Go (Step 5). Ubuntu's golang-go is only
    # the bootstrap: GOTOOLCHAIN=auto then fetches the exact version go.mod
    # names, checked against the Go checksum database.
    golang-go
    # GPU detection helpers
    pciutils
    lshw
    clinfo
    # RPC build dependencies (needed by the HIP runtime on multi-GPU AMD)
    libnuma-dev
)

apt-get install -y -qq "${PACKAGES[@]}"

if [[ -n "$WG_CONFIG_FILE" ]]; then
    # No recommended packages: on some releases they include a kernel. The
    # kernel has WireGuard built in, and wg-quick needs iptables.
    apt-get install -y -qq --no-install-recommends wireguard-tools iptables
fi

log_success "System packages installed"

# =============================================================================
# Step 1b — WireGuard (with --wireguard-config) and Coordinator reachability
# =============================================================================
# With --wireguard-config, the tunnel comes up first: the Coordinator may be
# reachable only through it. The configuration is installed for root only
# (0600) and started at every boot (wg-quick@nettrades).
if [[ -n "$WG_CONFIG_FILE" ]]; then
    log_step "Step 1b: WireGuard interface ${WG_IFACE}"
    install -d -m 0700 /etc/wireguard
    install -m 0600 -o root -g root "$WG_CONFIG_FILE" "/etc/wireguard/${WG_IFACE}.conf"
    systemctl enable "wg-quick@${WG_IFACE}.service" >/dev/null
    systemctl restart "wg-quick@${WG_IFACE}.service" \
        || die "WireGuard did not start: journalctl -u wg-quick@${WG_IFACE} -n 50"
    log_success "WireGuard interface ${WG_IFACE} is up (${WG_ADDRESS})"
fi

# The build in Step 4 takes 15-25 minutes. If the Coordinator can't be
# reached (firewall, wrong address, tunnel down), the enrolment at the end
# would fail, so check before the build.
log_step "Step 1c: Checking that the Coordinator can be reached"
if ! timeout 5 bash -c "cat < /dev/null > /dev/tcp/${COORD_HOST}/${COORD_PORT}" 2>/dev/null; then
    log_error "Cannot reach ${COORD_HOST}:${COORD_PORT}, the Coordinator's NODE listener."
    log_error "Check the Coordinator is up, NODE TLS is set up (scripts/init-node-tls.sh), and the firewall allows TCP ${COORD_PORT}."
    exit 1
fi
log_success "Coordinator reachable"

# The Coordinator's IPv4 address: the one address the firewall rule and
# rpc-server admit (unless --rpc-allow names another, Step 7).
COORD_IP="$(getent ahostsv4 "$COORD_HOST" | awk 'NR==1 {print $1}')"
ipv4_ok "$COORD_IP" || die "Cannot resolve ${COORD_HOST} to an IPv4 address."

# rpc-server's address: given, the WireGuard address, or this computer's
# address on the route to the Coordinator (the source address the kernel
# would use). The daemon refuses anything but a private address.
if [[ -z "$RPC_HOST" ]]; then
    RPC_HOST="$(ip -4 route get "$COORD_IP" 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -1)"
    ipv4_ok "$RPC_HOST" || die "Cannot tell this computer's address towards ${COORD_HOST}; give --rpc-host=IP."
fi
log_info "rpc-server listens on ${RPC_HOST}, ports from ${RPC_PORT}"

# =============================================================================
# Step 1d — Pre-flight: swap space
# =============================================================================
# The HIP build in Step 4 compiles for every detected gfx target. On a
# machine with 8 GB RAM (typical mining rig) and six targets, this OOMs
# without swap. We do not create swap (that requires operator consent and
# is a policy decision), but we refuse to start the build without it.
if [[ "$SKIP_BUILD" != "true" ]]; then
    SWAP_MB=$(free -m | awk '/^Swap:/ {print $2}')
    SWAP_MB=${SWAP_MB:-0}
    if [[ "$SWAP_MB" -lt 4096 ]]; then
        log_warning "Swap is ${SWAP_MB} MB. The llama.cpp HIP build"
        log_warning "requires at least 4 GB of swap on 8 GB systems."
        log_warning "Create swap first, then re-run:"
        log_warning "  sudo fallocate -l 16G /swapfile"
        log_warning "  sudo chmod 600 /swapfile"
        log_warning "  sudo mkswap /swapfile"
        log_warning "  sudo swapon /swapfile"
        log_warning "  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab"
        log_error "Aborting to avoid an OOM at minute 20 of the build."
        exit 1
    fi
    log_success "Swap: ${SWAP_MB} MB available"
fi

# =============================================================================
# Step 2 — GPU detection (multi-vendor)
# =============================================================================
log_step "Step 2: Detecting GPUs"

# --- NVIDIA ---
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    HAS_NVIDIA=true
    log_success "NVIDIA GPU(s) detected:"
    nvidia-smi --query-gpu=index,name,memory.total,compute_cap \
               --format=csv,noheader | sed 's/^/    /'
fi
# Fall back to lspci / sysfs if nvidia-smi is absent but the card is there.
if [[ "$HAS_NVIDIA" == "false" ]]; then
    if grep -qiE "VGA.*NVIDIA|3D.*NVIDIA" < <(lspci 2>/dev/null); then
        HAS_NVIDIA=true
        log_warning "NVIDIA GPU found via lspci but nvidia-smi is missing."
        log_info "    Install the NVIDIA driver before expecting GPU inference to work."
    fi
fi
# Final fallback: /sys/class/drm vendor IDs.
if [[ "$HAS_NVIDIA" == "false" ]]; then
    for f in /sys/class/drm/card*/device/vendor; do
        [[ -f "$f" ]] || continue
        if [[ "$(cat "$f" 2>/dev/null)" == "0x10de" ]]; then
            HAS_NVIDIA=true; break
        fi
    done
fi

# --- AMD ---
if command -v rocminfo >/dev/null 2>&1 && rocminfo >/dev/null 2>&1; then
    HAS_AMD=true
    log_success "AMD GPU(s) detected via rocminfo"
elif grep -qiE "VGA.*(AMD|Radeon)|Display.*(AMD|Radeon)" < <(lspci 2>/dev/null); then
    HAS_AMD=true
    log_warning "AMD GPU found via lspci but ROCm is not installed."
    log_info "    The installer will install ROCm now."
fi
if [[ "$HAS_AMD" == "false" ]]; then
    for f in /sys/class/drm/card*/device/vendor; do
        [[ -f "$f" ]] || continue
        if [[ "$(cat "$f" 2>/dev/null)" == "0x1002" ]]; then
            HAS_AMD=true; break
        fi
    done
fi

# --- Intel ---
if command -v xpu-smi >/dev/null 2>&1 && xpu-smi discovery >/dev/null 2>&1; then
    HAS_INTEL=true
    log_success "Intel GPU(s) detected via xpu-smi"
elif grep -qiE "VGA.*Intel|Display.*Intel" < <(lspci 2>/dev/null); then
    HAS_INTEL=true
    log_info "Intel GPU found via lspci"
fi

if [[ "$HAS_NVIDIA" == "false" && "$HAS_AMD" == "false" && "$HAS_INTEL" == "false" ]]; then
    log_warning "No GPU detected — building a CPU-only rpc-server."
    log_info "    This worker still enrols and offers CPU layers."
fi

# =============================================================================
# Step 3 — Vendor toolkit installation
# =============================================================================
log_step "Step 3: Installing vendor toolkits"

IS_WSL=false
grep -qi microsoft /proc/version 2>/dev/null && IS_WSL=true

# ---- NVIDIA CUDA toolkit ----
if [[ "$HAS_NVIDIA" == "true" ]]; then
    if command -v nvcc >/dev/null 2>&1; then
        CUDA_VER=$(nvcc --version | grep -oP 'release \K[0-9.]+' || echo "0")
        log_success "CUDA toolkit present: $CUDA_VER"
    elif [[ "$IS_WSL" == "true" ]]; then
        # WSL2: install CUDA 12.8 from NVIDIA's WSL repo instead of
        # Ubuntu's nvidia-cuda-toolkit (which is CUDA 12.0 on 24.04 and
        # cannot target Blackwell sm_120). Requires the Windows host
        # driver to be 12.8-compatible — the RTX 5070 Ti's driver
        # (610.47 as reported) is well above that.
        log_info "WSL2 detected — installing CUDA 12.8 from NVIDIA's WSL repo."
        if [[ ! -f /usr/share/keyrings/cuda-archive-keyring.gpg ]]; then
            wget -qO- https://developer.download.nvidia.com/compute/cuda/repos/wsl-ubuntu/x86_64/3bf863cc.pub \
                | gpg --dearmor -o /usr/share/keyrings/cuda-archive-keyring.gpg 2>/dev/null || true
            echo "deb [signed-by=/usr/share/keyrings/cuda-archive-keyring.gpg] https://developer.download.nvidia.com/compute/cuda/repos/wsl-ubuntu/x86_64/ /" \
                > /etc/apt/sources.list.d/cuda-wsl.list
            apt-get update -qq
        fi
        # Try 12.8 first; fall back to cuda-toolkit (latest) if the exact
        # version is not published.
        apt-get install -y -qq cuda-toolkit-12-8 2>/dev/null \
            || apt-get install -y -qq cuda-toolkit 2>/dev/null \
            || { log_warning "CUDA 12.8 install failed; CUDA backend skipped."; HAS_NVIDIA=false; }
        [[ "$HAS_NVIDIA" == "true" ]] && log_success "CUDA 12.8 installed"
    else
        # Bare-metal Linux: keep Ubuntu's package. If the user has a
        # Blackwell GPU and Ubuntu's CUDA is too old, the build will
        # fail with "Unsupported gpu architecture"; the operator can
        # install NVIDIA's package themselves.
        if apt-cache show cuda-toolkit >/dev/null 2>&1; then
            apt-get install -y -qq cuda-toolkit 2>/dev/null || HAS_NVIDIA=false
        else
            apt-get install -y -qq nvidia-cuda-toolkit 2>/dev/null || HAS_NVIDIA=false
        fi
        [[ "$HAS_NVIDIA" == "true" ]] && log_success "CUDA toolkit installed"
    fi
fi

# ---- AMD ROCm ----
if [[ "$HAS_AMD" == "true" ]] && ! command -v hipcc >/dev/null 2>&1; then
    log_info "Installing ROCm HIP toolkit..."

    # Determine the OS codename for the ROCm repo.
    # shellcheck source=/dev/null
    CODENAME=$(. /etc/os-release && echo "${UBUNTU_CODENAME:-${VERSION_CODENAME:-jammy}}")

    mkdir -p /etc/apt/keyrings
    if [[ ! -f /etc/apt/keyrings/rocm.gpg ]]; then
        wget -qO- https://repo.radeon.com/rocm/rocm.gpg.key \
            | gpg --dearmor -o /etc/apt/keyrings/rocm.gpg 2>/dev/null || true
        chmod 644 /etc/apt/keyrings/rocm.gpg 2>/dev/null || true
    fi

    # Read the pinned ROCm version from the hardware matrix
    ROCM_VER="6.3"  # from hardware-matrix.yaml amd-rdna2 profile
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/rocm.gpg] https://repo.radeon.com/rocm/apt/${ROCM_VER} ${CODENAME} main" \
        > /etc/apt/sources.list.d/rocm.list
    apt-get update -qq
    log_info "Using pinned ROCm version: ${ROCM_VER}"

    if apt-get install -y -qq \
            rocm-hip-libraries rocm-device-libs rocm-libs hipcc 2>/dev/null \
       || apt-get install -y -qq rocm-hip-sdk 2>/dev/null; then
        log_success "ROCm installed"
    else
        log_warning "ROCm installation failed — AMD backend will be skipped."
        HAS_AMD=false
    fi

    # Add the invoking user and root to the GPU groups.
    [[ -n "${SUDO_USER:-}" ]] && usermod -a -G video,render "$SUDO_USER" 2>/dev/null || true
    usermod -a -G video,render root 2>/dev/null || true
fi

# ---- AMD gfx targets + HSA override detection ----
if [[ "$HAS_AMD" == "true" ]] && command -v rocminfo >/dev/null 2>&1; then
    # Collect every distinct gfx target so we can pass them all to
    # -DGPU_TARGETS. Building for all targets means the binary works on
    # every AMD card in this machine and any future replacement.
    AMD_GFX_TARGETS=$(rocminfo 2>/dev/null \
        | grep -oE 'gfx[0-9]+[a-z0-9]*' \
        | sort -u \
        | paste -sd, -)
    if [[ -n "$AMD_GFX_TARGETS" ]]; then
        log_info "AMD gfx targets detected: $AMD_GFX_TARGETS"
    fi
fi

# ---- Intel oneAPI (SYCL) ----
if [[ "$HAS_INTEL" == "true" ]] && ! command -v icpx >/dev/null 2>&1; then
    log_info "Installing Intel oneAPI DPC++ compiler..."
    apt-get install -y -qq intel-opencl-icd intel-level-zero-gpu level-zero 2>/dev/null || true

    if [[ ! -f /usr/share/keyrings/oneapi-archive-keyring.gpg ]]; then
        wget -qO- https://apt.repos.intel.com/intel-gpg-keys/GPG-PUB-KEY-INTEL-SW-PRODUCTS.PUB \
            | gpg --dearmor -o /usr/share/keyrings/oneapi-archive-keyring.gpg 2>/dev/null || true
    fi
    echo "deb [signed-by=/usr/share/keyrings/oneapi-archive-keyring.gpg] https://apt.repos.intel.com/oneapi all main" \
        > /etc/apt/sources.list.d/oneAPI.list
    apt-get update -qq 2>/dev/null || true
    apt-get install -y -qq intel-oneapi-compiler-dpcpp-cpp \
        intel-oneapi-compiler-shared-runtime intel-oneapi-mkl 2>/dev/null || {
        log_warning "Intel oneAPI install failed; Intel backend skipped."
        HAS_INTEL=false
    }
    # shellcheck source=/dev/null
    [[ -f /opt/intel/oneapi/setvars.sh ]] && source /opt/intel/oneapi/setvars.sh >/dev/null 2>&1 || true
fi

# =============================================================================
# Step 4 — Build llama.cpp with all detected backends + RPC
# =============================================================================
log_step "Step 4: Building llama.cpp with RPC and all detected backends"

mkdir -p "$(dirname "$LLAMA_DIR")"

# Get exactly the pinned release, never the latest master:
#   1. An empty repository (first install), or the existing checkout. Older
#      installers cloned master here; that checkout is reused and moved to
#      the pinned commit below, so upgrades need no manual clean-up.
#   2. origin always points at the official repository, even if an old
#      checkout had another remote.
#   3. If HEAD is not the pinned commit, fetch only that tag (depth 1, a few
#      seconds) and check it out detached. --force discards local changes in
#      the build tree; nothing in it is ours.
#   4. Check the commit hash in every case. If the tag on GitHub ever points
#      somewhere else, the install stops here instead of building it.
if [[ ! -d "$LLAMA_DIR/.git" ]]; then
    rm -rf "$LLAMA_DIR"
    git init -q "$LLAMA_DIR"
fi
cd "$LLAMA_DIR"
git remote set-url origin "$LLAMA_CPP_REPO" 2>/dev/null \
    || git remote add origin "$LLAMA_CPP_REPO"

# Empty when the repository has no commit yet (first install).
LLAMA_HEAD="$(git rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null || true)"
if [[ "$LLAMA_HEAD" != "$LLAMA_CPP_COMMIT" ]]; then
    log_info "Fetching llama.cpp ${LLAMA_CPP_TAG}..."
    git fetch -q --depth 1 origin "+refs/tags/${LLAMA_CPP_TAG}:refs/tags/${LLAMA_CPP_TAG}"
    git checkout -q --force --detach "refs/tags/${LLAMA_CPP_TAG}^{commit}"
    LLAMA_CHANGED=true
fi
LLAMA_HEAD="$(git rev-parse 'HEAD^{commit}')"
if [[ "$LLAMA_HEAD" != "$LLAMA_CPP_COMMIT" ]]; then
    log_error "llama.cpp ${LLAMA_CPP_TAG} is commit ${LLAMA_HEAD}, expected ${LLAMA_CPP_COMMIT}. Stopping."
    exit 1
fi
log_success "llama.cpp ${LLAMA_CPP_TAG} (${LLAMA_CPP_COMMIT:0:12}) verified"

# --skip-build keeps an existing binary only when the source did not change
# in this run (LLAMA_CHANGED=false), i.e. it was built from the pinned commit.
# Otherwise the binary may be from an older, unpinned checkout: rebuild.
if [[ "$SKIP_BUILD" == "true" ]] && [[ "$LLAMA_CHANGED" != "true" ]] && \
   { [[ -x build/bin/rpc-server ]] || \
     [[ -x build/bin/ggml-rpc-server ]] || \
     [[ -x /usr/local/bin/rpc-server ]]; }; then
    log_info "Skipping build (--skip-build) — using existing binary"
else
    # --- compose the cmake flags ---
    # RPC is always on: it is what makes this computer a GPU worker.
    CMAKE_BACKEND_FLAGS="-DGGML_RPC=ON"

    if [[ "$HAS_NVIDIA" == "true" ]]; then
        CMAKE_BACKEND_FLAGS+=" -DGGML_CUDA=ON"
        # Let CMake detect the compute capability of the installed GPU.
        # This handles every architecture up to and including Blackwell
        # (sm_120). Requires CMake 3.20+ (Ubuntu 22.04/24.04 ship 3.22+).
        # Without this, CMake uses a default arch list that may not
        # include the actual GPU, producing a binary that compiles but
        # fails at runtime with "no CUDA-capable device".
        CMAKE_BACKEND_FLAGS+=" -DCMAKE_CUDA_ARCHITECTURES=native"
    fi
    if [[ "$HAS_AMD" == "true" ]]; then
        CMAKE_BACKEND_FLAGS+=" -DGGML_HIP=ON"
        if [[ -n "$AMD_GFX_TARGETS" ]]; then
            CMAKE_BACKEND_FLAGS+=" -DGPU_TARGETS=${AMD_GFX_TARGETS}"
        fi
    fi
    if [[ "$HAS_INTEL" == "true" ]]; then
        CMAKE_BACKEND_FLAGS+=" -DGGML_SYCL=ON"
    fi

    # Vulkan is safe to add on top of CUDA/HIP when libvulkan is present.
    # It gives us a second path to the same GPU if a backend misbehaves.
    if apt-cache show libvulkan-dev >/dev/null 2>&1; then
        apt-get install -y -qq libvulkan-dev glslc 2>/dev/null || true
        CMAKE_BACKEND_FLAGS+=" -DGGML_VULKAN=ON"
    fi

    # If no vendor backend was selected, ensure the CPU backend is on.
    if [[ "$HAS_NVIDIA$HAS_AMD$HAS_INTEL" == "falsefalsefalse" ]]; then
        CMAKE_BACKEND_FLAGS+=" -DGGML_CUDA=OFF"
    fi

    log_info "CMake flags: $CMAKE_BACKEND_FLAGS"

    # HIP builds need the HIP compiler on the command line. We set it only
    # when the HIP backend is being compiled.
    HIP_ENV=""
    if [[ "$HAS_AMD" == "true" ]] && command -v hipconfig >/dev/null 2>&1; then
        HIP_ENV="HIPCXX=$(hipconfig -l)/clang HIP_PATH=$(hipconfig -p)"
    fi

    log_info "Building llama.cpp (10-25 minutes on first run)..."
    # shellcheck disable=SC2086
    eval $HIP_ENV cmake -B build $CMAKE_BACKEND_FLAGS -DCMAKE_BUILD_TYPE=Release
    cmake --build build --config Release -j"$(nproc)"
fi

RPC_BIN=""
for candidate in build/bin/rpc-server build/bin/ggml-rpc-server; do
    if [[ -x "$candidate" ]]; then
        RPC_BIN="$candidate"
        break
    fi
done
if [[ -z "$RPC_BIN" ]]; then
    log_error "Build did not produce an RPC server binary."
    log_info "Looked for: build/bin/rpc-server and build/bin/ggml-rpc-server"
    log_info "Check the cmake output above; GGML_RPC=ON should build it."
    exit 1
fi
install -m 0755 "$RPC_BIN" /usr/local/bin/rpc-server
log_success "rpc-server installed"

# ---- the account rpc-server runs under ----
# A system account (low UID, not shown at login) with its own group, no home
# folder and no login shell: it exists only to own the rpc-server processes.
# Safe to run again: the account is created once; group membership and
# folder ownership are simply set again.
if ! id -u "$RPC_USER" >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin "$RPC_USER"
fi
# GPU device files (/dev/dri/*, /dev/kfd for AMD) belong to these groups;
# without them rpc-server falls back to the CPU. A group that does not exist
# on this distribution is skipped. NVIDIA devices are world-accessible.
for gpu_group in video render; do
    if getent group "$gpu_group" >/dev/null; then
        usermod -aG "$gpu_group" "$RPC_USER"
    fi
done
# rpc-server writes received tensors to this cache (LLAMA_CACHE). Only the
# account and its group may read it (0750).
mkdir -p "$RPC_CACHE_DIR"
chown "$RPC_USER:$RPC_USER" "$RPC_CACHE_DIR"
chmod 0750 "$RPC_CACHE_DIR"
log_success "rpc-server runs as ${RPC_USER}"

# ---- HSA_OVERRIDE_GFX_VERSION for AMD GPUs that ROCm doesn't list ----
# ROCm ignores these consumer cards unless the override is set, and
# rpc-server then runs on the CPU. The daemon passes its environment to
# each rpc-server, so the value goes into the service (Step 7). One value
# for the whole computer: set only when every AMD GPU found needs the same.
hsa_for() {
    case "$1" in
        gfx1010|gfx1011|gfx1012|gfx1030|gfx1031|gfx1032|gfx1034) echo "10.3.0" ;;
        gfx1100|gfx1101|gfx1102|gfx1103) echo "11.0.0" ;;
        *) echo "" ;;
    esac
}
HSA_OVERRIDE=""
if [[ -n "$AMD_GFX_TARGETS" ]]; then
    hsa_values=""
    IFS=',' read -r -a gfx_list <<< "$AMD_GFX_TARGETS"
    for gfx in "${gfx_list[@]}"; do
        hsa_values+="$(hsa_for "$gfx"),"
    done
    hsa_unique="$(tr ',' '\n' <<< "$hsa_values" | sed '/^$/d' | sort -u)"
    if [[ -n "$hsa_unique" && "$(wc -l <<< "$hsa_unique")" -eq 1 && "$hsa_values" != *",,"* && "$hsa_values" != ","* ]]; then
        HSA_OVERRIDE="$hsa_unique"
        log_info "AMD GPUs need HSA_OVERRIDE_GFX_VERSION=${HSA_OVERRIDE}"
    elif [[ -n "$hsa_unique" ]]; then
        log_warning "These AMD GPUs need different HSA_OVERRIDE_GFX_VERSION values ($AMD_GFX_TARGETS); none is set."
        log_warning "Set it in /etc/systemd/system/nettrades-node.service for the GPUs you use, and hide the others with HIP_VISIBLE_DEVICES."
    fi
fi

# =============================================================================
# Step 5 — Build the NODE daemon (nettrades-netsvc)
# =============================================================================
# Built from this repository, so the daemon matches the installer. The Go
# toolchain is the exact version go.mod names (GOTOOLCHAIN=auto), and every
# module is checked against go.sum and the Go checksum database
# (GOSUMDB=sum.golang.org); -mod=readonly refuses a go.mod or go.sum that
# would need changing. The build runs in a clean environment, so settings
# that weaken those checks (GOFLAGS, GONOSUMDB, GOINSECURE) can't come in
# from the caller's environment. CGO_ENABLED=0: one static binary.
log_step "Step 5: Building the NODE daemon"

NODE_SRC="$REPO_ROOT/nettrades-netsvc"
[[ -f "$NODE_SRC/go.mod" ]] || die "The NODE daemon's source is not at $NODE_SRC: run this installer from a full copy of the repository."
NODE_VERSION="$(git -C "$REPO_ROOT" describe --tags --always --dirty 2>/dev/null || echo unknown)"
[[ "$NODE_VERSION" =~ ^[A-Za-z0-9._+-]+$ ]] || NODE_VERSION="unknown"
GO_CACHE_DIR="/var/cache/nettrades/go"
install -d -m 0700 "$GO_CACHE_DIR" "$NODE_DIR"
(
    cd "$NODE_SRC"
    env -i PATH="/usr/local/go/bin:/usr/lib/go/bin:/usr/bin:/bin" HOME=/root \
        GOPATH="$GO_CACHE_DIR/path" GOCACHE="$GO_CACHE_DIR/build" GOMODCACHE="$GO_CACHE_DIR/mod" \
        GOTOOLCHAIN=auto GOSUMDB=sum.golang.org GOPROXY=https://proxy.golang.org,direct \
        GOFLAGS=-mod=readonly CGO_ENABLED=0 \
        go build -trimpath -ldflags "-s -w -X main.Version=${NODE_VERSION}" -o "${NODE_BIN}.new" .
) || die "The NODE daemon did not build (see the go output above)."
chmod 0755 "${NODE_BIN}.new"
mv -f "${NODE_BIN}.new" "$NODE_BIN"
log_success "nettrades-node ${NODE_VERSION} installed in ${NODE_DIR}"

# =============================================================================
# Step 6 — Remove an older install, then enrol with the Coordinator
# =============================================================================
log_step "Step 6: Enrolling with the Coordinator"

# Older installs ran a Python agent as nettrades-spoke.service, with the
# registration token and heartbeat secret in its configuration. Stop it,
# so it never runs next to the daemon, and delete its files.
if systemctl list-unit-files nettrades-spoke.service >/dev/null 2>&1 \
   && [[ -f /etc/systemd/system/nettrades-spoke.service ]]; then
    systemctl disable --now nettrades-spoke.service 2>/dev/null || true
    rm -f /etc/systemd/system/nettrades-spoke.service
    systemctl daemon-reload
    log_info "The older agent (nettrades-spoke.service) is stopped and removed"
fi
rm -rf "$OLD_CONFIG_DIR" "$OLD_INSTALL_DIR"

install -d -m 0700 "$DATA_DIR"
if [[ -n "$TOKEN" ]]; then
    if [[ -f "${DATA_DIR}/coordinator.json" ]]; then
        die "This computer is already enrolled (${DATA_DIR}/coordinator.json). Run the installer without --token-file to keep the enrolment; to enrol again, remove the NODE on the Coordinator first, then delete ${DATA_DIR}/coordinator.json."
    fi
    # The token goes on the daemon's standard input, never its command line,
    # and is not kept. enrol prints the Coordinator's name and fingerprint.
    printf '%s\n' "$TOKEN" | "$NODE_BIN" enrol --coordinator "$COORDINATOR_URL" --token-file - \
        --data-dir "$DATA_DIR" --hostname "$NODE_NAME" \
        || die "Enrolment failed (see above). A token can be used once only: create a new one on the Coordinator."
    TOKEN=""
    log_success "Enrolled with ${COORDINATOR_URL}"
else
    log_info "Already enrolled: keeping ${DATA_DIR}/coordinator.json"
fi

# =============================================================================
# Step 7 — The nettrades-node system service (worker role)
# =============================================================================
log_step "Step 7: Installing the nettrades-node service"

# Memory cap for the unit (host safety, issue #172): total RAM minus 4 GiB,
# but never less than half the RAM, so a small machine still runs a worker.
# The same rule as the NODE engine (nettrades-netsvc/internal/hostsafety).
MEM_TOTAL_KB=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
MEM_TOTAL=$((MEM_TOTAL_KB * 1024))
MEM_KEPT=$((4 * 1024 * 1024 * 1024))
MEMORY_MAX=$((MEM_TOTAL - MEM_KEPT))
if [[ $MEMORY_MAX -lt $((MEM_TOTAL / 2)) ]]; then
    MEMORY_MAX=$((MEM_TOTAL / 2))
fi

# The firewall rule (#196): rpc-server has no authentication, so its ports
# accept only the Coordinator. The daemon doesn't start rpc-server without
# this rule, saved and loaded at boot (--persist), and checks it every 30
# seconds. It covers one port per GPU found, and at least 8, so a GPU added
# later is covered too.
FW_ALLOW="${RPC_ALLOW:-$COORD_IP}"
GPU_COUNT=0
if command -v nvidia-smi >/dev/null 2>&1; then
    GPU_COUNT=$((GPU_COUNT + $(nvidia-smi -L 2>/dev/null | grep -c '^GPU ' || true)))
fi
for f in /sys/class/drm/card[0-9]*/device/vendor; do
    [[ -f "$f" && "$(cat "$f" 2>/dev/null)" == "0x1002" ]] && GPU_COUNT=$((GPU_COUNT + 1))
done
FW_COUNT=$(( GPU_COUNT > 8 ? GPU_COUNT : 8 ))
(( FW_COUNT <= 64 )) || FW_COUNT=64
"$NODE_BIN" firewall apply --allow "$FW_ALLOW" --rpc-port "$RPC_PORT" --count "$FW_COUNT" --persist \
    || die "The firewall rule for rpc-server could not be set (nftables): the worker would not start without it."
log_success "Firewall: rpc-server ports ${RPC_PORT}+${FW_COUNT} admit only ${FW_ALLOW}"

WG_AFTER=""
[[ -n "$WG_CONFIG_FILE" ]] && WG_AFTER=" wg-quick@${WG_IFACE}.service"
HSA_LINE=""
[[ -n "$HSA_OVERRIDE" ]] && HSA_LINE="Environment=HSA_OVERRIDE_GFX_VERSION=${HSA_OVERRIDE}"

cat > /etc/systemd/system/nettrades-node.service <<EOF
[Unit]
Description=NETTRADES NODE daemon (GPU worker)
After=network-online.target${WG_AFTER}
Wants=network-online.target${WG_AFTER}

[Service]
Type=simple
# Root, so the daemon can set the firewall rule that admits only the
# Coordinator (#196); each rpc-server runs as ${RPC_USER}. The API token
# lives in the data folder (0700): the computer has no keychain for a
# service.
ExecStart=${NODE_BIN} run --role worker --data-dir ${DATA_DIR} --token-file ${DATA_DIR}/api-token --rpc-host ${RPC_HOST} --rpc-port ${RPC_PORT} --rpc-bin /usr/local/bin/rpc-server --rpc-account ${RPC_USER} --rpc-allow ${FW_ALLOW}
Restart=always
RestartSec=10
UMask=0077
# rpc-server keeps received tensors here, so a reconnecting Coordinator
# needn't send the model again.
Environment=LLAMA_CACHE=${RPC_CACHE_DIR}
${HSA_LINE}
LimitNOFILE=65535

# Host safety (issue #172): the daemon and its rpc-server workers share this
# unit's limits. They are stopped before the desktop when memory runs out
# (OOMScoreAdjust), cannot take the memory the operating system needs
# (MemoryMax = RAM - 4 GiB, at least half the RAM), and run at low CPU
# priority so the computer stays usable (Nice, CPUWeight; default is 100).
OOMScoreAdjust=500
MemoryMax=${MEMORY_MAX}
Nice=10
CPUWeight=50

# On stop the daemon tells the Coordinator it is draining, so new work goes
# elsewhere, keeps rpc-server running up to --drain-seconds (default 30) for
# work already on it, then stops its rpc-servers (nettrades-netsvc/drain.go).
# 90 s covers the drain and the rest of the stop.
KillSignal=SIGTERM
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
EOF
chmod 0644 /etc/systemd/system/nettrades-node.service

systemctl daemon-reload
systemctl enable nettrades-node.service >/dev/null
systemctl restart nettrades-node.service
log_success "nettrades-node.service started"

# =============================================================================
# Step 8 — Wait for the first signed heartbeat
# =============================================================================
# The daemon's /health (no token needed, loopback only) reports the
# Coordinator link: last_ok is set once the Coordinator has accepted a
# signed heartbeat.
log_step "Step 8: Waiting for the Coordinator to accept a heartbeat"
HEARTBEAT_OK=false
for _ in $(seq 1 30); do
    if curl -fsS --max-time 3 http://127.0.0.1:47800/health 2>/dev/null \
        | jq -e '.coordinator.last_ok // empty | select(. != "" and (startswith("0001-") | not))' >/dev/null 2>&1; then
        HEARTBEAT_OK=true
        break
    fi
    sleep 2
done

echo ""
if [[ "$HEARTBEAT_OK" == "true" ]]; then
    echo -e "${GREEN}${BOLD}══════════════════════════════════════════════════════════════════${NC}"
    echo -e "${GREEN}${BOLD}  GPU worker installed: the Coordinator accepts its heartbeats${NC}"
    echo -e "${GREEN}${BOLD}══════════════════════════════════════════════════════════════════${NC}"
else
    log_warning "No heartbeat accepted within 60 seconds. The service keeps trying; check:"
    log_info "  journalctl -u nettrades-node -n 50"
    log_info "  curl -s http://127.0.0.1:47800/health | jq .coordinator"
fi
echo ""
echo "Hardware:"
echo "  NVIDIA:  ${HAS_NVIDIA}"
echo "  AMD:     ${HAS_AMD}    gfx targets: ${AMD_GFX_TARGETS:-none}"
echo "  Intel:   ${HAS_INTEL}"
echo "  Backends built: ${CMAKE_BACKEND_FLAGS:-(existing build)}"
echo ""
echo "Useful commands:"
echo "  systemctl status nettrades-node"
echo "  journalctl -u nettrades-node -f"
echo "  curl -s http://127.0.0.1:47800/health | jq .coordinator"
[[ "$HEARTBEAT_OK" == "true" ]]
