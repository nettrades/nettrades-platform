#!/bin/bash
# =============================================================================
# FILE: scripts/restore.sh
# =============================================================================
# PURPOSE:
#   Restores the NETTRADES platform from a backup created by backup.sh, and
#   checks that it comes back up.
#
#   - PostgreSQL is restored into a NEW, empty cluster: the current
#     database is first saved as pre-restore-<time>.sql.gz next to the
#     backup, then its volume is removed and re-created. Loading a dump into
#     the existing databases mixed old and new rows. Any error other than
#     "already exists" fails the restore.
#   - Docker volumes are matched to this Compose project by their labels,
#     emptied and refilled. A volume that is empty in the backup (older
#     backups copied empty look-alike volumes) is left as it is.
#   - OpenBao gets the snapshot of the backup, in an empty volume. The unseal
#     key of the backup's installation opens it.
#   - Every part of the backup is read to its end and checked before anything
#     changes (lib/unpack-backup.py): only what backup.sh writes, nothing
#     damaged, and not more than the disks can hold.
#   - An encrypted backup (.tar.gz.gpg) is opened with the key on this computer,
#     or with the one in the recovery kit.
#   - What was decided since the backup still counts: conversations that people
#     deleted, holds, rules, closed accounts, revoked keys, a stricter mode. It
#     is read from the current database, and written into the restored one
#     before any service starts (lib/restore-read.sql, lib/restore-write.sql).
#   - Model files on disk are kept as they are. Models listed in the
#     backup but missing on disk are reported, to download again.
#   - .env is restored (passwords must match the restored databases; the
#     current one is kept as .env.pre-restore-<time>). The code
#     (docker-compose.yaml) is NOT rolled back to the
#     backup's copy unless --restore-code is given.
#
# USAGE:
#   ./restore.sh /path/to/backup.tar.gz [--auto]
#   ./restore.sh --from-remote [--snapshot=<id>] [--auto]
#   Add --restore-code to also restore docker-compose.yaml from the
#   backup.
#   Add --recovery-kit KIT to also restore the key files (deploy/docker/
#   secrets: OpenBao's unseal files and token, the NODE TLS folders) from a
#   recovery kit made by recovery-kit.sh (#235). Without them a backup
#   restored on a new computer can't unseal OpenBao, and NODEs must enrol
#   again. The kit is checked before anything is changed; its passphrase is
#   asked for, or read from NETTRADES_RECOVERY_PASSPHRASE_FILE (needed with
#   --auto). On a new computer with --from-remote, open the kit first
#   (recovery-kit.sh open KIT): its .env holds the backup repository's
#   settings.
#
# NEW (2026-11):
#   --from-remote       Download the latest snapshot from BACKUP_REPOSITORY
#                       via restic, then run the existing restore path.
#   --snapshot=<id>     With --from-remote, restore this specific snapshot
#                       instead of the latest. Accepts restic short IDs.
#
# EXAMPLES:
#   ./restore.sh ~/.nettrades/backups/nettrades-backup-20260808_143000.tar.gz
#   ./restore.sh /mnt/backup/nettrades-backup-20260808.tar.gz --auto
#   ./restore.sh --from-remote
#   ./restore.sh --from-remote --snapshot=abc12345
# =============================================================================

set -euo pipefail
umask 077

# -----------------------------------------------------------------------------
# Source shared libraries
# -----------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

source "$SCRIPT_DIR/lib/colors.sh"
source "$SCRIPT_DIR/lib/logging.sh"
source "$SCRIPT_DIR/lib/common.sh"
source "$SCRIPT_DIR/lib/backup-common.sh"

COMPOSE_FILE="deploy/docker/docker-compose.yaml"
PG_VOLUME_KEY="${NETTRADES_PG_VOLUME_KEY:-postgres_data}"

# -----------------------------------------------------------------------------
# Parse arguments
# -----------------------------------------------------------------------------
AUTO="${AUTO:-false}"
BACKUP_FILE=""
FROM_REMOTE=false          # NEW
SNAPSHOT_ID=""             # NEW
RESTORE_TMP=""             # NEW
RESTORE_CODE=false
RECOVERY_KIT=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --auto)
            AUTO=true
            shift
            ;;
        --from-remote)     # NEW
            FROM_REMOTE=true
            shift
            ;;
        --restore-code)
            RESTORE_CODE=true
            shift
            ;;
        --recovery-kit)
            RECOVERY_KIT="${2:?--recovery-kit needs a kit file}"
            shift 2
            ;;
        --recovery-kit=*)
            RECOVERY_KIT="${1#--recovery-kit=}"
            shift
            ;;
        --snapshot=*)      # NEW
            SNAPSHOT_ID="${1#--snapshot=}"
            shift
            ;;
        --help)
            echo "Usage: $0 /path/to/backup.tar.gz [--auto]"
            echo "       $0 --from-remote [--snapshot=<id>] [--auto]"
            echo "  --auto             Non-interactive mode"
            echo "  --from-remote      Download from BACKUP_REPOSITORY via restic"
            echo "  --snapshot=<id>    With --from-remote, restore a specific snapshot"
            echo "  --restore-code     Also restore docker-compose.yaml"
            echo "  --recovery-kit KIT Also restore the key files from a recovery kit"
            exit 0
            ;;
        -*)
            echo "Unknown option: $1"
            exit 1
            ;;
        *)
            if [[ -z "$BACKUP_FILE" ]]; then
                BACKUP_FILE="$1"
                shift
            else
                echo "Error: Multiple backup files specified"
                exit 1
            fi
            ;;
    esac
done

# How Docker is called (with or without sudo), decided once for this script.
init_docker_cmd

# -----------------------------------------------------------------------------
# NEW: --from-remote pre-step
# -----------------------------------------------------------------------------
if [[ "$FROM_REMOTE" == true ]]; then
    if [[ -n "$BACKUP_FILE" ]]; then
        log_error "Cannot specify both --from-remote and a local backup file"
        exit 1
    fi
    if [[ -n "$SNAPSHOT_ID" ]]; then
        log_info "Will restore snapshot: $SNAPSHOT_ID"
    fi

    ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"
    if [[ ! -f "$ENV_FILE" ]]; then
        log_error ".env not found at $ENV_FILE — cannot read backup config"
        exit 1
    fi
    set -a
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    set +a

    : "${BACKUP_REPOSITORY:?BACKUP_REPOSITORY must be set in .env for --from-remote}"
    : "${BACKUP_PASSWORD:?BACKUP_PASSWORD must be set in .env for --from-remote}"

    if ! command -v restic &>/dev/null; then
        log_error "restic is not installed. Install it with: sudo apt install restic"
        exit 1
    fi

    export RESTIC_REPOSITORY="$BACKUP_REPOSITORY"
    export RESTIC_PASSWORD="$BACKUP_PASSWORD"

    log_step "Listing snapshots in $RESTIC_REPOSITORY..."
    if ! restic snapshots --tag nettrades; then
        log_error "Could not list snapshots. Check repository URL and credentials."
        exit 1
    fi

    SNAPSHOT="${SNAPSHOT_ID:-latest}"
    log_step "Downloading snapshot: $SNAPSHOT..."
    RESTORE_TMP=$(mktemp -d)
    if ! restic restore "$SNAPSHOT" --tag nettrades --target "$RESTORE_TMP"; then
        log_error "restic restore failed"
        rm -rf "$RESTORE_TMP"
        exit 1
    fi

    BACKUP_FILE=$(find "$RESTORE_TMP" \( -name "nettrades-backup-*.tar.gz" -o -name "nettrades-backup-*.tar.gz.gpg" \) -type f | head -1)
    if [[ -z "$BACKUP_FILE" || ! -f "$BACKUP_FILE" ]]; then
        log_error "No backup archive found in snapshot $SNAPSHOT"
        rm -rf "$RESTORE_TMP"
        exit 1
    fi
    log_success "Downloaded archive: $BACKUP_FILE"
fi

# -----------------------------------------------------------------------------
# Validate backup file
# -----------------------------------------------------------------------------
if [[ -z "$BACKUP_FILE" ]]; then
    log_error "No backup file specified"
    echo "Usage: $0 /path/to/backup.tar.gz [--auto]"
    echo "       $0 --from-remote [--snapshot=<id>] [--auto]"
    exit 1
fi

if [[ ! -f "$BACKUP_FILE" ]]; then
    log_error "Backup file not found: $BACKUP_FILE"
    exit 1
fi

log_info "Restoring from: $BACKUP_FILE"

# -----------------------------------------------------------------------------
# Confirm restore (unless auto mode)
# -----------------------------------------------------------------------------
if [[ "$AUTO" != true ]]; then
    echo ""
    echo -e "${RED}WARNING: This will OVERWRITE all existing data!${NC}"
    echo "This action CANNOT be undone."
    echo ""
    echo "Backup file: $BACKUP_FILE"
    echo "Size: $(du -h "$BACKUP_FILE" | cut -f1)"
    echo ""
    read -r -p "Type 'YES' to continue: " confirm
    if [[ "$confirm" != "YES" ]]; then
        log_info "Restore cancelled."
        [[ -n "$RESTORE_TMP" ]] && rm -rf "$RESTORE_TMP"
        exit 0
    fi
fi

# -----------------------------------------------------------------------------
# Extract and check the backup BEFORE touching anything
# -----------------------------------------------------------------------------
TEMP_DIR=$(mktemp -d)
# On every exit: remove the extracted backup and any restore scratch space.
trap 'rm -rf "$TEMP_DIR"; if [[ -n "$RESTORE_TMP" ]]; then rm -rf "$RESTORE_TMP"; fi' EXIT

# Recovery kit (#235): checked now, before anything changes, and opened
# once the services are stopped. The passphrase is kept in TEMP_DIR (0700,
# removed on exit), never on a command line.
KIT_PASS=""
if [[ -n "$RECOVERY_KIT" ]]; then
    [[ -f "$RECOVERY_KIT" ]] || { log_error "No recovery kit at $RECOVERY_KIT. Nothing was changed."; exit 1; }
    KIT_PASS="$TEMP_DIR/kit-pass"
    if [[ -n "${NETTRADES_RECOVERY_PASSPHRASE_FILE:-}" ]]; then
        cp "$NETTRADES_RECOVERY_PASSPHRASE_FILE" "$KIT_PASS"
    elif [[ "$AUTO" == true || ! -t 0 ]]; then
        log_error "--recovery-kit without a terminal needs NETTRADES_RECOVERY_PASSPHRASE_FILE. Nothing was changed."
        exit 1
    else
        read -rsp "Recovery kit passphrase: " kit_pass; echo
        printf '%s' "$kit_pass" > "$KIT_PASS"
        unset kit_pass
    fi
    chmod 600 "$KIT_PASS"
    log_step "Checking the recovery kit..."
    if ! "$SCRIPT_DIR/recovery-kit.sh" check "$RECOVERY_KIT" --passphrase-file "$KIT_PASS"; then
        log_error "The recovery kit can't be opened. Nothing was changed."
        exit 1
    fi
fi

log_step "Extracting backup..."
BACKUP_PATH=""
checked_unpack() { python3 "$SCRIPT_DIR/lib/unpack-backup.py" unpack "$TEMP_DIR" > "$TEMP_DIR/where"; }
unpack() {
    if [[ "$BACKUP_FILE" != *.gpg ]]; then
        checked_unpack < "$BACKUP_FILE"
        return
    fi
    # The kit is the one that belongs to the backup, so its key goes first.
    local key="$PROJECT_ROOT/$BACKUP_KEY_FILE"
    if [[ -n "$RECOVERY_KIT" ]]; then
        mkdir "$TEMP_DIR/kit"
        "$SCRIPT_DIR/recovery-kit.sh" open "$RECOVERY_KIT" --into "$TEMP_DIR/kit" --passphrase-file "$KIT_PASS" >/dev/null || return 1
        [[ -s "$TEMP_DIR/kit/secrets/backup/key" ]] && key="$TEMP_DIR/kit/secrets/backup/key"
    fi
    if [[ ! -s "$key" ]]; then
        log_error "This backup is encrypted, and its key isn't here. It is in the recovery kit of the installation that made it: add --recovery-kit KIT. Nothing was changed."
        exit 1
    fi
    command -v gpg >/dev/null || { log_error "Opening it needs gpg: sudo apt install gpg. Nothing was changed."; exit 1; }
    if ! backup_decrypt "$key" < "$BACKUP_FILE" | checked_unpack; then
        log_error "The key doesn't open this backup: it belongs to another one, or the file is damaged. Nothing was changed."
        exit 1
    fi
}
if ! unpack; then
    log_error "The backup can't be used (the reason is above): $BACKUP_FILE. Nothing was changed."
    exit 1
fi
BACKUP_PATH="$(< "$TEMP_DIR/where")"
if [[ ! -d "$BACKUP_PATH" ]]; then
    log_error "Invalid backup format: could not find backup directory"
    exit 1
fi
FORMAT=$(cat "$BACKUP_PATH/format" 2>/dev/null || echo 1)
DUMP="$BACKUP_PATH/postgres/dumpall.sql"
if [[ ! -s "$DUMP" ]] || ! grep -q "PostgreSQL database cluster dump" "$DUMP"; then
    log_error "The backup has no usable PostgreSQL dump. Nothing was changed."
    exit 1
fi
[[ -f "$BACKUP_PATH/metadata.txt" ]] && { log_info "Backup metadata:"; head -12 "$BACKUP_PATH/metadata.txt"; }
log_step "Checking the data in the backup..."
VOLUMES="$TEMP_DIR/volumes.tsv" # name, bytes when unpacked, entries
if ! python3 "$SCRIPT_DIR/lib/unpack-backup.py" check "$BACKUP_PATH" > "$VOLUMES"; then
    log_error "The backup can't be used (the reason is above). Nothing was changed."
    exit 1
fi
log_success "Backup extracted and checked (format $FORMAT)"

PROJECT="$(compose_project)"
if [[ -z "$PROJECT" ]]; then
    log_error "Cannot read the Compose project from $COMPOSE_FILE"
    exit 1
fi

# What this version has a place for, also for modules that are off.
KNOWN_VOLUMES=$'\n'"$(docker_compose -f "$COMPOSE_FILE" --profile '*' config --volumes 2>/dev/null)"$'\n'
has_place() { [[ "$KNOWN_VOLUMES" == *$'\n'"$1"$'\n'* || -n "$(volume_for_key "$PROJECT" "$1")" ]]; }

# The disk that holds Docker's volumes needs room for the restored ones. Those
# that are there now go first, so their space counts as free.
need=0 gives=0
while IFS=$'\t' read -r key bytes entries; do
    [[ "$entries" != 0 && "$key" != "$PG_VOLUME_KEY" ]] || continue
    if ! has_place "$key"; then
        log_warning "This version of NETTRADES has no volume $key. It stays in the backup file and isn't restored."
        continue
    fi
    need=$(( need + bytes ))
    vol=$(volume_for_key "$PROJECT" "$key")
    [[ -n "$vol" ]] || continue
    used=$(in_volume "$vol:/data:ro" du -sk /data < /dev/null | cut -f1) || used=0
    gives=$(( gives + ${used:-0} * 1024 ))
done < "$VOLUMES"
free=$(df -PB1 "$(docker_cmd info -f '{{.DockerRootDir}}' 2>/dev/null)" 2>/dev/null | awk 'NR==2{print $4}') || free=""
if [[ -n "$free" ]] && (( need > free + gives )); then
    log_error "The data needs $(numfmt --to=iec "$need") on Docker's disk, and $(numfmt --to=iec $(( free + gives ))) are free there. Nothing was changed."
    exit 1
fi
STAMP=$(date +%Y%m%d_%H%M%S)
SAFETY_DIR="$(cd "$(dirname "$BACKUP_FILE")" && pwd)"
[[ -n "$RESTORE_TMP" ]] && SAFETY_DIR="$HOME/.nettrades/backups" && mkdir -p "$SAFETY_DIR"

# -----------------------------------------------------------------------------
# Safety copy of the current state
# -----------------------------------------------------------------------------
log_step "Saving the current database before replacing it..."
SAFETY_DUMP="$SAFETY_DIR/pre-restore-$STAMP.sql.gz"
if docker_compose -f "$COMPOSE_FILE" up -d --wait postgres >/dev/null 2>&1 \
    && docker_compose -f "$COMPOSE_FILE" exec -T postgres pg_dumpall -U odoo | gzip > "$SAFETY_DUMP" \
    && gzip -t "$SAFETY_DUMP" && [[ $(zcat "$SAFETY_DUMP" | head -c 1 | wc -c) -gt 0 ]]; then
    log_success "Current database saved to $SAFETY_DUMP"
else
    rm -f "$SAFETY_DUMP"
    log_warning "Could not save the current database (it may be the damage being repaired)."
    if [[ "$AUTO" != true ]]; then
        read -r -p "Restore anyway, without a safety copy? Type 'YES': " c
        [[ "$c" == "YES" ]] || { log_info "Restore cancelled. Nothing was changed."; exit 0; }
    fi
fi

# -----------------------------------------------------------------------------
# What was decided since the backup (see restore-read.sql). The name of a backup
# has its time; an hour more is taken, because a backup takes a while.
# -----------------------------------------------------------------------------
in_infra() { docker_compose -f "$COMPOSE_FILE" exec -T postgres psql -X -U odoo -d nettrades_infra "$@"; }
SINCE="1970-01-01"
if [[ "$(basename "$BACKUP_PATH")" =~ ([0-9]{8})_([0-9]{2})([0-9]{2})([0-9]{2})$ ]]; then
    taken="${BASH_REMATCH[1]} ${BASH_REMATCH[2]}:${BASH_REMATCH[3]}:${BASH_REMATCH[4]}"
    SINCE="$(date -u -d "@$(( $(date -d "$taken" +%s) - 3600 ))" +%Y-%m-%dT%H:%M:%SZ)"
fi
DECIDED="$TEMP_DIR/decided.jsonl"
if [[ -f "$SAFETY_DUMP" ]] \
    && in_infra -v since="$SINCE" < "$SCRIPT_DIR/lib/restore-read.sql" > "$DECIDED" 2> "$TEMP_DIR/decided.log"; then
    log_info "Decisions since $SINCE are carried over after the restore"
else
    rm -f "$DECIDED"
    log_warning "What was decided since the backup can't be read from the current database. After the restore, look at these again: deleted conversations and holds, closed accounts, revoked keys and roles, and the operational mode."
    if [[ -f "$SAFETY_DUMP" && "$AUTO" != true ]]; then
        read -r -p "Restore anyway? Type 'YES': " c
        [[ "$c" == "YES" ]] || { log_info "Restore cancelled. Nothing was changed."; exit 0; }
    fi
fi
if [[ -f "$BACKUP_PATH/config/.env" && -f deploy/docker/.env ]]; then
    cp deploy/docker/.env "deploy/docker/.env.pre-restore-$STAMP"
fi

# -----------------------------------------------------------------------------
# Stop services
# -----------------------------------------------------------------------------
log_step "Stopping services..."
docker_compose -f "$COMPOSE_FILE" down
log_success "Services stopped"

# -----------------------------------------------------------------------------
# Key files from the recovery kit, before the backup's .env (which matches
# the restored databases, so it is the one kept)
# -----------------------------------------------------------------------------
if [[ -n "$RECOVERY_KIT" ]]; then
    log_step "Restoring key files from the recovery kit..."
    if ! "$SCRIPT_DIR/recovery-kit.sh" open "$RECOVERY_KIT" --passphrase-file "$KIT_PASS"; then
        log_error "The recovery kit could not be opened; the services are stopped. The previous key files, if any, are in deploy/docker/*.pre-kit-*."
        exit 1
    fi
elif [[ ! -f deploy/docker/secrets/unseal/openbao_unseal ]]; then
    log_warning "No OpenBao unseal key in deploy/docker/secrets: OpenBao restored from this backup stays sealed. Restore again with --recovery-kit KIT."
fi

# -----------------------------------------------------------------------------
# Configuration (.env first: the restored databases need its passwords)
# -----------------------------------------------------------------------------
log_step "Restoring configuration..."
if [[ -f "$BACKUP_PATH/config/.env" ]]; then
    cp "$BACKUP_PATH/config/.env" deploy/docker/.env
    chmod 600 deploy/docker/.env
    log_success "  .env restored (previous one: .env.pre-restore-$STAMP)"
fi
if [[ "$RESTORE_CODE" == true ]]; then
    if [[ -f "$BACKUP_PATH/config/docker-compose.yaml" ]]; then
        cp "$BACKUP_PATH/config/docker-compose.yaml" "$COMPOSE_FILE"
        log_success "  docker-compose.yaml restored"
    fi
else
    log_info "  Kept the current docker-compose.yaml (code is not rolled back; --restore-code restores the backup's copy)"
fi

# -----------------------------------------------------------------------------
# With a recovery kit, the Coordinator may have moved here from another computer
# that isn't lost for good. This one is in force from now on: NODEs that have
# worked with it refuse the other (#669, src/core/node_tls.py). It needs the
# image that the services use, and the addresses in the restored .env.
# -----------------------------------------------------------------------------
if [[ -n "$RECOVERY_KIT" && -f deploy/docker/secrets/node-tls/ca.crt ]]; then
    log_step "Making this the Coordinator in force..."
    if bash "$SCRIPT_DIR/init-node-tls.sh" --take-over < /dev/null > "$TEMP_DIR/take-over.log" 2>&1; then
        log_success "NODEs that connect here don't go back to an earlier installation"
    else
        tail -5 "$TEMP_DIR/take-over.log"
        log_warning "This installation has the same number as the one before (the reason is above). Keep the other one stopped. Then run: scripts/init-node-tls.sh --take-over, and restart the Coordinator"
    fi
fi

# -----------------------------------------------------------------------------
# Docker volumes
# -----------------------------------------------------------------------------
log_step "Restoring Docker volumes..."
shopt -s nullglob
for vol_file in "$BACKUP_PATH"/volumes/*.tar.gz; do
    key=$(basename "$vol_file" .tar.gz)
    if [[ "$key" == "$PG_VOLUME_KEY" ]]; then
        continue  # restored from the dump below
    fi
    if ! awk -F'\t' -v key="$key" '$1 == key && $3 > 0 {found = 1} END {exit !found}' "$VOLUMES"; then
        log_warning "  $key is empty in this backup: current contents kept"
        continue
    fi
    has_place "$key" || continue # said above
    vol=$(volume_for_key "$PROJECT" "$key")
    if [[ -z "$vol" ]]; then
        vol="${PROJECT}_${key}"
        docker_cmd volume create --label "com.docker.compose.project=$PROJECT" \
            --label "com.docker.compose.volume=$key" "$vol" >/dev/null
    fi
    if in_volume "$vol:/data" sh -c 'find /data -mindepth 1 -delete && tar xzf - -C /data' < "$vol_file"; then
        log_success "  $vol restored"
    else
        log_error "  Failed to restore volume $vol"
        exit 1
    fi
done

# -----------------------------------------------------------------------------
# OpenBao, from its snapshot, into an empty volume. Older backups have its files
# among the volumes above.
# -----------------------------------------------------------------------------
if [[ -s "$BACKUP_PATH/vault/openbao.snap" ]]; then
    log_step "Restoring OpenBao..."
    vol=$(volume_for_key "$PROJECT" "$VAULT_VOLUME_KEY")
    if [[ -n "$vol" ]]; then docker_cmd volume rm "$vol" >/dev/null; fi
    docker_compose -f "$COMPOSE_FILE" up -d --no-deps openbao >/dev/null 2>&1 \
        || { log_error "OpenBao doesn't start: docker compose logs openbao"; exit 1; }
    if ! "$SCRIPT_DIR/init-openbao.sh" restore-snapshot < "$BACKUP_PATH/vault/openbao.snap"; then
        log_error "OpenBao could not be restored (see above). The backup is unchanged: run this again with the recovery kit of its installation (--recovery-kit KIT). The previous database is in $SAFETY_DUMP"
        exit 1
    fi
    log_success "OpenBao restored"
fi

# -----------------------------------------------------------------------------
# Bind-mounted data. Model files on disk are never overwritten.
# -----------------------------------------------------------------------------
log_step "Restoring bind-mounted data..."
arc="$BACKUP_PATH/config/bind-dynamo-data.tar.gz"
if [[ -f "$arc" ]]; then
    mkdir -p deploy/docker/dynamo-data
    # Only adds files that are missing: existing models stay as they are.
    if [[ "$FORMAT" == 2 ]]; then
        tar xzf "$arc" -C deploy/docker/dynamo-data --skip-old-files
    else
        tar xzf "$arc" -C deploy/docker --skip-old-files   # old backups: "dynamo-data/..." paths, models included
    fi
    log_success "  dynamo-data: missing files added, existing models kept"
fi

# -----------------------------------------------------------------------------
# PostgreSQL, into a new empty cluster
# -----------------------------------------------------------------------------
log_step "Restoring PostgreSQL..."
pgvol=$(volume_for_key "$PROJECT" "$PG_VOLUME_KEY")
if [[ -n "$pgvol" ]]; then
    docker_cmd volume rm "$pgvol" >/dev/null
fi
docker_compose -f "$COMPOSE_FILE" up -d --wait postgres
ERRLOG="$TEMP_DIR/psql-errors.log"
docker_compose -f "$COMPOSE_FILE" exec -T postgres psql -U odoo -d postgres -q -v ON_ERROR_STOP=0 \
    < "$DUMP" > /dev/null 2> "$ERRLOG" || true
# A new cluster already has the superuser role and the databases its init
# scripts create: "already exists" for those is expected. Anything else is not.
UNEXPECTED=$(grep "ERROR:" "$ERRLOG" | grep -vE 'ERROR:  (role|database) "[^"]+" already exists' || true)
if [[ -n "$UNEXPECTED" ]]; then
    log_error "PostgreSQL restore reported errors:"
    echo "$UNEXPECTED" | head -20
    log_error "The previous database is in $SAFETY_DUMP"
    exit 1
fi
log_success "PostgreSQL restored"

if [[ -s "$DECIDED" ]]; then
    log_step "Carrying over what was decided since the backup..."
    # First the tables as this version of NETTRADES has them.
    services=$(docker_compose -f "$COMPOSE_FILE" config --services)
    if [[ $'\n'"$services"$'\n' == *$'\ninfra-migrate\n'* ]] \
        && ! docker_compose -f "$COMPOSE_FILE" run --rm -T infra-migrate > "$TEMP_DIR/migrate.log" 2>&1; then
        tail -20 "$TEMP_DIR/migrate.log"
        log_error "The restored database could not be brought up to date. The services are stopped. The previous database is in $SAFETY_DUMP"
        exit 1
    fi
    write="$SCRIPT_DIR/lib/restore-write.sql"
    if ! carried=$({ sed '/^-- THE LINES/,$d' "$write"; cat "$DECIDED"; echo '\.'; sed '1,/^-- THE LINES/d' "$write"; } | in_infra 2>&1); then
        echo "$carried" | tail -20
        log_error "What was decided since the backup could not be carried over, so the services stay stopped. The previous database is in $SAFETY_DUMP"
        exit 1
    fi
    if [[ -n "$carried" ]]; then echo "  ${carried//$'\n'/$'\n'  }"; else echo "  Nothing was decided since"; fi
fi

# -----------------------------------------------------------------------------
# Start and check
# -----------------------------------------------------------------------------
log_step "Starting services..."
if ! docker_compose -f "$COMPOSE_FILE" up -d --wait --wait-timeout 300; then
    log_error "Some services did not start or are unhealthy after the restore:"
    docker_compose -f "$COMPOSE_FILE" ps -a --format '  {{.Service}}: {{.State}} {{.Status}}'
    exit 1
fi
docker_compose -f "$COMPOSE_FILE" ps --format '  {{.Service}}: {{.Status}}'
log_success "All services are running"

# -----------------------------------------------------------------------------
# Models: kept as they are; report the ones the backup listed that are gone
# -----------------------------------------------------------------------------
MANIFEST="$BACKUP_PATH/config/models-manifest.tsv"
if [[ -f "$MANIFEST" ]]; then
    missing=0
    while IFS=$'\t' read -r bytes rel; do
        [[ -n "$rel" ]] || continue
        if [[ ! -e "deploy/docker/$MODELS_SUBDIR/$rel" ]]; then
            (( missing == 0 )) && log_warning "Model files listed in the backup but missing on disk (download them again):"
            echo "    $rel ($(numfmt --to=iec "$bytes" 2>/dev/null || echo "$bytes bytes"))"
            missing=$(( missing + 1 ))
        fi
    done < "$MANIFEST"
    (( missing == 0 )) && log_success "All $(wc -l < "$MANIFEST") model files from the backup are on disk"
fi

# -----------------------------------------------------------------------------
# Clean up
# -----------------------------------------------------------------------------
echo ""
echo "============================================================"
echo " Restore Complete!"
echo "============================================================"
echo "  Backup restored from: $BACKUP_FILE"
echo "  Date: $(date)"
echo ""
echo "To check service status:"
echo "  cd $PROJECT_ROOT/deploy/docker && docker_compose ps"
echo ""
echo "To view logs:"
echo "  cd $PROJECT_ROOT/deploy/docker && docker_compose logs"
echo "============================================================"

exit 0