#!/bin/bash
# =============================================================================
# FILE: scripts/lib/compile-rpc-server.sh
# PURPOSE:
#   Compiles rpc-server for the graphics cards in this computer, with the
#   toolkits of their makers. install-node.sh reads it with --build, and where
#   there is no ready-made rpc-server. It uses that script's variables
#   (HAS_NVIDIA, HAS_AMD, HAS_INTEL, IS_WSL, LLAMA_*, SKIP_BUILD) and messages,
#   sets AMD_GFX_TARGETS, and installs /usr/local/bin/rpc-server.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# =============================================================================
# shellcheck disable=SC2154  # install-node.sh sets the variables

# =============================================================================
# Step 3 — Vendor toolkit installation
# =============================================================================
log_step "Step 3: Installing vendor toolkits"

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
cd "$LLAMA_DIR" || exit 1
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
