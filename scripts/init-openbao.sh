#!/bin/bash
# =============================================================================
# FILE: scripts/init-openbao.sh
# =============================================================================
# PURPOSE:
#   First-run initialisation, idempotent unsealing and token upkeep for OpenBao.
#
#   Usage:  init-openbao.sh [ensure]        init / unseal / repair (default)
#           init-openbao.sh prepare         create the secret directories only
#           init-openbao.sh renew           renew the services' token now
#           init-openbao.sh rotate-token    issue a fresh periodic token
#           printf %s "$VALUE" | init-openbao.sh put NAME [TENANT]
#
#   Runs from phase-deploy.sh after `docker compose up -d`. The openbao-unseal
#   sidecar unseals and renews on its own; it does NOT call this script.
#
# LAYOUT (changed; the old flat layout is migrated automatically):
#   deploy/docker/secrets/unseal/openbao_unseal   mounted ONLY into openbao-unseal
#   deploy/docker/secrets/app/openbao_token       read-only token mounted into
#                                                 the services that read secrets
#
#   Why split: `bao operator generate-root` needs nothing but the unseal key, so
#   anything that can read that key can mint a new root token (reproduced
#   against OpenBao 2.5.0), which undoes revoking the root token at init. The
#   application containers must therefore never see the unseal key.
#
# TOKEN (changed): an ORPHAN, PERIODIC token, renewed daily by the sidecar. The previous
#   `-ttl=87600h` was silently capped to the server maximum: the token actually
#   received 32 days and then expired, and nothing renewed it, so every service
#   reading secrets would have started failing about a month after install.
#
# WRITES: the services' token is read-only by design. Operators store secrets
#   with the `put` mode, which derives a short-lived root token from the unseal
#   key, writes, and revokes it. The value is read from stdin, never argv.
#
# TESTING: with BAO_LOCAL=1 the `bao` binary on PATH is used directly instead of
#   `docker compose exec openbao`; NETTRADES_SECRETS_DIR / NETTRADES_ENV_FILE
#   relocate the files. (tests/test_openbao_init.py drives a real server.)
# =============================================================================
#
# SPDX-License-Identifier: BUSL-1.1 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending.
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yaml"
SECRETS_DIR="${NETTRADES_SECRETS_DIR:-$DEPLOY_DIR/secrets}"
ENV_FILE="${NETTRADES_ENV_FILE:-$DEPLOY_DIR/.env}"
UNSEAL_DIR="$SECRETS_DIR/unseal"
TOKEN_DIR="$SECRETS_DIR/app"
UNSEAL_FILE="$UNSEAL_DIR/openbao_unseal"
TOKEN_FILE="$TOKEN_DIR/openbao_token"
TOKEN_PERIOD="${OPENBAO_TOKEN_PERIOD:-720h}"

# -----------------------------------------------------------------------------
# Logging (self-contained; this script may run outside nettrades-setup.sh)
# -----------------------------------------------------------------------------
log()  { printf '[openbao-init] %s\n' "$*"; }
warn() { printf '[openbao-init] WARN: %s\n' "$*" >&2; }
die()  { printf '[openbao-init] ERROR: %s\n' "$*" >&2; exit 1; }

# bao <args...>: run inside the container (or locally with BAO_LOCAL=1).
# Callers write `bao bao status` / `bao env BAO_TOKEN=... bao ...`.
bao() {
    if [[ -n "${BAO_LOCAL:-}" ]]; then
        command "$@"
    else
        docker compose -f "$COMPOSE_FILE" exec -T openbao "$@"
    fi
}

# json '<python expression over d>' < input
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

# -----------------------------------------------------------------------------
# Directories, legacy migration, host uid
# -----------------------------------------------------------------------------
prepare_dirs() {
    mkdir -p "$UNSEAL_DIR" "$TOKEN_DIR"
    chmod 700 "$SECRETS_DIR" "$UNSEAL_DIR" "$TOKEN_DIR"
}

migrate_legacy() {
    local old new
    for pair in "openbao_unseal:$UNSEAL_FILE" "openbao_token:$TOKEN_FILE"; do
        old="$SECRETS_DIR/${pair%%:*}"; new="${pair#*:}"
        if [[ -f "$old" && ! -f "$new" ]]; then
            mv "$old" "$new"; chmod 600 "$new"
            log "migrated $(basename "$old") into the split layout"
        fi
    done
}

# The sidecar runs as the host user so it can read the 0600 files; record the
# ids where `docker compose` (any caller) will find them.
ensure_host_ids() {
    [[ -f "$ENV_FILE" ]] || return 0
    grep -q '^HOST_UID=' "$ENV_FILE" || printf 'HOST_UID=%s\n' "$(id -u)" >> "$ENV_FILE"
    grep -q '^HOST_GID=' "$ENV_FILE" || printf 'HOST_GID=%s\n' "$(id -g)" >> "$ENV_FILE"
}

write_secret_file() {  # path value
    ( umask 077; printf '%s' "$2" > "$1" )
    chmod 600 "$1"
}

# -----------------------------------------------------------------------------
# Tokens
# -----------------------------------------------------------------------------
POLICY='path "secret/data/nettrades/*" {
  capabilities = ["read"]
}
path "secret/metadata/nettrades/*" {
  capabilities = ["read", "list"]
}'

# -orphan is essential. A token created by root is root's CHILD, and `token revoke`
# revokes children too, so revoking root (as init does, and as release_root does for
# the temporary root) used to kill the service token immediately: openbao_token was
# dead on arrival and every secret read would have returned 403. Reproduced against
# OpenBao 2.5.0; verify-deployment.sh only checked that the file existed.
create_service_token() {  # root_token -> prints the new periodic, orphan token
    bao env BAO_TOKEN="$1" bao token create -orphan -policy=nettrades-read \
        -period="$TOKEN_PERIOD" -display-name=nettrades-services -format=json \
        | json 'd["auth"]["client_token"]'
}

token_is_periodic() {  # token -> exit 0 if it has a period (renewable forever)
    local p
    p="$(bao env BAO_TOKEN="$1" bao token lookup -format=json 2>/dev/null \
        | json 'd["data"].get("period", 0)' 2>/dev/null)" || return 1
    [[ "${p:-0}" != "0" && "${p:-0}" != "None" ]]
}

ROOT_TOKEN=""
release_root() {
    if [[ -n "$ROOT_TOKEN" ]]; then
        bao env BAO_TOKEN="$ROOT_TOKEN" bao token revoke -self >/dev/null 2>&1 \
            || warn "temporary root token could not be revoked; revoke it manually"
        ROOT_TOKEN=""
    fi
}

# Derive a short-lived root token from the unseal key; revoked on exit.
acquire_root() {
    [[ -f "$UNSEAL_FILE" ]] || die "cannot derive a root token: $UNSEAL_FILE is missing"
    local key nonce otp enc
    key="$(cat "$UNSEAL_FILE")"
    bao bao operator generate-root -cancel >/dev/null 2>&1 || true
    local init; init="$(bao bao operator generate-root -init -format=json)"
    nonce="$(echo "$init" | json 'd["nonce"]')"; otp="$(echo "$init" | json 'd["otp"]')"
    enc="$(bao bao operator generate-root -nonce="$nonce" -format=json "$key" \
        | json 'd["encoded_token"]')"
    ROOT_TOKEN="$(bao bao operator generate-root -decode="$enc" -otp="$otp")"
    trap release_root EXIT
}

rotate_token() {
    acquire_root
    local old="" new
    [[ -f "$TOKEN_FILE" ]] && old="$(cat "$TOKEN_FILE")"
    new="$(create_service_token "$ROOT_TOKEN")"
    write_secret_file "$TOKEN_FILE" "$new"
    if [[ -n "$old" ]]; then
        bao env BAO_TOKEN="$ROOT_TOKEN" bao token revoke "$old" >/dev/null 2>&1 || true
    fi
    log "issued a periodic service token (period $TOKEN_PERIOD, renewed daily by openbao-unseal)"
    release_root
}

renew_token() {
    [[ -f "$TOKEN_FILE" ]] || die "$TOKEN_FILE is missing"
    bao env BAO_TOKEN="$(cat "$TOKEN_FILE")" bao token renew >/dev/null \
        || die "renewal failed (token expired?); run: $0 rotate-token"
    log "service token renewed"
}

put_secret() {  # NAME [TENANT]; value on stdin
    local name="${1:-}" tenant="${2:-global}" value
    [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]{0,127}$ ]] || die "invalid secret name: '$name'"
    [[ "$tenant" =~ ^[a-z0-9][a-z0-9_.-]{0,62}$ && "$tenant" != *..* ]] || die "invalid tenant: '$tenant'"
    value="$(cat)"
    [[ -n "$value" ]] || die "no value on stdin"
    acquire_root
    # `NAME=-` makes the CLI read the value from stdin, so it never appears in a process list.
    if ! printf '%s' "$value" | bao env BAO_TOKEN="$ROOT_TOKEN" bao kv patch \
            -mount=secret "nettrades/$tenant" "$name=-" >/dev/null 2>&1; then
        printf '%s' "$value" | bao env BAO_TOKEN="$ROOT_TOKEN" bao kv put \
            -mount=secret "nettrades/$tenant" "$name=-" >/dev/null
    fi
    log "stored $name for tenant $tenant"
    release_root
}

# -----------------------------------------------------------------------------
# ensure: wait, initialise on first run, unseal, repair the token
# -----------------------------------------------------------------------------
ensure() {
    prepare_dirs
    migrate_legacy
    ensure_host_ids

    log "waiting for OpenBao API..."
    # `bao status` exits 2 when the vault is uninitialised or sealed. Piping it
    # straight into `grep -q` under `set -o pipefail` therefore counted that as a
    # failure, so on a first install this loop never broke and always burned its
    # full 120 s. Capture the output first and test the text, not the exit code.
    local STATUS=""
    for _ in $(seq 1 60); do
        STATUS="$(bao bao status 2>&1 || true)"
        if grep -q "Initialized" <<<"$STATUS"; then
            break
        fi
        sleep 2
    done
    grep -q "Initialized" <<<"$STATUS" || die "OpenBao API did not become reachable"

    if grep -q "Initialized.*false" <<<"$STATUS"; then
        log "first run — initialising"
        local INIT_JSON UNSEAL_KEY root
        INIT_JSON="$(bao bao operator init -key-shares=1 -key-threshold=1 -format=json)"
        UNSEAL_KEY="$(echo "$INIT_JSON" | json 'd["unseal_keys_b64"][0]')"
        root="$(echo "$INIT_JSON" | json 'd["root_token"]')"
        write_secret_file "$UNSEAL_FILE" "$UNSEAL_KEY"
        log "unsealing"
        bao bao operator unseal "$UNSEAL_KEY" >/dev/null
        log "mounting kv v2 at secret/"
        bao env BAO_TOKEN="$root" bao secrets enable -path=secret -version=2 kv >/dev/null 2>&1 || \
            warn "kv mount already existed"
        log "writing nettrades-read policy"
        printf '%s\n' "$POLICY" | bao env BAO_TOKEN="$root" bao policy write nettrades-read - >/dev/null
        log "creating periodic service token"
        write_secret_file "$TOKEN_FILE" "$(create_service_token "$root")"
        log "revoking root token"
        bao env BAO_TOKEN="$root" bao token revoke "$root" >/dev/null 2>&1 || \
            warn "root token could not be revoked; revoke manually"
        log "initialisation complete"
        return 0
    fi

    if grep -q "Sealed.*true" <<<"$STATUS"; then
        [[ -f "$UNSEAL_FILE" ]] || die "vault is sealed but $UNSEAL_FILE is missing"
        log "unsealing"
        bao bao operator unseal "$(cat "$UNSEAL_FILE")" >/dev/null
    fi

    [[ -f "$TOKEN_FILE" ]] || die "vault is open but $TOKEN_FILE is missing (run: $0 rotate-token)"
    if ! token_is_periodic "$(cat "$TOKEN_FILE")"; then
        warn "service token is not periodic (or has expired): replacing it"
        rotate_token
    fi
    log "ready"
}

case "${1:-ensure}" in
    ensure)        ensure ;;
    prepare)       prepare_dirs; migrate_legacy; ensure_host_ids ;;
    renew)         renew_token ;;
    rotate-token)  prepare_dirs; migrate_legacy; rotate_token ;;
    put)           shift; put_secret "$@" ;;
    *)             die "usage: $0 [ensure|prepare|renew|rotate-token|put NAME [TENANT]]" ;;
esac
