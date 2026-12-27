#!/bin/bash
# =============================================================================
# FILE: scripts/backup.sh
# =============================================================================
# PURPOSE:
#   Creates a complete backup of the NETTRADES platform.
#   Backs up:
#     - PostgreSQL: every database, as one consistent pg_dumpall
#     - OpenBao: a snapshot it makes itself (init-openbao.sh snapshot)
#     - Docker volumes of this Compose project (uploaded files, Grafana,
#       ...), found by their Compose labels. The volumes of PostgreSQL and
#       OpenBao are not copied while these run: the dump and the snapshot are
#       their consistent copies.
#     - Bind-mounted data (dynamo-data except the models)
#     - Configuration (.env, docker-compose.yaml)
#
#   NOT backed up: model files (dynamo-data/models and dynamo-data/embedder). They are
#   large and can be downloaded again (ADR-041). The backup records which
#   models existed (config/models-manifest.tsv), and restore.sh keeps the
#   models that are on disk and lists the missing ones.
#
#   The backup is written as one .tar.gz, readable only by its owner (it
#   contains .env). It refuses to start without enough free space, and a
#   failed step fails the backup instead of reporting success.
#
#   With BACKUP_ENCRYPT=true in .env, or --encrypt, the archive is encrypted
#   (.tar.gz.gpg), so that it can be kept anywhere. Its key is made the first
#   time, in deploy/docker/secrets/backup, and goes into the recovery kit: on
#   another computer, the archive opens only with that kit.
#
# ENVIRONMENT:
#   NETTRADES_BACKUP_RESERVE_BYTES  free space to leave on the disk after
#                                   the backup (default 2 GiB)
#   NETTRADES_BACKUP_RETENTION_DAYS local backups to keep, in days (30)
#
# USAGE:
#   ./backup.sh [--output-dir /path/to/backups] [--remote] [--encrypt] [--auto]
#
# NEW (2026-11):
#   --remote  Upload the compressed archive to BACKUP_REPOSITORY via restic.
#             Requires BACKUP_REPOSITORY and BACKUP_PASSWORD to be set in
#             .env, and restic to be installed on the host.
#             If BACKUP_REPOSITORY is empty, --remote is a no-op (warning).
#
# RESTORE:
#   See restore.sh for restoring from a backup.
#
# EXAMPLES:
#   ./backup.sh                          # Local backup only
#   ./backup.sh --remote                 # Local + upload to BACKUP_REPOSITORY
#   ./backup.sh --output-dir /mnt/backup # Custom local directory
#   ./backup.sh --auto                   # Non-interactive mode
# =============================================================================

set -euo pipefail
umask 077   # the backup contains .env and every database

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
source "$SCRIPT_DIR/lib/key-files.sh"

COMPOSE_FILE="deploy/docker/docker-compose.yaml"
PG_VOLUME_KEY="${NETTRADES_PG_VOLUME_KEY:-postgres_data}"
RESERVE_BYTES="${NETTRADES_BACKUP_RESERVE_BYTES:-2147483648}"
RETENTION_DAYS="${NETTRADES_BACKUP_RETENTION_DAYS:-30}"

# -----------------------------------------------------------------------------
# Parse arguments
# -----------------------------------------------------------------------------
AUTO="${AUTO:-false}"
BACKUP_DIR=""
REMOTE=false               # NEW
ENCRYPT=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --output-dir)
            BACKUP_DIR="$2"
            shift 2
            ;;
        --auto)
            AUTO=true
            shift
            ;;
        --remote)          # NEW
            REMOTE=true
            shift
            ;;
        --encrypt)
            ENCRYPT=true
            shift
            ;;
        --help)
            echo "Usage: $0 [--output-dir /path/to/backups] [--remote] [--encrypt] [--auto]"
            echo "  --output-dir   Directory to store backups (default: ~/.nettrades/backups)"
            echo "  --remote       Upload to BACKUP_REPOSITORY via restic"
            echo "  --encrypt      Encrypt the archive (always, with BACKUP_ENCRYPT=true in .env)"
            echo "  --auto         Non-interactive mode"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

# -----------------------------------------------------------------------------
# Set default backup directory if not specified
# -----------------------------------------------------------------------------
if [[ -z "$BACKUP_DIR" ]]; then
    BACKUP_DIR="$HOME/.nettrades/backups"
fi

mkdir -p "$BACKUP_DIR"
log_info "Backup directory: $BACKUP_DIR"

# Encrypted or not. A value that isn't clear stops the backup: it must not
# write a readable archive that somebody believes to be encrypted.
if [[ -z "$ENCRYPT" ]]; then
    ENCRYPT="$(sed -n "s/^BACKUP_ENCRYPT=[\"']\{0,1\}\([^\"']*\).*/\1/p" deploy/docker/.env 2>/dev/null | tail -1)"
fi
case "${ENCRYPT,,}" in
    true|yes|on|1)      ENCRYPT=true ;;
    ""|false|no|off|0)  ENCRYPT=false ;;
    *) log_error "BACKUP_ENCRYPT in deploy/docker/.env must be true or false."; exit 1 ;;
esac
# The parts are put together here. An archive that is encrypted because its
# folder can be anywhere (a network drive) has its parts on this computer.
STAGE_DIR="$BACKUP_DIR"
SUFFIX=".tar.gz"
if [[ "$ENCRYPT" == true ]]; then
    command -v gpg >/dev/null || { log_error "Encrypting needs gpg: sudo apt install gpg"; exit 1; }
    STAGE_DIR="$HOME/.nettrades/backups"
    SUFFIX=".tar.gz.gpg"
    mkdir -p "$STAGE_DIR"
    if [[ ! -s "$BACKUP_KEY_FILE" ]]; then
        mkdir -p "$(dirname "$BACKUP_KEY_FILE")"
        (umask 077; od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$BACKUP_KEY_FILE")
        log_info "Made the key for encrypted backups. It goes into the next recovery kit."
    fi
fi

# How Docker is called (with or without sudo), decided once for this script.
init_docker_cmd

# -----------------------------------------------------------------------------
# Check if Docker Compose stack is running
# -----------------------------------------------------------------------------
if ! docker_compose -f deploy/docker/docker-compose.yaml ps &>/dev/null; then
    log_warning "Docker Compose stack is not running. Some services may not be available."
    if [[ "$AUTO" != true ]]; then
        read -rp "Continue anyway? (y/N): " cont
        if [[ ! "$cont" =~ ^[Yy]$ ]]; then
            exit 1
        fi
    fi
fi

# -----------------------------------------------------------------------------
# One backup at a time: the nightly one and the one before an update can fall
# together. The second waits. The lock ends with this program.
# -----------------------------------------------------------------------------
if command -v flock &>/dev/null; then
    exec {BACKUP_LOCK}> "$BACKUP_DIR/.lock"
    if ! flock -w "${NETTRADES_BACKUP_WAIT:-7200}" "$BACKUP_LOCK"; then
        log_error "Another backup is still running."
        exit 1
    fi
fi

# -----------------------------------------------------------------------------
# Generate timestamp and backup name
# -----------------------------------------------------------------------------
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_NAME="nettrades-backup-$TIMESTAMP"
BACKUP_PATH="$STAGE_DIR/$BACKUP_NAME"
ARCHIVE="$BACKUP_NAME$SUFFIX"

# Leftovers of an interrupted run are never valid backups.
find "$BACKUP_DIR" -maxdepth 1 -name 'nettrades-backup-*.partial' -delete 2>/dev/null || true

PROJECT="$(compose_project)"
if [[ -z "$PROJECT" ]]; then
    log_error "Cannot read the Compose project from $COMPOSE_FILE"
    exit 1
fi

# -----------------------------------------------------------------------------
# Free space: the backup needs room for its folder AND its archive. Running
# out of space half-way through left a truncated archive and, on WSL, a
# read-only Ubuntu disk.
# -----------------------------------------------------------------------------
log_step "Checking free space..."
estimate=0
pg_bytes=$(docker_compose -f "$COMPOSE_FILE" exec -T postgres psql -U odoo -d postgres -tAc \
    "SELECT COALESCE(sum(pg_database_size(datname)),0) FROM pg_database" 2>/dev/null | tr -dc '0-9' || true)
estimate=$(( estimate + ${pg_bytes:-0} ))
for key in $(compose_volume_keys); do
    [[ "$key" == "$PG_VOLUME_KEY" ]] && continue
    vol=$(volume_for_key "$PROJECT" "$key")
    [[ -z "$vol" ]] && continue
    b=$(in_volume "$vol:/data:ro" du -sb /data 2>/dev/null < /dev/null | cut -f1 || true)
    estimate=$(( estimate + ${b:-0} ))
done
if [[ -d deploy/docker/dynamo-data ]]; then
    b=$(du -sb --exclude=models --exclude=embedder deploy/docker/dynamo-data 2>/dev/null | cut -f1 || true)
    estimate=$(( estimate + ${b:-0} ))
fi
needed=$(( 2 * estimate + RESERVE_BYTES ))
free_bytes() { df -PB1 "$1" 2>/dev/null | awk 'NR==2{print $4}'; }
avail=$(free_bytes "$BACKUP_DIR"); avail=${avail:-0}
stage=$(free_bytes "$STAGE_DIR"); stage=${stage:-0}
(( stage < avail )) && avail=$stage
human() { numfmt --to=iec "$1" 2>/dev/null || echo "$1 bytes"; }
if (( avail < needed )); then
    log_error "Not enough free space in $BACKUP_DIR: need $(human "$needed"), have $(human "$avail")."
    exit 1
fi
# WSL: Ubuntu's disk is a file on a Windows drive that grows as it fills,
# so that drive's free space is the real limit.
if [[ "$(detect_wsl)" == true && -d /mnt/c ]]; then
    winfree=$(free_bytes /mnt/c); winfree=${winfree:-0}
    if (( winfree > 0 && winfree < needed )); then
        log_error "Not enough free space on Windows drive C: (WSL's disk grows there): need $(human "$needed"), have $(human "$winfree")."
        exit 1
    fi
fi
log_success "Free space OK: need about $(human "$needed"), have $(human "$avail")"

log_info "Creating backup: $BACKUP_NAME"
mkdir -p "$BACKUP_PATH"
# The parts never stay behind, also when the backup is interrupted.
trap 'rm -rf "${BACKUP_PATH:?}"' EXIT
echo 2 > "$BACKUP_PATH/format"   # restore.sh reads this

# -----------------------------------------------------------------------------
# 1. Backup PostgreSQL using pg_dumpall
# -----------------------------------------------------------------------------
log_step "Backing up PostgreSQL..."
mkdir -p "$BACKUP_PATH/postgres"

# A backup without the databases is not a backup: fail, so the
# BackupTooOld alert fires, instead of reporting success.
if docker_compose -f "$COMPOSE_FILE" exec -T postgres pg_dumpall -U odoo > "$BACKUP_PATH/postgres/dumpall.sql" \
    && [[ -s "$BACKUP_PATH/postgres/dumpall.sql" ]]; then
    log_success "PostgreSQL backup complete ($(du -h "$BACKUP_PATH/postgres/dumpall.sql" | cut -f1))"
else
    log_error "PostgreSQL dump failed (is the postgres service running?). No backup was made."
    rm -rf "$BACKUP_PATH"
    exit 1
fi

# -----------------------------------------------------------------------------
# 2. Backup Docker volumes using tar
# -----------------------------------------------------------------------------
log_step "Backing up Docker volumes..."
mkdir -p "$BACKUP_PATH/volumes"

# OpenBao first: its own snapshot when it is open, else its files as they are.
VAULT_SNAPSHOT=false
if [[ -n "$(volume_for_key "$PROJECT" "$VAULT_VOLUME_KEY")" ]] && vault_is_open; then
    mkdir -p "$BACKUP_PATH/vault"
    if "$SCRIPT_DIR/init-openbao.sh" snapshot > "$BACKUP_PATH/vault/openbao.snap" \
        && gzip -t < "$BACKUP_PATH/vault/openbao.snap"; then
        VAULT_SNAPSHOT=true
        log_success "  OpenBao: snapshot made ($(du -h "$BACKUP_PATH/vault/openbao.snap" | cut -f1))"
    else
        log_error "  OpenBao is open, but made no snapshot (see above). No backup was made."
        rm -rf "$BACKUP_PATH"
        exit 1
    fi
fi

# Each volume is stored under its Compose KEY and found by its Compose
# labels: Docker names it "<project>_<key>", so using the bare key made
# Docker create, and back up, a new empty volume instead.
for key in $(compose_volume_keys); do
    if [[ "$key" == "$PG_VOLUME_KEY" ]]; then
        log_info "  $key: in the PostgreSQL dump (a live copy of its files would be inconsistent)"
        continue
    fi
    if [[ "$key" == "$VAULT_VOLUME_KEY" && "$VAULT_SNAPSHOT" == true ]]; then
        continue
    fi
    vol=$(volume_for_key "$PROJECT" "$key")
    if [[ -z "$vol" ]]; then
        log_info "  $key: no volume yet (service never started), skipped"
        continue
    fi
    # tar runs in a container (root can read every file) and writes to
    # stdout, so the archive belongs to this user and keeps umask 077.
    if in_volume "$vol:/data:ro" tar czf - -C /data . < /dev/null > "$BACKUP_PATH/volumes/$key.tar.gz"; then
        log_success "  Volume $vol backed up as $key ($(du -h "$BACKUP_PATH/volumes/$key.tar.gz" | cut -f1))"
    else
        log_error "  Failed to back up volume $vol. No backup was made."
        rm -rf "$BACKUP_PATH"
        exit 1
    fi
done

# -----------------------------------------------------------------------------
# 3. Backup configuration files
# -----------------------------------------------------------------------------
log_step "Backing up configuration files..."
mkdir -p "$BACKUP_PATH/config"

# Bind-mounted data, archived from inside the directory ("./..."; format 2).
# Model files are excluded and listed in models-manifest.tsv instead.
if [[ -d deploy/docker/dynamo-data ]]; then
    if in_volume "$PROJECT_ROOT/deploy/docker/dynamo-data:/data:ro" \
        tar czf - -C /data --exclude=./models --exclude=./embedder . < /dev/null > "$BACKUP_PATH/config/bind-dynamo-data.tar.gz"; then
        log_success "  dynamo-data (bind mount) backed up"
    else
        log_error "  Failed to back up dynamo-data. No backup was made."
        rm -rf "$BACKUP_PATH"
        exit 1
    fi
fi
write_models_manifest "deploy/docker/$MODELS_SUBDIR" "$BACKUP_PATH/config/models-manifest.tsv"
log_info "  Models not backed up (downloadable again); $(wc -l < "$BACKUP_PATH/config/models-manifest.tsv") listed in models-manifest.tsv"

# Backup .env file
if [[ -f "deploy/docker/.env" ]]; then
    cp "deploy/docker/.env" "$BACKUP_PATH/config/.env"
    log_success "  .env backed up"
else
    log_warning "  .env file not found"
fi

# Backup docker-compose.yaml
if [[ -f "deploy/docker/docker-compose.yaml" ]]; then
    cp "deploy/docker/docker-compose.yaml" "$BACKUP_PATH/config/docker-compose.yaml"
    log_success "  docker-compose.yaml backed up"
fi

# -----------------------------------------------------------------------------
# 4. Create metadata file
# -----------------------------------------------------------------------------
log_step "Creating metadata..."
cat > "$BACKUP_PATH/metadata.txt" << EOF
NETTRADES Backup
===============
Date: $(date)
Host: $(hostname)
User: $(whoami)
Platform: $(detect_platform)
OS: $(detect_os)
Backup Tool: $0
Project Root: $PROJECT_ROOT
Backup Size: $(du -sh "$BACKUP_PATH" | cut -f1)
Format: 2 (volumes by Compose key; models listed, not included)
Compose project: $PROJECT

Docker Version: $(docker --version 2>/dev/null || echo "N/A")
Docker Compose Version: $(docker_compose version 2>/dev/null || echo "N/A")
PostgreSQL Version: $(docker_compose -f deploy/docker/docker-compose.yaml exec -T postgres psql -U odoo -c "SELECT version();" 2>/dev/null | head -1 || echo "N/A")

Files backed up:
- PostgreSQL dump: $BACKUP_PATH/postgres/dumpall.sql
- Volumes: $BACKUP_PATH/volumes/
- Configuration: $BACKUP_PATH/config/
EOF

log_success "Metadata created"

# -----------------------------------------------------------------------------
# 5. Verify the backup
# -----------------------------------------------------------------------------
log_step "Verifying backup..."

# Check PostgreSQL dump
if [[ -f "$BACKUP_PATH/postgres/dumpall.sql" ]]; then
    if grep -q "PostgreSQL" "$BACKUP_PATH/postgres/dumpall.sql" 2>/dev/null; then
        log_success "  PostgreSQL dump verified"
    else
        log_warning "  PostgreSQL dump may be invalid"
    fi
fi

# Check volume backups
VOLUME_BACKUPS=$(find "$BACKUP_PATH/volumes" -name "*.tar.gz" 2>/dev/null | wc -l)
if [[ "$VOLUME_BACKUPS" -gt 0 ]]; then
    log_success "  $VOLUME_BACKUPS volume backups verified"
else
    log_warning "  No volume backups found"
fi

# -----------------------------------------------------------------------------
# 6. Compress the backup
# -----------------------------------------------------------------------------
log_step "Compressing backup..."
cd "$BACKUP_DIR"
# Written as .partial and renamed only once it is complete and verified, so
# a *.tar.gz is always a whole backup.
KEY="$PROJECT_ROOT/$BACKUP_KEY_FILE"
write_archive() {
    if [[ "$ENCRYPT" == true ]]; then
        tar czf - -C "$STAGE_DIR" "$BACKUP_NAME" | backup_encrypt "$KEY" > "$1" \
            && backup_decrypt "$KEY" < "$1" | gzip -t
    else
        tar czf "$1" -C "$STAGE_DIR" "$BACKUP_NAME" && gzip -t < "$1"
    fi
}
if write_archive "$ARCHIVE.partial" && mv "$ARCHIVE.partial" "$ARCHIVE"; then
    rm -rf "$BACKUP_PATH"
    FINAL_SIZE=$(du -h "$ARCHIVE" | cut -f1)
    log_success "Backup complete: $ARCHIVE ($FINAL_SIZE$([[ "$ENCRYPT" == true ]] && echo ", encrypted"))"
else
    rm -f "$ARCHIVE.partial"
    rm -rf "$BACKUP_PATH"
    log_error "Failed to compress the backup. No backup was made."
    exit 1
fi

# -----------------------------------------------------------------------------
# 7. Write Prometheus metric (NEW)
# -----------------------------------------------------------------------------
# The metric is written on every successful local backup so the
# BackupTooOld alert fires when backups stop working, regardless of
# whether off-host upload is enabled.
METRIC_DIR="$PROJECT_ROOT/deploy/docker/node-exporter-textfile"
mkdir -p "$METRIC_DIR"
MADE_AT="$(date +%s)"
UPLOADED_AT="$(sed -n 's/^nettrades_backup_last_upload_timestamp \([0-9]*\)$/\1/p' "$METRIC_DIR/nettrades_backup.prom" 2>/dev/null || true)"
# Written beside it and renamed, so nobody reads half of it. The exporter runs
# as another user, so this file, which holds no secret, is readable for all.
# scripts/backup-console.py reads it for the administrator's page.
write_metrics() {
    {
        echo "nettrades_backup_last_success_timestamp $MADE_AT"
        echo "nettrades_backup_size_bytes $(stat -c %s "$BACKUP_DIR/$ARCHIVE")"
        [[ -z "$UPLOADED_AT" ]] || echo "nettrades_backup_last_upload_timestamp $UPLOADED_AT"
    } > "$METRIC_DIR/nettrades_backup.prom.new"
    chmod 644 "$METRIC_DIR/nettrades_backup.prom.new"
    mv "$METRIC_DIR/nettrades_backup.prom.new" "$METRIC_DIR/nettrades_backup.prom"
}
write_metrics
log_info "Prometheus metric written to $METRIC_DIR/nettrades_backup.prom"

# -----------------------------------------------------------------------------
# 8. Upload to remote (NEW — only when --remote is passed)
# -----------------------------------------------------------------------------
if [[ "$REMOTE" == true ]]; then
    log_step "Uploading to remote backup repository..."

    # Load .env to pick up BACKUP_REPOSITORY and BACKUP_PASSWORD.
    ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"
    if [[ -f "$ENV_FILE" ]]; then
        set -a
        # shellcheck disable=SC1090
        source "$ENV_FILE"
        set +a
    fi

    if [[ -n "${BACKUP_REPOSITORY:-}" && "${BACKUP_UPLOAD:-true}" == false ]]; then
        # Set by scripts/backup-console.py.
        log_info "In 100% Sovereign AI nothing is sent to $BACKUP_REPOSITORY. This backup stays here."
    elif [[ -z "${BACKUP_REPOSITORY:-}" ]]; then
        log_warning "BACKUP_REPOSITORY is not set in .env — skipping remote upload."
        log_info "Set BACKUP_REPOSITORY and BACKUP_PASSWORD in .env to enable off-host backup."
    elif [[ -z "${BACKUP_PASSWORD:-}" ]]; then
        log_error "BACKUP_PASSWORD is not set in .env — cannot encrypt remote backup."
        exit 1
    elif ! command -v restic &>/dev/null; then
        log_error "restic is not installed. Install it with: sudo apt install restic"
        exit 1
    else
        export RESTIC_REPOSITORY="$BACKUP_REPOSITORY"
        export RESTIC_PASSWORD="$BACKUP_PASSWORD"

        # Initialise on first use.
        if ! restic snapshots &>/dev/null; then
            log_info "Initialising restic repository: $RESTIC_REPOSITORY"
            if ! restic init; then
                log_error "restic init failed. Check BACKUP_REPOSITORY and credentials."
                exit 1
            fi
        fi

        log_info "Uploading $ARCHIVE..."
        if restic backup \
            --tag "nettrades" \
            --tag "date=$(date +%Y-%m-%d)" \
            "$BACKUP_DIR/$ARCHIVE"; then
            log_success "Remote upload complete"
            UPLOADED_AT="$(date +%s)"
            write_metrics
        else
            log_error "restic backup failed. The local archive is intact."
            exit 1
        fi

        # Retention policy: 7 daily, 4 weekly, 12 monthly.
        # Every archive has a name and a date tag of its own, and restic keeps
        # the rule for each path by itself unless told to group by computer.
        if restic forget --tag nettrades --group-by host \
            --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune; then
            log_success "Retention policy applied"
        else
            log_warning "restic forget failed — retention not applied"
        fi
    fi
fi

# -----------------------------------------------------------------------------
# 9. Rotate old local backups (keep last 30 days)
# -----------------------------------------------------------------------------
log_step "Rotating old backups..."
# Archives, leftover folders of failed runs, and pre-restore safety dumps.
find "$BACKUP_DIR" -maxdepth 1 \( -name "nettrades-backup-*" -o -name "pre-restore-*.sql.gz" \) \
    -mtime +"$RETENTION_DAYS" -print0 2>/dev/null | while IFS= read -r -d '' old; do
    rm -rf -- "$old"
    log_info "  Removed old backup: $(basename "$old")"
done
log_success "Backup rotation complete (kept last $RETENTION_DAYS days)"

# -----------------------------------------------------------------------------
# 10. Display summary
# -----------------------------------------------------------------------------
echo ""
echo "============================================================"
echo " Backup Complete!"
echo "============================================================"
echo "  Backup Location: $BACKUP_DIR/$ARCHIVE"
echo "  Backup Size:     $FINAL_SIZE"
echo "  Date:            $(date)"
if [[ "$REMOTE" == true ]] && [[ -n "${BACKUP_REPOSITORY:-}" ]]; then
    echo "  Remote:          $BACKUP_REPOSITORY"
fi
echo ""
echo "To restore this backup, run:"
echo "  ./scripts/restore.sh $BACKUP_DIR/$ARCHIVE"
echo "============================================================"

# -----------------------------------------------------------------------------
# 11. Recovery kit reminder (#235)
# -----------------------------------------------------------------------------
# The backup does not hold the key files in deploy/docker/secrets (OpenBao's
# unseal files, the NODE TLS folders): they belong in a recovery kit, kept
# apart from the backups. Remind when no kit is newer than the last change
# to them or to .env.
latest_kit=$(find "$BACKUP_DIR" -maxdepth 1 -name 'nettrades-recovery-kit-*.ntkit' -printf '%T@ %p\n' 2>/dev/null \
    | sort -n | tail -1 | cut -d' ' -f2-)
KEY_DIR="$PROJECT_ROOT/deploy/docker"
# The same for the administrator screen (#240): what the files say now, also
# when a script could not record it at the time.
nettrades_record_key_files "$KEY_DIR" "$latest_kit" || true
if [[ -d "$KEY_DIR/secrets" ]]; then
    if [[ -z "$latest_kit" ]]; then
        log_warning "No recovery kit in $BACKUP_DIR. A backup restored on a new computer needs one to unseal OpenBao and keep NODEs enrolled:"
        echo "  ./scripts/recovery-kit.sh create --output-dir $BACKUP_DIR"
    elif [[ -n "$(find "$KEY_DIR/secrets" "$KEY_DIR/.env" -newer "$latest_kit" -print -quit 2>/dev/null)" ]]; then
        log_warning "The key files changed after the last recovery kit ($(basename "$latest_kit")). Make a new one:"
        echo "  ./scripts/recovery-kit.sh create --output-dir $BACKUP_DIR"
    fi
fi

exit 0