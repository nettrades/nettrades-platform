#!/bin/bash
# =============================================================================
# FILE: scripts/lib/docker-access.sh
# =============================================================================
# PURPOSE: Whether this terminal can use Docker, asked once before the checks
#          of `nettrades status` and `nettrades doctor` (#899).
#
#   Without Docker, none of them can look at anything. Each would fail for the
#   same reason, with a fix of its own that isn't needed. So there is one
#   message instead, and the checks don't run.
#
#   The usual case is a terminal that was opened before the installation: its
#   person is in the group "docker" now, and the terminal doesn't know it yet.
#   Then the script starts again with that group, as the installation does
#   (start_phase in nettrades-setup.sh), and the person notices nothing.
#
# USAGE:   source lib/docker-access.sh
#          nettrades_need_docker "$0" "$@"     returns, or ends the script with 1
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# =============================================================================

# _nettrades_docker_message WHAT FIX
_nettrades_docker_message() {
    printf '  ✗ %s Nothing was checked, so this says nothing about NETTRADES.\n' "$1"
    printf '      Fix: %s\n' "$2"
}

nettrades_need_docker() {   # SCRIPT [ARGUMENT...]
    local said me again
    if said="$(docker info --format '{{.DockerRootDir}}' 2>&1)"; then
        return 0
    fi
    me="$(id -un)"
    if ! command -v docker &>/dev/null; then
        _nettrades_docker_message "Docker isn't here." \
            "install NETTRADES on this computer first, or sign in to the computer that it runs on"
    elif [[ "${said,,}" != *"permission denied"* ]]; then
        _nettrades_docker_message "Docker doesn't answer." \
            "sudo systemctl start docker; then: journalctl -u docker -n 50"
    elif ! grep -qw docker <<< "$(id -nG "$me" 2>/dev/null)"; then
        _nettrades_docker_message "You may not use Docker on this computer." \
            "sudo usermod -aG docker $me, then open a new terminal"
    elif command -v sg &>/dev/null && [[ -z "${NETTRADES_WITH_DOCKER_GROUP:-}" ]]; then
        # Once only: the variable ends it when the group changes nothing.
        export NETTRADES_WITH_DOCKER_GROUP=1
        again="$(printf '%q ' bash "$@")"   # %q: the path can have spaces
        exec sg docker -c "exec $again"
    else
        _nettrades_docker_message "This terminal is older than your right to use Docker." \
            "open a new terminal. In WSL with VS Code, press F1 and choose \"Kill VS Code Server\" first"
    fi
    exit 1
}
