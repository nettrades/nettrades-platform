#!/bin/bash
# =============================================================================
# FILE: scripts/lib/keep-settings.sh
# =============================================================================
# Settings of the computer that the installation writes and an administrator
# may change afterwards: SSH, the firewall, fail2ban, the administrators' VPN.
# Installing again brings a file up to date only while it is as the
# installation wrote it. One that somebody changed or removed stays that way;
# the installation says so, and puts what it recommends beside it.
#
# FUNCTIONS (each reads its settings from standard input or a file; none
# prints a key):
#   nettrades_write_setting NAME FILE   writes standard input to FILE, readable
#                           by everybody and writable by root. Returns 3 when
#                           FILE stays as an administrator has it.
#   nettrades_setting_changed NAME FILE   0 if the installation wrote FILE and
#                           somebody changed or removed it since.
#   nettrades_forget_set NAME   as if the installation had never written it.
#   nettrades_was_set NAME [LINE]   0 if an earlier installation noted NAME,
#                           with this LINE.
#   nettrades_note_set NAME LINE    notes it.
#   nettrades_wireguard_settings FILE   the lines of a WireGuard file that `wg
#                           setconf` takes. Those for wg-quick, such as
#                           Address, are left out.
#
# RECORD: /etc/nettrades/settings (root only writes there)
#   written/NAME            the checksum of what the installation wrote, or
#                           the lines it noted
#   recommended/NAME        what it recommends for a file that was changed
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================

NETTRADES_SETTINGS_DIR="${NETTRADES_SETTINGS_DIR:-/etc/nettrades/settings}"

nettrades_was_set() {
    local file="$NETTRADES_SETTINGS_DIR/written/$1"
    if [[ $# -gt 1 ]]; then
        sudo grep -qxF -- "$2" "$file" 2>/dev/null
    else
        sudo test -f "$file"
    fi
}

nettrades_note_set() {
    if nettrades_was_set "$1" "$2"; then return 0; fi
    sudo install -d -m 755 "$NETTRADES_SETTINGS_DIR/written"
    echo "$2" | sudo tee -a "$NETTRADES_SETTINGS_DIR/written/$1" > /dev/null
}

nettrades_setting_changed() {
    local now=""
    nettrades_was_set "$1" || return 1
    if sudo test -f "$2"; then
        now="$(sudo sha256sum "$2" | cut -d' ' -f1)"
    fi
    ! nettrades_was_set "$1" "$now"
}

nettrades_forget_set() {
    sudo rm -f "$NETTRADES_SETTINGS_DIR/written/$1"
}

nettrades_write_setting() {
    local name="$1" file="$2" new sum now="" advice="$NETTRADES_SETTINGS_DIR/recommended/$1"
    new="$(cat; echo .)"
    new="${new%.}"
    sum="$(printf '%s' "$new" | sha256sum | cut -d' ' -f1)"
    if sudo test -f "$file"; then
        now="$(sudo sha256sum "$file" | cut -d' ' -f1)"
    fi
    if [[ "$now" != "$sum" ]] && nettrades_setting_changed "$name" "$file"; then
        sudo install -d -m 755 "$NETTRADES_SETTINGS_DIR/recommended"
        printf '%s' "$new" | sudo tee "$advice" > /dev/null
        if [[ -n "$now" ]]; then
            log_warning "$file was changed on this computer, and stays as it is."
            log_warning "What NETTRADES recommends: sudo diff $file $advice"
        else
            log_warning "$file was removed on this computer, and stays away."
            log_warning "What NETTRADES recommends: sudo cat $advice"
        fi
        log_warning "To use it: sudo cp $advice $file, then repeat this phase."
        return 3
    fi
    if [[ "$now" != "$sum" ]]; then
        printf '%s' "$new" | sudo tee "$file" > /dev/null
        sudo chmod 644 "$file"
    fi
    sudo install -d -m 755 "$NETTRADES_SETTINGS_DIR/written"
    echo "$sum" | sudo tee "$NETTRADES_SETTINGS_DIR/written/$name" > /dev/null
    sudo rm -f "$advice"
}

nettrades_wireguard_settings() {
    sudo sed -E '/^[[:space:]]*(Address|DNS|MTU|Table|PreUp|PostUp|PreDown|PostDown|SaveConfig)[[:space:]]*=/Id' "$1"
}
