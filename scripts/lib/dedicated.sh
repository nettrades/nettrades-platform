#!/bin/bash
# =============================================================================
# FILE: scripts/lib/dedicated.sh
# PURPOSE:
#   A GPU worker that nobody sits at (#175, docs/developer/node-host-safety.md
#   section 9): Linux starts without a desktop. The desktop then takes no
#   memory of the graphics card, and the worker keeps 1 GB less back of an
#   NVIDIA card that drove a screen (internal/hostsafety).
#
#   dedicated_on STATE_DIR      from the next start on, no desktop. Remembers
#                               in STATE_DIR what it was, once.
#   dedicated_off STATE_DIR     as it was before dedicated_on. Leaves a choice
#                               alone that somebody made since then.
#   dedicated_offer             says that there is --dedicated, on a computer
#                               that starts with a desktop.
#
#   Nothing is removed, and a session that is open now goes on: somebody could
#   have work in it. install-node.sh and lib/node-alone.sh source this file,
#   with their messages (log_*, die).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

DESKTOP_TARGET="graphical.target"
PLAIN_TARGET="multi-user.target"
_BEFORE="target-before-dedicated"

dedicated_on() {
    local now
    now="$(systemctl get-default)" || die "This computer doesn't say how it starts (systemctl get-default)."
    if [[ "$now" == "$PLAIN_TARGET" ]]; then
        log_info "This computer starts without a desktop already"
        return 0
    fi
    # Another target is somebody's own work: not ours to replace.
    [[ "$now" == "$DESKTOP_TARGET" ]] \
        || die "This computer starts with $now. --dedicated only changes $DESKTOP_TARGET. Leave it out, or change the start yourself."
    printf '%s\n' "$now" > "$1/$_BEFORE"
    systemctl set-default "$PLAIN_TARGET" >/dev/null 2>&1 || {
        rm -f "$1/$_BEFORE"
        die "The start of this computer could not be changed (systemctl set-default $PLAIN_TARGET)."
    }
    log_success "This computer starts without a desktop from now on"
    log_info "It counts after a restart: sudo reboot. For a desktop now and then: sudo systemctl start $DESKTOP_TARGET"
}

dedicated_off() {
    local before
    [[ -f "$1/$_BEFORE" ]] || return 0
    before="$(head -n 1 "$1/$_BEFORE")"
    if [[ "$before" == "$DESKTOP_TARGET" && "$(systemctl get-default)" == "$PLAIN_TARGET" ]]; then
        if ! systemctl set-default "$before" >/dev/null 2>&1; then
            log_warning "This computer still starts without a desktop. To change that: sudo systemctl set-default $before"
            return 0
        fi
        log_success "This computer starts with its desktop again, after a restart"
    fi
    rm -f "$1/$_BEFORE"
}

dedicated_offer() {
    if [[ "$(systemctl get-default 2>/dev/null)" == "$DESKTOP_TARGET" ]]; then
        echo "Does nobody sit at this computer? Without its desktop it can offer more of its"
        echo "graphics memory. Start this installer again and add --dedicated."
    fi
}
