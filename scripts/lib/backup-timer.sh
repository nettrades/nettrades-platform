#!/bin/bash
# =============================================================================
# FILE: scripts/lib/backup-timer.sh
# PURPOSE:
#   Installs the nightly Coordinator backup (#13): the systemd units in
#   deploy/systemd, with the install folder and the deploy user filled in.
#   Sourced by phase-deploy.sh; also usable on its own for an installation
#   made before this existed:
#       source scripts/lib/backup-timer.sh
#       nettrades_install_backup_timer "$PWD" "$USER"
#
#   nettrades_render_backup_unit <template> <install dir> <user>
#       prints the unit with @INSTALL_DIR@ and @USER@ filled in. Refuses a
#       relative folder, whitespace or characters systemd would read
#       differently, and a user name that isn't a plain account name.
#   nettrades_install_backup_timer <install dir> <user>
#       writes the units of the nightly backup and of the administrator's pages
#       (scripts/backup-console.py, #636, model-console.py, #617,
#       service-console.py, #778, wireguard-console.py, #626,
#       training-console.py, #945) and for Keycloak
#       (keycloak-mail-console.py, #624) to
#       /etc/systemd/system, only when
#       they differ from what is there, reloads systemd only then, and enables and starts the
#       timer. Running it twice changes nothing. Without systemd (no
#       /run/systemd/system, for example WSL without systemd or a container)
#       it does nothing and says how to run backups instead.
#   nettrades_schedule_backups <install dir> <user>
#       what phase-deploy.sh calls: one schedule, never two. With systemd,
#       the timer, and the cron line earlier versions added for backup.sh
#       is removed from the crontab of the account running this. Without
#       systemd, that cron line, at 02:00 with --auto --remote, exactly once.
#
#   For tests: NETTRADES_SYSTEMD_UNIT_DIR (default /etc/systemd/system) and
#   NETTRADES_SYSTEMD_RUN_DIR (default /run/systemd/system).
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

NETTRADES_BACKUP_UNITS=(nettrades-backup.service nettrades-backup.timer nettrades-backup-console.service nettrades-backup-console.timer
    nettrades-model-console.service nettrades-model-console.timer
    nettrades-service-console.service nettrades-service-console.timer
    nettrades-wireguard-console.service nettrades-wireguard-console.timer
    nettrades-keycloak-mail-console.service nettrades-keycloak-mail-console.timer
    nettrades-training-console.service nettrades-training-console.timer)

nettrades_render_backup_unit() {
    local template="$1" install_dir="$2" user="$3"
    if [[ "$install_dir" != /* || ! "$install_dir" =~ ^[A-Za-z0-9/._+-]+$ ]]; then
        echo "backup timer: the install folder must be an absolute path of letters, digits and / . _ + - (got '$install_dir')" >&2
        return 1
    fi
    if [[ ! "$user" =~ ^[a-z_][a-z0-9_-]*[$]?$ ]]; then
        echo "backup timer: '$user' is not a valid user name" >&2
        return 1
    fi
    [[ -r "$template" ]] || { echo "backup timer: $template not found" >&2; return 1; }
    local line
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line//@INSTALL_DIR@/$install_dir}"
        printf '%s\n' "${line//@USER@/$user}"
    done < "$template"
}

nettrades_install_backup_timer() {
    local install_dir="$1" user="$2"
    local unit_dir="${NETTRADES_SYSTEMD_UNIT_DIR:-/etc/systemd/system}"
    local run_dir="${NETTRADES_SYSTEMD_RUN_DIR:-/run/systemd/system}"
    if [[ ! -d "$run_dir" ]]; then
        echo "Nightly backups: systemd is not running here, so no timer was installed."
        echo "  Run $install_dir/scripts/backup.sh --auto --remote from cron or by hand."
        return 0
    fi
    local changed=false name rendered
    for name in "${NETTRADES_BACKUP_UNITS[@]}"; do
        rendered="$(nettrades_render_backup_unit "$install_dir/deploy/systemd/$name" "$install_dir" "$user")" || return 1
        if [[ -f "$unit_dir/$name" ]] && [[ "$(cat "$unit_dir/$name")" == "$rendered" ]]; then
            continue
        fi
        printf '%s\n' "$rendered" | sudo tee "$unit_dir/$name.tmp" > /dev/null || return 1
        sudo chmod 644 "$unit_dir/$name.tmp" || return 1
        sudo mv "$unit_dir/$name.tmp" "$unit_dir/$name" || return 1
        changed=true
    done
    if [[ "$changed" == true ]]; then
        sudo systemctl daemon-reload || return 1
    fi
    sudo systemctl enable --now nettrades-backup.timer nettrades-backup-console.timer nettrades-model-console.timer nettrades-service-console.timer nettrades-wireguard-console.timer nettrades-keycloak-mail-console.timer nettrades-training-console.timer || return 1
    echo "Nightly backups: nettrades-backup.timer runs backup.sh every night at 02:00 (systemctl list-timers nettrades-backup.timer)."
}

# _nettrades_crontab_without_backup <install dir>: the current crontab with
# every line that runs this installation's backup.sh or one of the consoles left out.
_nettrades_crontab_without_backup() {
    (crontab -l 2>/dev/null || true) | grep -vF -e "$1/scripts/backup.sh" -e "$1/scripts/backup-console.py" -e "$1/scripts/model-console.py" -e "$1/scripts/service-console.py" -e "$1/scripts/keycloak-mail-console.py" -e "$1/scripts/training-console.py" || true
}

nettrades_schedule_backups() {
    local install_dir="$1" user="$2"
    local run_dir="${NETTRADES_SYSTEMD_RUN_DIR:-/run/systemd/system}"
    local table rest
    table="$(mktemp)" || return 1
    if [[ -d "$run_dir" ]]; then
        nettrades_install_backup_timer "$install_dir" "$user" || { rm -f "$table"; return 1; }
        if command -v crontab &>/dev/null && (crontab -l 2>/dev/null || true) | grep -qF "$install_dir/scripts/backup.sh"; then
            _nettrades_crontab_without_backup "$install_dir" > "$table"
            crontab "$table" || { rm -f "$table"; return 1; }
            echo "Nightly backups: removed the earlier cron line for backup.sh (the timer runs it now)."
        fi
        rm -f "$table"
        return 0
    fi
    if ! command -v crontab &>/dev/null; then
        rm -f "$table"
        echo "Nightly backups: neither systemd nor cron is available; run $install_dir/scripts/backup.sh --auto --remote yourself." >&2
        return 1
    fi
    rest="$(_nettrades_crontab_without_backup "$install_dir")"
    {
        [[ -n "$rest" ]] && printf '%s\n' "$rest"
        printf '0 2 * * * %s/scripts/backup.sh --auto --remote\n' "$install_dir"
        # The administrator's pages, except the private network's: cron can't
        # give wireguard-console.py the right to change the network. Without their words: cron would send a mail every minute.
        printf '* * * * * %s/scripts/backup-console.py >/dev/null 2>&1\n' "$install_dir"
        printf '* * * * * %s/scripts/model-console.py >/dev/null 2>&1\n' "$install_dir"
        printf '* * * * * %s/scripts/service-console.py >/dev/null 2>&1\n' "$install_dir"
        printf '* * * * * %s/scripts/keycloak-mail-console.py >/dev/null 2>&1\n' "$install_dir"
        printf '* * * * * %s/scripts/training-console.py >/dev/null 2>&1\n' "$install_dir"
    } > "$table"
    crontab "$table" || { rm -f "$table"; return 1; }
    rm -f "$table"
    echo "Nightly backups: systemd is not running here, so cron runs backup.sh at 02:00."
}
