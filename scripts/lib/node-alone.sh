#!/bin/bash
# =============================================================================
# FILE: scripts/lib/node-alone.sh
# PURPOSE:
#   A NODE that works alone, on a Linux computer without a screen (#673).
#   install-node.sh reads this file when no Coordinator is named, and for
#   --uninstall.
#
#   Everything belongs to the person who runs it, as with the Launcher: the
#   program in ~/.local/share/nettrades-node/bin, the models and settings
#   beside it, and a service of this person (systemctl --user) that goes on
#   after they log out. Nothing runs as root. sudo is only asked for system
#   packages that are missing.
#
#   It uses install-node.sh's messages (log_*, die) and SCRIPT_DIR.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
# shellcheck disable=SC2154  # install-node.sh sets the variables

ALONE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/nettrades-node"
ALONE_CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/nettrades"
NODE_ADDR="127.0.0.1:47800"

# The service is the person's own: this needs their session, not root's.
alone_check_person() {
    if [[ $EUID -eq 0 ]]; then
        log_error "A NODE that works alone belongs to the person who uses it: run this script without sudo, as that person."
        die "To lend this computer's graphics cards to a Coordinator instead: --coordinator=ADDRESS (see --help)."
    fi
    if ! systemctl --user show-environment >/dev/null 2>&1; then
        die "This session can't start services of $(id -un). Log in as $(id -un) directly (with ssh or at the computer, not with su or sudo), then start again."
    fi
}

# The packages of Ubuntu and Debian that the ready-made engine and this script
# use. When they are all there, no sudo is needed.
alone_packages() {
    local want=(curl ca-certificates python3 libgomp1 libssl3 libvulkan1) missing=() p vendor
    for vendor in /sys/class/drm/card*/device/vendor; do
        # The Vulkan driver for AMD and Intel cards. NVIDIA's is in its driver.
        if [[ -f "$vendor" ]] && grep -qE '0x(1002|8086)' "$vendor"; then
            want+=(mesa-vulkan-drivers)
            break
        fi
    done
    if ! command -v dpkg-query >/dev/null 2>&1; then
        log_warning "This isn't Ubuntu or Debian. The NODE needs curl, python3, OpenSSL 3, OpenMP (libgomp) and the Vulkan loader."
        return 0
    fi
    for p in "${want[@]}"; do
        # Ubuntu 24.04 calls OpenSSL's package libssl3t64.
        if ! grep -q '^install ok installed' < <(dpkg-query -W -f='${Status}\n' "$p" "${p}t64" 2>/dev/null); then
            missing+=("$p")
        fi
    done
    if (( ${#missing[@]} == 0 )); then
        log_success "Every system package is there already"
        return 0
    fi
    log_info "Missing system packages: ${missing[*]}"
    command -v sudo >/dev/null 2>&1 \
        || die "Ask an administrator to install them: apt install ${missing[*]}"
    sudo apt-get update -qq
    sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}" >/dev/null \
        || die "The system packages could not be installed (see above)."
}

alone_install() {
    local go ready=false call
    alone_check_person
    [[ "$(uname -m)" == "x86_64" ]] \
        || die "There is no ready-made engine for $(uname -m) yet: a NODE that works alone needs an Intel or AMD processor (64-bit)."
    # Another program on the NODE's port, such as the Launcher's own NODE or
    # another person's, would make the service fail again and again.
    if ! systemctl --user is-active --quiet nettrades-node \
        && timeout 3 bash -c "cat < /dev/null > /dev/tcp/${NODE_ADDR/://}" 2>/dev/null; then
        die "A NODE runs on this computer already (${NODE_ADDR}): the Launcher's, another person's, or a GPU worker. Stop that one first."
    fi

    log_step "NETTRADES NODE for $(id -un), without a Coordinator"
    alone_packages

    log_step "Getting the engine and building the NODE program"
    # shellcheck source=scripts/lib/go.sh
    source "$SCRIPT_DIR/lib/go.sh"
    go="$(go_program "$ALONE_CACHE/go")" || die "The NODE program can't be built without Go (see above)."
    PATH="$(dirname "$go"):$PATH" LLAMA_CACHE="$ALONE_CACHE/engine" \
        bash "$SCRIPT_DIR/build-node-bundle.sh" bundle linux-x64 "$ALONE_CACHE/node" \
        || die "The NODE could not be put together (see above). Nothing was installed."
    # A library that is missing here shows now, not with the first question.
    "$ALONE_CACHE/node/llama-server" --version >/dev/null \
        || die "The engine doesn't start on this computer (see above). Nothing was installed."

    log_step "Installing the service"
    # Without this, a person's services end when they log out.
    loginctl enable-linger 2>/dev/null || sudo loginctl enable-linger "$(id -un)" \
        || log_warning "The NODE stops when you log out. An administrator can change that: sudo loginctl enable-linger $(id -un)"
    "$ALONE_CACHE/node/nettrades-node" install || die "The service could not be installed (see above)."

    for _ in $(seq 1 30); do
        if curl -fsS --max-time 2 "http://${NODE_ADDR}/health" >/dev/null 2>&1; then ready=true; break; fi
        sleep 1
    done
    [[ "$ready" == "true" ]] || die "The service doesn't answer: journalctl --user -u nettrades-node -n 50"
    log_success "The NODE runs, and starts with the computer"

    # A new ~/.local/bin is on the PATH only from the next login on.
    call=nettrades-node
    command -v nettrades-node >/dev/null 2>&1 || call="$HOME/.local/bin/nettrades-node"
    echo ""
    echo "Get a model for this computer, then ask it something:"
    echo "  $call get"
    echo "  $call ask \"What can you do?\""
    echo ""
    echo "Other commands: $call status, $call models"
}

alone_uninstall() {
    alone_check_person
    [[ -x "$ALONE_DIR/bin/nettrades-node" ]] \
        || die "There is no NODE of $(id -un) on this computer. A GPU worker is removed with sudo."
    "$ALONE_DIR/bin/nettrades-node" uninstall || die "The service could not be removed (see above)."
    log_success "The NODE program and its service are removed"
    echo "The models and settings stay in ${ALONE_DIR}, for the next installation."
    echo "What was downloaded to install it is in ${ALONE_CACHE}."
}

# A GPU worker (install-node.sh --coordinator) is a service of the system. Its
# folders are the ones install-node.sh names.
worker_uninstall() {
    [[ -f /etc/systemd/system/nettrades-node.service ]] \
        || die "There is no GPU worker on this computer. A NODE that works alone is removed by its owner, without sudo."
    # The daemon tells the Coordinator and finishes the work it has.
    systemctl disable --now nettrades-node.service || die "The service could not be stopped."
    /opt/nettrades/node/nettrades-node firewall remove \
        || log_warning "The firewall rule for rpc-server is still there: sudo nft list ruleset"
    rm -f /etc/systemd/system/nettrades-node.service
    systemctl daemon-reload
    rm -rf /opt/nettrades/node /opt/nettrades/engine /opt/nettrades/llama.cpp
    rm -f /usr/local/bin/rpc-server
    # shellcheck source=scripts/lib/dedicated.sh
    source "$SCRIPT_DIR/lib/dedicated.sh"
    dedicated_off "$DATA_DIR"
    log_success "The GPU worker is removed"
    echo "Its enrolment stays in /var/lib/nettrades/node, so that it can be installed again without a token."
    echo "If it isn't coming back, remove the NODE on the Coordinator too, and delete that folder."
    if [[ -f /etc/systemd/system/nettrades-wireguard.service ]]; then
        echo "The WireGuard connection is still there: sudo /opt/nettrades/wireguard/nettrades-node wireguard uninstall"
    fi
}
