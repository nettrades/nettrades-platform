#!/bin/bash
# =============================================================================
# FILE: scripts/lib/backup-common.sh
# PURPOSE:
#   Helpers shared by backup.sh and restore.sh.
#
#   Compose names a volume "<project>_<key>" (for example
#   docker_postgres_data). Backups store each volume under its KEY
#   (postgres_data.tar.gz), and both scripts resolve the key to the real
#   volume through the labels Compose puts on it. The earlier scripts used
#   the bare key as the volume name, which made Docker create and back up an
#   empty volume of that name instead of the platform's data.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================

# The Compose project name (honours COMPOSE_PROJECT_NAME and `name:`).
compose_project() {
    docker_compose -f "$COMPOSE_FILE" config 2>/dev/null | sed -n 's/^name: //p' | head -1
}

# Volume keys declared in the Compose file, one per line.
compose_volume_keys() {
    docker_compose -f "$COMPOSE_FILE" config --volumes 2>/dev/null | sort -u
}

# in_volume MOUNT COMMAND [ARGUMENTS]: runs the command as root in a container
# that sees MOUNT ("volume:/data:ro") and no network. The image is Valkey's,
# which has tar, du and find and is on every Coordinator already, so that a
# backup needs no download and works without the internet.
VOLUME_IMAGE=""
in_volume() {
    local mount="$1" command="$2"
    shift 2
    if [[ -z "$VOLUME_IMAGE" ]]; then
        VOLUME_IMAGE="$(docker_compose -f "$COMPOSE_FILE" config --images valkey 2>/dev/null | head -1)"
        if [[ -z "$VOLUME_IMAGE" ]]; then
            log_error "The image of the service valkey isn't in $COMPOSE_FILE." >&2
            return 1
        fi
    fi
    docker_cmd run --rm -i --network none -v "$mount" --entrypoint "$command" "$VOLUME_IMAGE" "$@"
}

# The real Docker volume for KEY in PROJECT, or nothing if it does not exist.
volume_for_key() {
    local project="$1" key="$2"
    docker_cmd volume ls -q \
        --filter "label=com.docker.compose.project=$project" \
        --filter "label=com.docker.compose.volume=$key" | head -1
}

# OpenBao has a snapshot of its own when it is open. While it is closed or
# stopped, nothing writes to its files, and they are copied like any volume.
export VAULT_VOLUME_KEY="openbao_data"
vault_is_open() {
    docker_compose -f "$COMPOSE_FILE" exec -T openbao bao status >/dev/null 2>&1
}

# ---- encrypted archives (BACKUP_ENCRYPT) ---------------------------------------
# gpg with a random key from a file: AES-256, and a check that nothing was
# changed. The key is one of the key files, so the recovery kit holds it.
export BACKUP_KEY_FILE="deploy/docker/secrets/backup/key"

# backup_gpg KEYFILE ARGS...: gpg that knows nothing of this person's own keys.
backup_gpg() {
    local key="$1" home rc=0; shift
    home="$(mktemp -d)" || return 1
    gpg --homedir "$home" --no-options --batch --quiet --no-tty --pinentry-mode loopback \
        --passphrase-file "$key" "$@" || rc=$?
    gpgconf --homedir "$home" --kill gpg-agent >/dev/null 2>&1 || true
    rm -rf "${home:?}"
    return "$rc"
}
# From standard input to standard output.
backup_encrypt() { backup_gpg "$1" --symmetric --cipher-algo AES256 --compress-algo none; }
backup_decrypt() { backup_gpg "$1" --decrypt; }

# Model files are never backed up: they are large and can be downloaded
# again (ADR-041). The backup records which ones existed instead.
export MODELS_SUBDIR="dynamo-data/models"

# Write "<bytes>\t<path relative to models/>" for every model file.
write_models_manifest() {
    local models_dir="$1" out="$2"
    if [[ -d "$models_dir" ]]; then
        (cd "$models_dir" && find . -type f -printf '%s\t%P\n' | sort -k2) > "$out"
    else
        : > "$out"
    fi
}
