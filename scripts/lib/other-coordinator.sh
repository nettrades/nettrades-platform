#!/bin/bash
# =============================================================================
# FILE: scripts/lib/other-coordinator.sh
# PURPOSE:
#   Before the first installation of a Coordinator: is there one already? For
#   its own people an organisation needs one (ADR-053), and a second one that
#   nobody planned splits people, documents, rules and keys (#666).
#
#   nettrades_other_coordinator ENV_FILE
#       Returns 0 when the installation goes on: there is none, this computer
#       is a Coordinator already (ENV_FILE exists), or there is a reason for
#       another one. The reason is ANOTHER_COORDINATOR (from
#       --another-coordinator=), or the person's answer. Without a person and
#       without a reason it returns 1 and names the option.
#   nettrades_is_reason WORD
#       0 if WORD is one of the reasons.
#
#   It is a question and never a ban: what answers on a network can be
#   anything, and there are good reasons for two. Nothing is sent to what was
#   found. Changes nothing on this computer.
#
#   Sourced by nettrades-setup.sh, after logging.sh.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

NETTRADES_REASONS=(public-website another-site separate-security move test not-ours)

nettrades_is_reason() {
    local reason
    for reason in "${NETTRADES_REASONS[@]}"; do
        [[ "$1" != "$reason" ]] || return 0
    done
    return 1
}

nettrades_other_coordinator() {
    local env_file="$1" found how address answer=""
    [[ ! -e "$env_file" && -z "${ANOTHER_COORDINATOR:-}" ]] || return 0
    log_info "Looking for a Coordinator that is there already..."
    if ! found="$(python3 "$SCRIPT_DIR/lib/find_coordinator.py")"; then
        log_warning "The search for another Coordinator failed (see above). The installation goes on without it."
        return 0
    fi
    [[ -n "$found" ]] || return 0
    IFS=$'\t' read -r how address <<< "$found"

    echo ""
    if [[ "$how" == joined ]]; then
        echo "This computer belongs to a Coordinator already: $address"
    else
        echo "Your network names a Coordinator: $address"
        echo "(This is what its DNS server says. Nobody has checked it.)"
    fi
    echo "For its own people an organisation needs one Coordinator. A second one has its own"
    echo "accounts, documents, rules and keys, and shares none of them with the first."

    if [[ "${AUTO:-false}" == true || ! -t 0 ]]; then
        log_error "Nothing was installed. To install another Coordinator, say why:"
        log_error "  --another-coordinator=REASON   (${NETTRADES_REASONS[*]})"
        return 1
    fi

    echo ""
    echo "  1) Use the one that is there. Nothing is installed now"
    echo "  2) Install another one: for a public website"
    echo "  3) ... for another site, or another company or legal entity"
    echo "  4) ... because its data have to be kept apart from the other one"
    echo "  5) ... because the Coordinator moves to this computer"
    echo "  6) ... to try something out"
    echo "  7) ... because the one above isn't ours"
    while [[ ! "$answer" =~ ^[1-7]$ ]]; do
        read -rp "Your choice [1]: " answer || answer=1
        answer="${answer:-1}"
    done
    if [[ "$answer" != 1 ]]; then
        ANOTHER_COORDINATOR="${NETTRADES_REASONS[answer - 2]}"
        return 0
    fi
    echo ""
    if [[ "$how" == joined ]]; then
        echo "This computer has joined it: there is nothing to do."
    else
        echo "To let this computer work for it, install the NETTRADES Launcher and choose to join"
        echo "there. For a server without a screen: ./scripts/install-node.sh --help"
    fi
    echo "Nothing was changed."
    return 1
}
