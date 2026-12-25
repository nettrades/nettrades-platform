#!/bin/bash
# =============================================================================
# FILE: scripts/phase-system.sh
# =============================================================================
# PURPOSE:
#   Phase 0: System Preparation & Security Hardening.
#   This phase prepares the host system for NETTRADES deployment by:
#   - Installing system dependencies (Docker, Docker Compose, GPU drivers)
#   - Configuring firewall (UFW/iptables)
#   - Setting up a WireGuard VPN server for administrative access
#   - Hardening SSH (disable root login, key-only auth globally,
#     but allow password auth from the VPN subnet)
#   - Installing fail2ban
#   - Configuring system limits for high-performance workloads
#   - Enabling gVisor runtime for container isolation (if on Kubernetes)
#   - Installing Node.js and npm for the Electron Launcher
#   - Ensuring port 80 is open for Let's Encrypt
#   - Multi-vendor GPU driver support (NVIDIA, AMD, Intel)
#   - Installing python3-venv for virtual environment creation
#   - Installing xdg-utils for the Electron launcher to open URLs
#
#   It is idempotent and safe to re-run.
#
# USAGE:
#   ./phase-system.sh [--auto] [--force]
# =============================================================================

set -euo pipefail

# -----------------------------------------------------------------------------
# Source shared libraries
# -----------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/lib/colors.sh"
source "$SCRIPT_DIR/lib/logging.sh"
source "$SCRIPT_DIR/lib/common.sh"
source "$SCRIPT_DIR/lib/node-version.sh"
source "$SCRIPT_DIR/lib/apt-repo.sh"

# -----------------------------------------------------------------------------
# Parse arguments
# -----------------------------------------------------------------------------
AUTO="${AUTO:-false}"
FORCE="${FORCE:-false}"
PER_USER="${PER_USER:-false}"
export PER_USER

# -----------------------------------------------------------------------------
# Production Safety Check
# -----------------------------------------------------------------------------
confirm_force_production "0"

# -----------------------------------------------------------------------------
# Phase marker
# -----------------------------------------------------------------------------
if phase_completed 0; then
    log_warning "Phase 0 already completed. Use --force to re-run."
    exit 0
fi

# -----------------------------------------------------------------------------
# Detect OS & Platform
# -----------------------------------------------------------------------------
OS=$(detect_os)
PLATFORM=$(detect_platform)
log_info "Detected OS: $OS"
log_info "Detected platform: $PLATFORM"

if [[ "$OS" != "linux" ]]; then
    log_warning "Phase 0 is primarily designed for Linux. Some steps may not work on $OS."
    if [[ "$AUTO" != true ]]; then
        read -rp "Continue anyway? (y/N): " continue_anyway
        if [[ ! "$continue_anyway" =~ ^[Yy]$ ]]; then
            exit 1
        fi
    fi
fi

# -----------------------------------------------------------------------------
# 1. Install Docker (cross-platform)
# -----------------------------------------------------------------------------

# install_docker_packages PACKAGE...
# Installs packages from Docker's repository; stops the phase with the reason
# and the next step when that fails.
install_docker_packages() {
    sudo apt-get update -qq
    # What reading the repository's key needs, on a minimal system.
    sudo apt-get install -y --no-install-recommends ca-certificates curl gpg
    if ! nettrades_add_docker_repository; then
        exit 1
    fi
    if ! sudo apt-get update -qq || ! sudo apt-get install -y "$@"; then
        log_error "Docker could not be installed from https://download.docker.com (see the messages above)."
        log_error "Check that this computer can reach that address, or install Docker yourself"
        log_error "(https://docs.docker.com/engine/install/), then run the same command again."
        exit 1
    fi
}

install_docker() {
    if command -v docker &>/dev/null; then
        log_success "Docker already installed"
        return
    fi
    log_info "Installing Docker..."
    case "$PLATFORM" in
        linux|wsl)
            # From Docker's own signed repository, so apt checks every
            # package now and updates it later. The major version is not
            # pinned: Docker fixes only its latest release.
            install_docker_packages docker-ce docker-ce-cli containerd.io \
                docker-buildx-plugin docker-compose-plugin
            sudo usermod -aG docker "$USER"
            log_success "Docker installed"
            ;;
        macos)
            log_info "Please install Docker Desktop for macOS from https://www.docker.com/products/docker-desktop"
            log_info "After installation, ensure Docker is running and the CLI is in PATH."
            if [[ "$AUTO" != true ]]; then
                read -r -p "Press Enter after Docker is installed and running..."
            fi
            ;;
        *)
            log_error "Unsupported platform for automatic Docker installation."
            exit 1
            ;;
    esac
}

# -----------------------------------------------------------------------------
# 2. Install Docker Compose
# -----------------------------------------------------------------------------
install_docker_compose() {
    if docker compose version &>/dev/null; then
        log_success "Docker Compose already installed"
        return
    fi
    log_info "Installing Docker Compose..."
    case "$PLATFORM" in
        linux|wsl)
            install_docker_packages docker-compose-plugin
            log_success "Docker Compose plugin installed"
            ;;
        macos)
            log_info "Docker Compose is included with Docker Desktop."
            log_info "Please ensure Docker Desktop is running."
            ;;
        *)
            log_error "Unsupported platform for automatic Docker Compose installation."
            exit 1
            ;;
    esac
}

# -----------------------------------------------------------------------------
# 3. Python and pip (platform-specific)
# -----------------------------------------------------------------------------
install_python() {
    if command -v python3 &>/dev/null; then
        local py_version
        py_version=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")') || true
        if [[ "$(printf '%s\n' "3.10" "$py_version" | sort -V | head -n1)" != "3.10" ]]; then
            log_error "Python $py_version detected. Need 3.10+."
            # Attempt to install Python 3.12 on macOS
            if [[ "$PLATFORM" == "macos" ]]; then
                if command -v brew &>/dev/null; then
                    log_info "Installing Python 3.12 via Homebrew..."
                    brew install python@3.12
                    export PATH="/usr/local/opt/python@3.12/bin:$PATH"
                    # Re-check version after installation
                    local new_version
                    new_version=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")') || true
                    if [[ "$(printf '%s\n' "3.10" "$new_version" | sort -V | head -n1)" != "3.10" ]]; then
                        log_error "Python $new_version still detected after installation. Please install Python 3.12 manually."
                        exit 1
                    fi
                    log_success "Python $new_version installed successfully."
                    return
                else
                    log_error "Homebrew not found. Please install Python 3.12 manually."
                    exit 1
                fi
            else
                exit 1
            fi
        fi
        log_success "Python $py_version detected."
    else
        log_info "Installing Python 3..."
        case "$PLATFORM" in
            linux|wsl)
                sudo apt-get update -qq
                sudo apt-get install -y python3 python3-pip python3-venv
                ;;
            macos)
                if command -v brew &>/dev/null; then
                    brew install python@3.12
                else
                    log_error "Homebrew not found. Please install Python manually."
                    exit 1
                fi
                ;;
            *)
                log_error "Unsupported platform for automatic Python installation."
                exit 1
                ;;
        esac
    fi
}


# -----------------------------------------------------------------------------
# 1. Install Docker
# -----------------------------------------------------------------------------
log_step "Checking Docker installation..."
install_docker

# -----------------------------------------------------------------------------
# 2. Install Docker Compose (standalone) & (plugin)
# -----------------------------------------------------------------------------
log_step "Checking Docker Compose installation..."
install_docker_compose

# -----------------------------------------------------------------------------
# 3. Check Python and pip
# -----------------------------------------------------------------------------
log_step "Checking Python and pip installation..."
install_python

# Check pip3 – use apt for Ubuntu/Debian
if ! command -v pip3 &>/dev/null; then
    log_warning "pip3 not found. Installing via apt..."
    if [[ "$OS" == "linux" ]]; then
        sudo apt-get update -qq
        sudo apt-get install -y python3-pip
        log_success "pip3 installed via apt"
    else
        log_error "Please install pip3 manually for $OS"
        exit 1
    fi
else
    log_success "pip3 already installed"
fi

# -----------------------------------------------------------------------------
# 3.5 Install python3-venv (required for virtual environment creation)
# -----------------------------------------------------------------------------
log_step "Checking python3-venv installation..."

# Check if venv and ensurepip are available
VENV_OK=false
if python3 -c "import venv; import ensurepip" &>/dev/null; then
    VENV_OK=true
    log_success "python3-venv already installed (venv and ensurepip available)"
fi

if [ "$VENV_OK" != true ]; then
    log_info "python3-venv or ensurepip missing – installing..."
    if [[ "$OS" == "linux" ]]; then
        # Try installing the versioned package first (Ubuntu 24.04+)
        if apt-cache show python3.12-venv &>/dev/null; then
            sudo apt-get update -qq
            sudo apt-get install -y python3.12-venv
        else
            # Fallback to generic python3-venv
            sudo apt-get update -qq
            sudo apt-get install -y python3-venv
        fi
        # Verify after installation
        if python3 -c "import venv; import ensurepip" &>/dev/null; then
            log_success "python3-venv installed successfully"
        else
            log_error "python3-venv installation failed – please install manually:"
            log_info "  apt install python3.12-venv"
            exit 1
        fi
    else
        log_warning "Please install python3-venv manually for $OS"
    fi
fi

# -----------------------------------------------------------------------------
# 4. Install Node.js and npm (for the Electron Launcher)
# -----------------------------------------------------------------------------
log_step "Checking Node.js and npm installation..."

# The Launcher needs Node.js $NETTRADES_NODE_MIN or later (lib/node-version.sh,
# the same value as launcher/package.json "engines"). A missing or older
# Node.js (Ubuntu 24.04's own package is 18) is replaced with Node.js
# $NETTRADES_NODE_MAJOR from NodeSource's apt repository. The repository is
# added with its signing key, as Docker's is above, so apt checks every
# package; no downloaded script is run as root.
NODE_VERSION=""
if command -v node &>/dev/null; then
    NODE_VERSION=$(node --version 2>/dev/null || true)
fi
if [[ -n "$NODE_VERSION" ]] && node_version_ok "$NODE_VERSION" && command -v npm &>/dev/null; then
    log_success "Node.js ${NODE_VERSION#v} already installed (${NETTRADES_NODE_MIN} or later needed)"
elif [[ "$OS" == "linux" ]] && command -v apt-get &>/dev/null; then
    if [[ -n "$NODE_VERSION" ]]; then
        log_info "Node.js ${NODE_VERSION#v} is older than ${NETTRADES_NODE_MIN}: installing Node.js ${NETTRADES_NODE_MAJOR}..."
    else
        log_info "Installing Node.js ${NETTRADES_NODE_MAJOR}..."
    fi
    sudo install -m 0755 -d /etc/apt/keyrings
    if ! sudo curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key -o /etc/apt/keyrings/nodesource.asc; then
        log_error "Could not download the NodeSource signing key. Check the network and re-run this phase."
        exit 1
    fi
    sudo chmod a+r /etc/apt/keyrings/nodesource.asc
    echo "deb [signed-by=/etc/apt/keyrings/nodesource.asc] https://deb.nodesource.com/node_${NETTRADES_NODE_MAJOR}.x nodistro main" |
        sudo tee /etc/apt/sources.list.d/nodesource.list >/dev/null
    # Prefer NodeSource's nodejs over Ubuntu's older one.
    printf 'Package: nodejs\nPin: origin deb.nodesource.com\nPin-Priority: 600\n' |
        sudo tee /etc/apt/preferences.d/nodesource >/dev/null
    sudo apt-get update -qq
    sudo apt-get install -y nodejs
    NODE_VERSION=$(node --version 2>/dev/null || true)
    if ! node_version_ok "$NODE_VERSION"; then
        log_error "Node.js ${NODE_VERSION:-is missing} after the install; ${NETTRADES_NODE_MIN} or later is needed."
        exit 1
    fi
    log_success "Node.js ${NODE_VERSION#v} installed"
else
    log_warning "Install Node.js ${NETTRADES_NODE_MIN} or later for $OS (found: ${NODE_VERSION:-none})"
    log_info "Visit: https://nodejs.org/en/download/"
fi

# Verify npm is available
if command -v npm &>/dev/null; then
    NPM_VERSION=$(npm --version)
    log_success "npm $NPM_VERSION available"
else
    if [[ "$OS" == "linux" ]]; then
        sudo apt-get install -y npm
    else
        log_warning "npm not found. Please install npm manually."
    fi
fi

# -----------------------------------------------------------------------------
# 5. Multi-vendor GPU driver installation
# -----------------------------------------------------------------------------
# Detect GPU vendor using functions from common.sh (ensure they exist)
# Fallback definitions if not already present
if ! type detect_gpu_vendor &>/dev/null; then
    # Define minimal fallback for detect_gpu_vendor
    detect_gpu_vendor() {
        if command -v nvidia-smi &>/dev/null && nvidia-smi &>/dev/null; then
            echo "nvidia"
        elif command -v rocminfo &>/dev/null && rocminfo &>/dev/null; then
            echo "amd"
        elif command -v clinfo &>/dev/null && clinfo &>/dev/null; then
            # Check if Intel GPU
            if grep -qi "intel" < <(clinfo 2>/dev/null); then
                echo "intel"
            else
                echo "other"
            fi
        else
            echo "none"
        fi
    }
fi

GPU_VENDOR=$(detect_gpu_vendor)
log_info "Detected GPU vendor: $GPU_VENDOR"

case "$GPU_VENDOR" in
    nvidia)
        log_success "NVIDIA GPU detected: $(get_gpu_name)"
        log_step "Checking NVIDIA drivers..."
        if ! nvidia-smi &>/dev/null; then
            log_info "Installing NVIDIA drivers..."
            if [[ "$OS" == "linux" ]]; then
                sudo apt-get update
                # For headless compute servers (like the DL580 V100), we MUST 
                # install the -server branch of the driver.
                sudo apt-get install -y nvidia-driver-550-server
            else
                log_warning "Please install NVIDIA drivers manually for $OS"
            fi
        else
            log_success "NVIDIA drivers already installed"
        fi

        # -----------------------------------------------------------------
        # Install NVIDIA Container Toolkit using the official method
        # -----------------------------------------------------------------
        log_step "Installing NVIDIA Container Toolkit..."

        # Check if already installed
        if command -v nvidia-container-toolkit &>/dev/null; then
            log_success "nvidia-container-toolkit already installed"
        else
            log_info "Adding NVIDIA Container Toolkit repository..."
            # Set up the repository and GPG key
            curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg \
                && curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
                sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
                sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list

            sudo apt-get update -qq
            sudo apt-get install -y nvidia-container-toolkit
            log_success "nvidia-container-toolkit installed"
        fi

        # Tell Docker about the GPU. Docker is restarted for it, which stops
        # every running container for a moment, so only when it is needed.
        if grep -q '"nvidia"' < <(docker_cmd info --format '{{json .Runtimes}}' 2>/dev/null); then
            log_success "Docker already knows the NVIDIA runtime"
        else
            log_info "Configuring NVIDIA Container Toolkit runtime..."
            sudo nvidia-ctk runtime configure --runtime=docker
            sudo systemctl restart docker || sudo service docker restart
            log_success "NVIDIA Container Toolkit configured"
        fi

        # =========================================================================
        # AUTOMATED VERIFICATION: Ensure Docker can actually see the GPU
        # =========================================================================
        log_step "Verifying GPU passthrough to Docker..."
        log_info "Running nvidia-smi in a container (the first time, its image is downloaded)..."
        if docker_says="$(nettrades_gpu_in_docker)"; then
            log_success "Containers can use the GPU: $(get_gpu_name)"
        else
            log_error "A container could not use the NVIDIA GPU. Docker answered:"
            printf '%s\n' "$docker_says"
            log_error "If the message is about the GPU or the NVIDIA runtime, restart Docker (sudo systemctl restart docker;"
            log_error "on WSL2 also: wsl --shutdown in a Windows PowerShell), then run the same command again."
            exit 1
        fi
        ;;

    amd)
        log_success "AMD GPU detected"
        log_step "Checking AMD ROCm drivers..."
        # Check if ROCm is already installed by looking for rocminfo
        if ! command -v rocminfo &>/dev/null || ! rocminfo &>/dev/null; then
            log_info "Installing AMD ROCm drivers..."
            if [[ "$OS" == "linux" ]]; then
                # Add ROCm repository for Ubuntu 24.04 (noble)
                # Official instructions: https://rocm.docs.amd.com/en/latest/deploy/linux/install.html
                wget -q -O - https://repo.radeon.com/rocm/rocm.gpg.key | sudo apt-key add -
                echo "deb [arch=amd64] https://repo.radeon.com/rocm/apt/latest ubuntu main" | sudo tee /etc/apt/sources.list.d/rocm.list
                sudo apt-get update
                # Install ROCm core packages (hip, rocminfo, rocm-libs, etc.)
                # Also install amdgpu-dkms for kernel module
                sudo apt-get install -y rocm-hip-libraries rocm-device-libs rocm-libs rocminfo amdgpu-dkms
                # Add user to video and render groups for GPU access
                sudo usermod -a -G video,render "$USER"
                log_success "AMD ROCm drivers installed"
                log_warning "A system reboot is recommended to load the AMD GPU kernel modules."
            else
                log_warning "Please install AMD ROCm drivers manually for $OS"
            fi
        else
            log_success "AMD ROCm drivers already installed"
        fi
        ;;

    intel)
        log_success "Intel GPU detected"
        log_step "Checking Intel GPU drivers..."
        # Check for Intel GPU driver presence (clinfo or intel-gpu-tools)
        if ! command -v intel_gpu_top &>/dev/null; then
            log_info "Installing Intel GPU drivers..."
            if [[ "$OS" == "linux" ]]; then
                # Install Intel GPU drivers: intel-gpu-tools, intel-opencl-icd, and compute runtime
                sudo apt-get update
                sudo apt-get install -y intel-gpu-tools intel-opencl-icd intel-compute-runtime
                log_success "Intel GPU drivers installed"
            else
                log_warning "Please install Intel GPU drivers manually for $OS"
            fi
        else
            log_success "Intel GPU drivers already installed"
        fi
        ;;

    none|*)
        log_info "No supported GPU detected – skipping GPU driver installation"
        ;;
esac

# -----------------------------------------------------------------------------
# 6. Firewall configuration (UFW) 
# -----------------------------------------------------------------------------
log_step "Configuring firewall..."
if command -v ufw &>/dev/null; then
    # Enable UFW if not active
    if ! grep -q "active" < <(ufw status); then
        log_info "Enabling UFW firewall..."
        sudo ufw --force enable
    else
        log_success "UFW firewall already active"
    fi

    # Ensure all required rules exist (idempotent)
    sudo ufw allow 22/tcp comment 'SSH (main)' 2>/dev/null || true
    sudo ufw allow 80/tcp comment 'HTTP' 2>/dev/null || true
    sudo ufw allow 443/tcp comment 'HTTPS' 2>/dev/null || true
    sudo ufw allow 51820/udp comment 'WireGuard (internal)' 2>/dev/null || true
    sudo ufw allow 51821/udp comment 'WireGuard (admin VPN)' 2>/dev/null || true
    log_success "UFW rules ensured"
else
    log_warning "UFW not found – skipping firewall configuration"
fi

# -----------------------------------------------------------------------------
# Ensure port 80 is open for Let's Encrypt challenge
# -----------------------------------------------------------------------------
log_step "Ensuring port 80 is open for Let's Encrypt challenge..."
if command -v ufw &>/dev/null; then
    if ! grep -q "80/tcp" < <(ufw status); then
        log_warning "Port 80 not allowed in UFW. Adding..."
        sudo ufw allow 80/tcp
    else
        log_success "Port 80 allowed in UFW"
    fi
fi
# Also check if something else is blocking (like iptables)
if command -v iptables &>/dev/null; then
    if ! grep -q "dpt:80" < <(sudo iptables -L INPUT -n 2>/dev/null); then
        sudo iptables -I INPUT -p tcp --dport 80 -j ACCEPT
        log_success "Added iptables rule for port 80"
    fi
fi

# -----------------------------------------------------------------------------
# 7. SSH Key Setup – Guide the user to create a key before hardening
# -----------------------------------------------------------------------------
log_step "Setting up SSH keys for secure access..."

# Use sudo for all operations on /root/.ssh
sudo mkdir -p /root/.ssh
sudo chmod 700 /root/.ssh

# =============================================================================
# FIX: Check if SSH key already exists and skip interactive prompt in --auto mode
# =============================================================================
SSH_KEY_EXISTS=false
if [[ -f /root/.ssh/id_ed25519.pub ]] || [[ -f /root/.ssh/id_rsa.pub ]]; then
    SSH_KEY_EXISTS=true
fi

add_public_key() {
    local key="$1"
    echo "$key" | sudo tee -a /root/.ssh/authorized_keys > /dev/null
    sudo chmod 600 /root/.ssh/authorized_keys
    log_success "Public key added to authorized_keys"
}

# If keys already exist and we're in --auto mode, just use them
if [[ "$SSH_KEY_EXISTS" == true ]] && [[ "$AUTO" == true ]]; then
    log_info "SSH key already exists. Skipping key generation (auto mode)."
    # Add existing key to authorized_keys if not already present
    if [[ -f /root/.ssh/id_ed25519.pub ]]; then
        if ! sudo grep -q -f /root/.ssh/id_ed25519.pub /root/.ssh/authorized_keys 2>/dev/null; then
            sudo cat /root/.ssh/id_ed25519.pub | sudo tee -a /root/.ssh/authorized_keys > /dev/null
            sudo chmod 600 /root/.ssh/authorized_keys
            log_success "Existing SSH key added to authorized_keys"
        fi
    elif [[ -f /root/.ssh/id_rsa.pub ]]; then
        if ! sudo grep -q -f /root/.ssh/id_rsa.pub /root/.ssh/authorized_keys 2>/dev/null; then
            sudo cat /root/.ssh/id_rsa.pub | sudo tee -a /root/.ssh/authorized_keys > /dev/null
            sudo chmod 600 /root/.ssh/authorized_keys
            log_success "Existing SSH key added to authorized_keys"
        fi
    fi
    # Skip the interactive prompt
    PUB_KEY_FILE=""
else
    # Check for existing public key
    PUB_KEY_FILE=""
    if [[ -f /root/.ssh/id_ed25519.pub ]]; then
        PUB_KEY_FILE="/root/.ssh/id_ed25519.pub"
    elif [[ -f /root/.ssh/id_rsa.pub ]]; then
        PUB_KEY_FILE="/root/.ssh/id_rsa.pub"
    fi

    if [[ -n "$PUB_KEY_FILE" ]]; then
        log_info "Found existing public key: $PUB_KEY_FILE"
        if ! sudo grep -q -f "$PUB_KEY_FILE" /root/.ssh/authorized_keys 2>/dev/null; then
            sudo cat "$PUB_KEY_FILE" | sudo tee -a /root/.ssh/authorized_keys > /dev/null
            sudo chmod 600 /root/.ssh/authorized_keys
            log_success "Existing public key added to authorized_keys"
        else
            log_success "Public key already in authorized_keys"
        fi
    else
        log_warning "No SSH public key found in /root/.ssh/"

        if [[ "$AUTO" == true ]]; then
            # No key is created in auto mode: a key made here, without a
            # passphrase, would sit on this server, and nobody asked for it.
            # Section 12 keeps password sign-in on port 22 until someone has
            # a key (ssh_login_key_present).
            log_warning "Auto mode: no SSH key was created. Add your public key to ~/.ssh/authorized_keys of your sign-in user,"
            log_warning "then re-run Phase 0 with --force to make port 22 key-only."
        else
            echo ""
            echo "To avoid being locked out after SSH hardening, you need an SSH key."
            echo "Options:"
            echo "  1) Generate a new SSH key pair now (recommended)"
            echo "  2) Paste an existing public key from your local machine"
            echo "  3) Skip (not recommended – you may lose SSH access)"
            read -rp "Choose 1, 2, or 3: " key_choice

            case "$key_choice" in
                1)
                    log_info "Generating a new Ed25519 SSH key pair..."
                    log_info "You will be asked for a passphrase – you can leave it empty for convenience."
                    sudo ssh-keygen -t ed25519 -C "root@$(hostname)" -f /root/.ssh/id_ed25519
                    sudo cat /root/.ssh/id_ed25519.pub | sudo tee -a /root/.ssh/authorized_keys > /dev/null
                    sudo chmod 600 /root/.ssh/authorized_keys
                    log_success "New key generated and added to authorized_keys"
                    echo ""
                    echo "Your new public key is:"
                    sudo cat /root/.ssh/id_ed25519.pub
                    echo ""
                    echo "Save this key on your local machine if you need it elsewhere."
                    ;;
                2)
                    echo "Paste your public SSH key (e.g., from ~/.ssh/id_ed25519.pub on your local machine):"
                    read -r user_key
                    if [[ -n "$user_key" ]]; then
                        add_public_key "$user_key"
                    else
                        log_error "No key provided. Skipping key setup."
                    fi
                    ;;
                3)
                    log_warning "Skipping SSH key setup. You may lose SSH access after hardening."
                    ;;
                *)
                    log_error "Invalid choice. Skipping SSH key setup."
                    ;;
            esac
        fi
    fi
fi

# -----------------------------------------------------------------------------
# 8. OpenSSH server, and removal of the earlier rescue listener
# -----------------------------------------------------------------------------
# Phase 0 runs one SSH service: port 22 (section 12). Earlier versions also
# ran a second sshd on port 2222 ("ssh-rescue"); on a machine that has it,
# it is stopped and removed here, with its UFW rule. Rescue access is the
# WireGuard admin VPN (section 10): port 22 accepts password sign-in from
# the admin network (10.10.10.0/24) only.
log_step "Checking the OpenSSH server..."

if ! command -v sshd &>/dev/null; then
    log_info "OpenSSH server not found. Installing..."
    sudo apt-get update -qq
    sudo apt-get install -y openssh-server
    log_success "OpenSSH server installed"
fi

# Create /run/sshd if it doesn't exist (needed on WSL)
if [[ ! -d /run/sshd ]]; then
    sudo mkdir -p /run/sshd
    sudo chmod 755 /run/sshd
    log_success "Created /run/sshd directory"
fi

if [[ -f /etc/systemd/system/ssh-rescue.service || -f /etc/ssh/sshd_config_rescue ]]; then
    log_info "Removing the rescue SSH listener set up by an earlier version..."
    sudo systemctl disable --now ssh-rescue.service 2>/dev/null || true
    sudo rm -f /etc/systemd/system/ssh-rescue.service
    sudo rm -f /etc/ssh/sshd_config_rescue
    sudo systemctl daemon-reload 2>/dev/null || true
    # One started by hand, without systemd, by an earlier version.
    sudo pkill -f "sshd.*sshd_config_rescue" 2>/dev/null || true
    log_success "Rescue SSH listener removed"
fi
if command -v ufw &>/dev/null && grep -q '^2222/tcp' < <(sudo ufw status 2>/dev/null); then
    sudo ufw delete allow 2222/tcp >/dev/null 2>&1 || true
    log_success "UFW rule for the rescue SSH port removed"
fi

# -----------------------------------------------------------------------------
# 9. Install WireGuard tools (if not already present)
# -----------------------------------------------------------------------------
log_step "Installing WireGuard tools..."
if ! command -v wg &>/dev/null; then
    if [[ "$OS" == "linux" ]]; then
        sudo apt-get update -qq
        # The kernel has WireGuard built in (since 5.6). Without
        # --no-install-recommends, Ubuntu 22.04 and Debian 12 add a whole
        # kernel and boot loader on a computer that has no distribution
        # kernel (WSL2, containers, many virtual servers). iptables is the
        # one recommended package the tunnels use, so it is named here.
        sudo apt-get install -y --no-install-recommends wireguard-tools iptables
        log_success "WireGuard tools installed"
    else
        log_warning "Please install wireguard-tools manually for $OS"
    fi
else
    log_success "WireGuard tools already installed"
fi

# -----------------------------------------------------------------------------
# 10. WireGuard Admin VPN Server (with per-user fallback)
# -----------------------------------------------------------------------------
log_step "Setting up WireGuard admin VPN server..."

# Detect the primary network interface
PRIMARY_IFACE=$(ip route | grep default | awk '{print $5}' | head -1)
if [[ -z "$PRIMARY_IFACE" ]]; then
    PRIMARY_IFACE="eth0"
fi
log_info "Detected primary network interface: $PRIMARY_IFACE"

# Determine installation mode
if [[ "$PER_USER" == true ]]; then
    # Per-user mode: store config in home directory
    WG_ADMIN_DIR="${HOME}/.nettrades/wireguard/admin"
    mkdir -p "$WG_ADMIN_DIR"
    log_info "Per-user mode: storing WireGuard config in ${WG_ADMIN_DIR}"
else
    WG_ADMIN_DIR="/etc/wireguard/admin"
    # Ensure directory exists with correct permissions
    sudo mkdir -p "$WG_ADMIN_DIR"
    sudo chmod 755 "$WG_ADMIN_DIR"
    # If we're not root, try to set ownership to current user (for later file creation)
    if [[ "$USER" != "root" ]]; then
        sudo chown "$USER:$USER" "$WG_ADMIN_DIR" 2>/dev/null || true
    fi
fi

# Generate keys if missing – using sudo bash -c for permission safety
if [[ ! -f "$WG_ADMIN_DIR/privatekey" ]]; then
    if [[ "$PER_USER" == true ]]; then
        wg genkey | tee "$WG_ADMIN_DIR/privatekey" | wg pubkey > "$WG_ADMIN_DIR/publickey"
    else
        sudo mkdir -p "$WG_ADMIN_DIR"
        sudo chmod 755 "$WG_ADMIN_DIR"
        sudo bash -c "wg genkey | tee $WG_ADMIN_DIR/privatekey > /dev/null"
        sudo bash -c "wg pubkey < $WG_ADMIN_DIR/privatekey | tee $WG_ADMIN_DIR/publickey > /dev/null"
        sudo chmod 600 "$WG_ADMIN_DIR/privatekey" "$WG_ADMIN_DIR/publickey"
    fi
    log_success "WireGuard keys generated"
else
    log_success "WireGuard keys already exist"
fi

# Determine architecture for wireguard-go download
ARCH=$(uname -m)
case "$ARCH" in
    x86_64)  WG_GO_ARCH="amd64" ;;
    aarch64|arm64) WG_GO_ARCH="arm64" ;;
    armv7l)  WG_GO_ARCH="armv7" ;;
    *)       WG_GO_ARCH="amd64" ;;  # fallback
esac

# Check if WireGuard kernel module is available
WG_MODULE_AVAILABLE=false
if modprobe wireguard 2>/dev/null || grep -q wireguard < <(lsmod) || [[ -d "/sys/module/wireguard" ]]; then
    WG_MODULE_AVAILABLE=true
    log_info "WireGuard kernel module available"
else
    log_warning "WireGuard kernel module not available"
fi

if [[ "$WG_MODULE_AVAILABLE" == true ]]; then
    # Use kernel WireGuard
    log_info "Using kernel WireGuard module"

    # Create wg0.conf – using sudo bash -c to handle heredoc safely
    if [[ ! -f "$WG_ADMIN_DIR/wg0.conf" ]]; then
        if [[ "$PER_USER" == true ]]; then
            cat > "$WG_ADMIN_DIR/wg0.conf" << EOF
[Interface]
PrivateKey = $(cat "$WG_ADMIN_DIR/privatekey")
ListenPort = 51821
EOF
        else
            PRIVKEY=$(sudo cat "$WG_ADMIN_DIR/privatekey")
            sudo bash -c "cat > $WG_ADMIN_DIR/wg0.conf" << EOF
[Interface]
PrivateKey = $PRIVKEY
ListenPort = 51821
EOF
            sudo chmod 600 "$WG_ADMIN_DIR/wg0.conf"
        fi
        log_success "wg0.conf created (kernel mode)"
    fi

    # Start WireGuard interface if not already up
    if ! ip link show wg0 &>/dev/null; then
        sudo ip link add wg0 type wireguard
        sudo wg setconf wg0 "$WG_ADMIN_DIR/wg0.conf"
        sudo ip addr add 10.10.10.1/24 dev wg0
        sudo ip link set wg0 up
        log_success "WireGuard interface wg0 created and started"
    else
        log_success "WireGuard interface wg0 already exists"
    fi
else
    # =========================================================================
    # Fallback to wireguard-go for users without kernel module
    # =========================================================================
    log_warning "WireGuard kernel module not available. Using userspace fallback."

    # Determine architecture for wireguard-go
    ARCH=$(uname -m)
    case "$ARCH" in
        x86_64)  WG_GO_ARCH="amd64" ;;
        aarch64|arm64) WG_GO_ARCH="arm64" ;;
        armv7l)  WG_GO_ARCH="armv7" ;;
        *)       WG_GO_ARCH="amd64" ;;
    esac

    if [[ "$PER_USER" == true ]]; then
        WG_GO_CMD="${HOME}/.local/bin/wireguard-go"
        mkdir -p "${HOME}/.local/bin"
    else
        WG_GO_CMD="/usr/local/bin/wireguard-go"
    fi

    # Try to install wireguard-go via apt first (more reliable on Ubuntu 24.04+)
    WG_GO_INSTALLED=false
    if command -v apt &>/dev/null; then
        log_info "Attempting to install wireguard-go via apt..."
        sudo apt-get update -qq
        if sudo apt-get install -y wireguard-go; then
            if [[ -f /usr/bin/wireguard-go ]]; then
                # -------- FIX: "Text file busy" guard ---------------------------
                # A previous run may have left wireguard-go running, holding an
                # open file handle on the target binary. `cp` then fails with
                # ETXTBSY. Kill any running instance and delete the target so
                # the copy always succeeds.
                sudo pkill -f "wireguard-go wg0" 2>/dev/null || true
                sudo ip link delete wg0 2>/dev/null || true
                sleep 1

                # Remove the old binary so `cp` creates a fresh inode.
                # Doing this instead of `cp` over a running binary avoids the
                # ETXTBSY race entirely on systems where the process respawns.
                if [[ -e "$WG_GO_CMD" ]]; then
                    sudo rm -f "$WG_GO_CMD"
                fi
                # ---------------------------------------------------------------

                if sudo cp /usr/bin/wireguard-go "$WG_GO_CMD" \
                   && sudo chmod +x "$WG_GO_CMD"; then
                    WG_GO_INSTALLED=true
                    log_success "wireguard-go installed from apt"
                else
                    log_warning "Failed to install wireguard-go binary at $WG_GO_CMD"
                fi
            fi
        fi
    fi

    # If apt failed, download from GitHub
    if [[ "$WG_GO_INSTALLED" != true ]]; then
        # Remove any old/broken binary
        if [[ -f "$WG_GO_CMD" ]]; then
            if ! "$WG_GO_CMD" --version &>/dev/null; then
                log_warning "Existing wireguard-go binary is broken. Removing..."
                if [[ "$PER_USER" == true ]]; then
                    rm -f "$WG_GO_CMD"
                else
                    sudo rm -f "$WG_GO_CMD"
                fi
            fi
        fi

        # Download wireguard-go if missing or broken
        if [[ ! -f "$WG_GO_CMD" ]]; then
            WG_GO_VERSION="0.0.20230223"
            WG_GO_URL="https://github.com/WireGuard/wireguard-go/releases/download/v${WG_GO_VERSION}/wireguard-go-linux-${WG_GO_ARCH}"
            log_info "Downloading wireguard-go for architecture: ${WG_GO_ARCH} from $WG_GO_URL"
            if [[ "$PER_USER" == true ]]; then
                curl -L -o "$WG_GO_CMD" "$WG_GO_URL"
                chmod +x "$WG_GO_CMD"
            else
                sudo curl -L -o "$WG_GO_CMD" "$WG_GO_URL"
                sudo chmod +x "$WG_GO_CMD"
            fi
            # Verify download
            if [[ ! -f "$WG_GO_CMD" ]] || [[ ! -x "$WG_GO_CMD" ]]; then
                log_error "wireguard-go download failed or binary is not executable."
                exit 1
            fi
            # Check file size (should be > 1MB)
            wg_size=$(stat -c%s "$WG_GO_CMD" 2>/dev/null || stat -f%z "$WG_GO_CMD" 2>/dev/null || echo 0)
            if [[ "$wg_size" -lt 100000 ]]; then
                log_error "Downloaded wireguard-go binary is too small ($wg_size bytes). Download failed."
                exit 1
            fi
            log_success "wireguard-go installed to $WG_GO_CMD"
        else
            log_success "wireguard-go already installed at $WG_GO_CMD"
        fi
    fi

    # Force recreate wg0.conf without Address line (remove old file first)
    if [[ "$PER_USER" == true ]]; then
        rm -f "$WG_ADMIN_DIR/wg0.conf"
        cat > "$WG_ADMIN_DIR/wg0.conf" << EOF
[Interface]
PrivateKey = $(cat "$WG_ADMIN_DIR/privatekey")
ListenPort = 51821
EOF
    else
        sudo rm -f "$WG_ADMIN_DIR/wg0.conf"
        PRIVKEY=$(sudo cat "$WG_ADMIN_DIR/privatekey")
        sudo bash -c "cat > $WG_ADMIN_DIR/wg0.conf" << EOF
[Interface]
PrivateKey = $PRIVKEY
ListenPort = 51821
EOF
        sudo chmod 600 "$WG_ADMIN_DIR/wg0.conf"
    fi
    log_success "wg0.conf created (userspace) without Address line"

    # Stop any existing wireguard-go process
    if pgrep -f "$WG_GO_CMD wg0" > /dev/null; then
        log_info "Stopping existing wireguard-go process..."
        sudo pkill -f "$WG_GO_CMD wg0" || true
        sleep 1
        # Remove existing wg0 interface if it exists
        if ip link show wg0 &>/dev/null; then
            sudo ip link delete wg0 || true
            sleep 1
        fi
    fi

    # Start wireguard-go daemon
    log_info "Starting wireguard-go daemon..."
    if [[ "$PER_USER" == true ]]; then
        "$WG_GO_CMD" wg0 &
    else
        sudo "$WG_GO_CMD" wg0 &
    fi
    sleep 3

    # Check if wg0 interface appeared
    if ! ip link show wg0 &>/dev/null; then
        log_error "wireguard-go failed to create wg0 interface. Check logs."
        # Show last few lines of dmesg for clues
        dmesg | tail -20
        exit 1
    fi

    # Configure the interface
    if [[ "$PER_USER" == true ]]; then
        wg setconf wg0 "$WG_ADMIN_DIR/wg0.conf"
        sudo ip addr add 10.10.10.1/24 dev wg0 2>/dev/null || true
        sudo ip link set wg0 up 2>/dev/null || true
    else
        sudo wg setconf wg0 "$WG_ADMIN_DIR/wg0.conf"
        sudo ip addr add 10.10.10.1/24 dev wg0 2>/dev/null || true
        sudo ip link set wg0 up 2>/dev/null || true
    fi
    log_success "wireguard-go started and configured"
fi

# -----------------------------------------------------------------------------
# 11. Install the WireGuard client management script
# -----------------------------------------------------------------------------
# /opt/nettrades/libexec holds the helpers the Launcher runs with sudo
# (#191). They and every folder above them are owned by root and writable by
# root only; the Launcher checks this before each run and never runs the
# copy in the repository checkout. /usr/local/bin keeps a copy for the
# command line.
if [[ -f "$SCRIPT_DIR/wireguard-manager.sh" ]]; then
    sudo install -d -o root -g root -m 0755 /opt/nettrades /opt/nettrades/libexec
    sudo install -o root -g root -m 0755 "$SCRIPT_DIR/wireguard-manager.sh" /opt/nettrades/libexec/wireguard-manager.sh
    sudo install -o root -g root -m 0755 "$SCRIPT_DIR/wireguard-manager.sh" /usr/local/bin/wireguard-manager.sh
    log_success "WireGuard manager script installed to /opt/nettrades/libexec and /usr/local/bin"
else
    log_warning "wireguard-manager.sh not found – skipping"
fi

# -----------------------------------------------------------------------------
# 12. SSH hardening (with self-test to prevent lockout)
# -----------------------------------------------------------------------------
# One SSH service, port 22. The settings are in
# /etc/ssh/sshd_config.d/00-nettrades.conf (scripts/lib/ssh-hardening.sh),
# read before every other sshd setting, so a file such as
# 50-cloud-init.conf can't change them:
#   - no root login, no password sign-in, at most 3 tries per connection;
#   - password sign-in only from the WireGuard admin VPN (10.10.10.0/24) and
#     this machine's own private LAN (ssh_password_networks).
# Before writing them, Phase 0 checks that the person running it can still
# sign in: if no user has a key and this session comes from outside those
# networks, it stops without changing SSH. After writing them, it checks
# the settings sshd actually uses (sshd -T) and restores the earlier ones
# if they differ.
log_step "Hardening SSH configuration (port 22)..."
# shellcheck source=lib/ssh-hardening.sh
source "$SCRIPT_DIR/lib/ssh-hardening.sh"

# ssh_login_key_present: true when a user other than root (root can't sign in
# over SSH) has at least one key in ~/.ssh/authorized_keys.
ssh_login_key_present() {
    local home f
    for home in /home/*; do
        f="$home/.ssh/authorized_keys"
        if sudo test -s "$f" && sudo grep -qE '^(ssh-|ecdsa-|sk-)' "$f"; then
            return 0
        fi
    done
    return 1
}
SSH_USER_KEY=false
if ssh_login_key_present; then
    SSH_USER_KEY=true
fi
# Password sign-in networks: the admin VPN and this machine's private LAN.
# NETTRADES_SSH_LAN_PASSWORDS=off allows the admin VPN only (for example on
# a VPS whose "LAN" is a cloud VPC subnet shared with other machines).
SSH_PASSWORD_NETS=$(ip -o -4 addr show scope global 2>/dev/null | ssh_password_networks)
SSH_SESSION_FROM=$(ssh_client_address)
if [[ "$SSH_USER_KEY" != true && -n "$SSH_SESSION_FROM" ]] \
        && ! address_in_networks "$SSH_SESSION_FROM" "$SSH_PASSWORD_NETS"; then
    log_error "No user on this machine has an SSH key, and this session comes from $SSH_SESSION_FROM."
    log_error "After hardening, password sign-in works only from $SSH_PASSWORD_NETS, so you would be locked out."
    log_error "Add your public key first (from your own computer: ssh-copy-id <user>@<this server>),"
    log_error "then re-run Phase 0 with --force. SSH was not changed."
    exit 1
fi
# Run from the console or cloud-init, with a key for root only: root login is
# turned off below, so that key stops working. Say so now, while the person
# can still add a key for a user before relying on remote access.
if [[ "$SSH_USER_KEY" != true ]] \
        && sudo test -s /root/.ssh/authorized_keys \
        && sudo grep -qE '^(ssh-|ecdsa-|sk-)' /root/.ssh/authorized_keys; then
    log_warning "Only root has an SSH key, and root login is being turned off: root's SSH key will stop working."
    log_warning "Add the key for a user (copy it to /home/<user>/.ssh/authorized_keys) to keep signing in with it."
fi

SSHD_DROPIN=/etc/ssh/sshd_config.d/00-nettrades.conf
sudo mkdir -p /etc/ssh/sshd_config.d
sudo cp /etc/ssh/sshd_config /etc/ssh/sshd_config.bak
SSHD_DROPIN_HAD=false
if [[ -f "$SSHD_DROPIN" ]]; then
    sudo cp "$SSHD_DROPIN" "$SSHD_DROPIN.bak"
    SSHD_DROPIN_HAD=true
fi
# ssh_restore: back to the settings from before this section.
ssh_restore() {
    sudo cp /etc/ssh/sshd_config.bak /etc/ssh/sshd_config
    if [[ "$SSHD_DROPIN_HAD" == true ]]; then
        sudo cp "$SSHD_DROPIN.bak" "$SSHD_DROPIN"
    else
        sudo rm -f "$SSHD_DROPIN"
    fi
    sudo systemctl restart ssh 2>/dev/null || sudo systemctl restart sshd 2>/dev/null || true
}

# sshd_config must read sshd_config.d (Ubuntu 22.04+ and Debian 12 do).
if ! sudo grep -qE '^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\.d/\*\.conf' /etc/ssh/sshd_config; then
    sudo sed -i '1i Include /etc/ssh/sshd_config.d/*.conf' /etc/ssh/sshd_config
fi
nettrades_sshd_dropin "$SSH_PASSWORD_NETS" | sudo tee "$SSHD_DROPIN" > /dev/null
sudo chmod 644 "$SSHD_DROPIN"

# Settings earlier versions wrote into sshd_config itself: the same values,
# and their admin VPN Match block, which the drop-in now holds.
sudo sed -i 's/^#PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sudo sed -i 's/^PermitRootLogin yes/PermitRootLogin no/' /etc/ssh/sshd_config
sudo sed -i 's/^PasswordAuthentication yes/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo sed -i '/^Match Address 10\.10\.10\.0\/24$/,/^Match All$/d' /etc/ssh/sshd_config

# Test SSH config before restart
if ! sudo sshd -t; then
    log_error "SSH config test failed. Restoring the earlier settings..."
    ssh_restore
    exit 1
fi

# The settings sshd will use, for a connection from outside and from the
# admin VPN: sshd -T -C prints the effective value of each keyword.
ssh_effective() { # <addr=...> <keyword>
    sudo sshd -T -C "user=nettrades-check,host=check,$1" 2>/dev/null | awk -v k="$2" '$1 == k { print $2 }'
}
if [[ "$(ssh_effective addr=203.0.113.1 passwordauthentication)" != "no" \
        || "$(ssh_effective addr=203.0.113.1 permitrootlogin)" != "no" \
        || "$(ssh_effective addr=10.10.10.2 passwordauthentication)" != "yes" ]]; then
    log_error "sshd does not use the settings in $SSHD_DROPIN (another file sets them first?). Restoring the earlier settings."
    ssh_restore
    exit 1
fi
log_success "Port 22: no root login; password sign-in only from $SSH_PASSWORD_NETS"
if [[ "$SSH_USER_KEY" != true ]]; then
    log_warning "No user has an SSH key yet: from outside $SSH_PASSWORD_NETS, sign-in needs one."
fi

# Restart SSH
sudo systemctl restart ssh 2>/dev/null || sudo systemctl restart sshd 2>/dev/null || true

# -----------------------------------------------------------------------------
# 13. Self-test: Verify SSH accessibility
# -----------------------------------------------------------------------------
log_step "Verifying SSH access (to prevent lockout)..."

# The main port must be listening after the restart.
if grep -q ':22 ' < <(ss -ltn); then
    log_success "SSH (port 22) is listening"
else
    log_error "SSH is not listening on port 22 after the restart — restoring the earlier settings"
    ssh_restore
    exit 1
fi

# Test SSH using key from localhost (main port)
if grep -q OK < <(ssh -o ConnectTimeout=5 -o PasswordAuthentication=no -p 22 localhost "echo OK" 2>/dev/null); then
# if ss -ltn | grep -q ':22 '; then
    log_success "Main SSH port (22) is accessible with key auth"
else
    log_warning "Main SSH port key auth test from this machine failed. Check your SSH key setup."
    log_info "From the admin VPN (WireGuard, port 51821) and this machine's LAN, password sign-in on port 22 still works."
fi

log_success "SSH hardening complete"

# -----------------------------------------------------------------------------
# 14. Install fail2ban
# -----------------------------------------------------------------------------
log_step "Installing fail2ban..."
if command -v fail2ban-client &>/dev/null; then
    log_success "fail2ban already installed"
else
    if [[ "$OS" == "linux" ]]; then
        sudo apt-get install -y fail2ban
        log_success "fail2ban installed"
    else
        log_warning "Please install fail2ban manually"
    fi
fi
# The sshd jail on port 22, reading the systemd journal (python3-systemd).
if command -v fail2ban-client &>/dev/null && [[ "$OS" == "linux" ]]; then
    sudo apt-get install -y python3-systemd >/dev/null 2>&1 || log_warning "python3-systemd could not be installed"
    sudo mkdir -p /etc/fail2ban/jail.d
    nettrades_fail2ban_jail | sudo tee /etc/fail2ban/jail.d/nettrades-sshd.conf > /dev/null
    sudo systemctl enable fail2ban >/dev/null 2>&1 || true
    sudo systemctl restart fail2ban || true
    sleep 2
    if sudo fail2ban-client status sshd >/dev/null 2>&1; then
        log_success "fail2ban watches SSH on port 22"
    else
        log_error "fail2ban's sshd jail is not running: check 'sudo fail2ban-client status sshd' and 'journalctl -u fail2ban'"
    fi
fi

# -----------------------------------------------------------------------------
# 15. Install dos2unix, jq, xdg-utils, Wine, libfuse2, and Electron build/runtime libraries
# -----------------------------------------------------------------------------
log_step "Installing system dependencies (dos2unix, jq, xdg-utils, Wine, libfuse2, Electron libraries)..."

# Check if already installed
if command -v dos2unix &>/dev/null && command -v jq &>/dev/null && command -v xdg-open &>/dev/null && command -v wine &>/dev/null; then
    log_success "All system dependencies already installed"
else
    if [[ "$OS" == "linux" ]]; then
        sudo apt-get update -qq
        sudo apt-get install -y \
            dos2unix \
            curl \
            wget \
            git \
            git-lfs \
            jq \
            xdg-utils \
            libfuse2 \
            wine \
            restic \
            libnss3 \
            libxss1 \
            libasound2t64 \
            libatk-bridge2.0-0t64 \
            libgtk-3-0t64 \
            libgbm1 \
            libnspr4 \
            fonts-noto-color-emoji
        log_success "All system dependencies installed"
    else
        log_warning "Please install dos2unix, jq, xdg-utils, wine, libfuse2, and Electron libraries manually for $OS"
    fi
fi

# -----------------------------------------------------------------------------
# 16. Install bcrypt for Prometheus password hashing (now handled in phase-deploy.sh)
# -----------------------------------------------------------------------------
# This step is moved to phase-deploy.sh to ensure it uses the venv.
# Keeping a placeholder to avoid confusion.
log_info "bcrypt will be installed in the virtual environment during Phase 2."

# -----------------------------------------------------------------------------
# 17. Configure system limits
# -----------------------------------------------------------------------------
log_step "Configuring system limits..."
LIMITS_FILE="/etc/security/limits.conf"
if [[ -f "$LIMITS_FILE" ]]; then
    if ! grep -q "nofile 65535" "$LIMITS_FILE"; then
        echo "* soft nofile 65535" | sudo tee -a "$LIMITS_FILE"
        echo "* hard nofile 65535" | sudo tee -a "$LIMITS_FILE"
        echo "* soft nproc 65535" | sudo tee -a "$LIMITS_FILE"
        echo "* hard nproc 65535" | sudo tee -a "$LIMITS_FILE"
        log_success "System limits configured"
    else
        log_success "System limits already configured"
    fi
else
    log_warning "limits.conf not found – skipping"
fi

# -----------------------------------------------------------------------------
# 18. Check gVisor installation
# -----------------------------------------------------------------------------
log_step "Checking gVisor installation..."

# Detect WSL2 (reuse the same logic)
if grep -q Microsoft /proc/version 2>/dev/null || grep -q WSL /proc/sys/fs/binfmt_misc/WSLInterop 2>/dev/null; then
    log_info "WSL2 detected – gVisor is not used (default runc runtime will be used)."
else
    if command -v runsc &>/dev/null; then
        log_success "gVisor already installed"
    else
        log_info "gVisor not installed – will be installed during Kubernetes phase if needed"
    fi
fi

# -----------------------------------------------------------------------------
# 19. WireGuard client configuration reminder
# -----------------------------------------------------------------------------
echo ""
echo "============================================================"
echo " WireGuard Admin VPN"
echo "============================================================"
echo "To generate a WireGuard client config, run:"
echo " /usr/local/bin/wireguard-manager.sh add <client-name>"
echo ""
echo "Example: /usr/local/bin/wireguard-manager.sh add mylaptop"
echo "This will create a client config in /root/wireguard-clients/"
echo "============================================================"

# -----------------------------------------------------------------------------
# 20. Mark phase complete
# -----------------------------------------------------------------------------
mark_phase_complete 0
log_success "Phase 0 completed – system is prepared and hardened"

echo ""
echo "============================================================"
echo "Security Notes"
echo "============================================================"
echo "Your server is now accessible via:"
echo "  1. SSH (port 22) – no root login; SSH key from anywhere, password only from $SSH_PASSWORD_NETS"
if [[ "$SSH_USER_KEY" != true ]]; then
    echo "     No user has an SSH key yet: add yours to ~/.ssh/authorized_keys to sign in from elsewhere."
fi
echo "  2. WireGuard admin VPN (port 51821) – for secure remote access and rescue"
echo ""
echo "The admin VPN is isolated from the internal WireGuard subnet (10.0.0.0/16)."
echo ""
echo "To generate a WireGuard client config, use:"
echo "  /usr/local/bin/add-wireguard-user.sh <username>"
echo ""
echo "To lock down SSH to your static IP later:"
echo "  ufw delete allow 22/tcp"
echo "  ufw allow from YOUR_IP to any port 22 proto tcp"
echo "============================================================"
