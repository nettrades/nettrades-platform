#!/bin/bash
# =============================================================================
# FILE: scripts/lib/updater-timer.sh      (source me; do not execute)
# =============================================================================
# PURPOSE: Turns the automatic updates on (#11, ADR-041).
#
#   nettrades_schedule_updates <install dir> <user>
#       Writes the units of the updater from deploy/systemd to
#       /etc/systemd/system, only when they differ, and starts the timer.
#       Running it twice changes nothing. An installation without the updater
#       (a checkout of the source code) is left alone, and without systemd it
#       says how to update by hand.
#
#   Sourced by phase-deploy.sh, after backup-timer.sh, which fills in the
#   units. For tests: NETTRADES_SYSTEMD_UNIT_DIR and NETTRADES_SYSTEMD_RUN_DIR
#   as in backup-timer.sh.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

NETTRADES_UPDATER_UNITS=(nettrades-updater.service nettrades-updater-recover.service nettrades-updater.timer)

nettrades_schedule_updates() {
    local install_dir="$1" user="$2"
    local unit_dir="${NETTRADES_SYSTEMD_UNIT_DIR:-/etc/systemd/system}"
    local run_dir="${NETTRADES_SYSTEMD_RUN_DIR:-/run/systemd/system}"
    local unit rendered changed=false
    [[ -d "$install_dir/bin" && ! -e "$install_dir/.git" ]] || return 0
    if [[ ! -d "$run_dir" ]]; then
        echo "Automatic updates: systemd is not running here. Update with $install_dir/scripts/nettrades upgrade."
        return 0
    fi
    for unit in "${NETTRADES_UPDATER_UNITS[@]}"; do
        rendered="$(nettrades_render_backup_unit "$install_dir/deploy/systemd/$unit" "$install_dir" "$user")" || return 1
        [[ "$(cat "$unit_dir/$unit" 2>/dev/null)" == "$rendered" ]] && continue
        printf '%s\n' "$rendered" | sudo tee "$unit_dir/$unit.tmp" > /dev/null || return 1
        sudo chmod 644 "$unit_dir/$unit.tmp" || return 1
        sudo mv "$unit_dir/$unit.tmp" "$unit_dir/$unit" || return 1
        changed=true
    done
    [[ "$changed" == false ]] || sudo systemctl daemon-reload || return 1
    sudo systemctl enable nettrades-updater-recover.service || return 1
    sudo systemctl enable --now nettrades-updater.timer || return 1
    echo "Automatic updates: on. See them with $install_dir/scripts/nettrades updates."
}
