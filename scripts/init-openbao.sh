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
#           init-openbao.sh rotate-token    issue a fresh periodic service token
#           init-openbao.sh rotate-recover  issue a fresh periodic recovery token
#           init-openbao.sh rotate-provider-token
#                                           issue a fresh provider credential token
#           printf %s "$VALUE" | init-openbao.sh put NAME [TENANT]
#           printf %s "$VALUE" | init-openbao.sh admin-put NAME [GROUP]
#           init-openbao.sh admin-get NAME [GROUP]     value on stdout, no newline
#           init-openbao.sh connection-get NAME        the access of a connected
#                                                      system, as JSON on stdout
#           init-openbao.sh admin-delete NAME [GROUP]
#           init-openbao.sh snapshot > FILE            a consistent copy (backup.sh)
#           init-openbao.sh restore-snapshot < FILE    into an empty OpenBao (restore.sh)
#
#   ADMINISTRATOR SECRETS (#261): admin-* keep credentials that only
#   administrators use, such as Keycloak's break-glass administrator, under
#   secret/nettrades-admin/<GROUP> (default group: keycloak). No token any
#   service holds can read that path (the services' token reads
#   secret/nettrades/*, the provider token secret/nettrades-providers/*);
#   each call derives a short-lived root token and revokes it.
#
#   Runs from phase-deploy.sh after `docker compose up -d`. The openbao-unseal
#   sidecar unseals and renews on its own; it does NOT call this script.
#
# LAYOUT (split; the old flat layout is migrated automatically):
#   deploy/docker/secrets/unseal/openbao_unseal         mounted ONLY into openbao-unseal
#   deploy/docker/secrets/unseal/openbao_recover_token  mounted ONLY into openbao-unseal
#   deploy/docker/secrets/app/openbao_token             read-only token mounted into
#                                                       the services that read secrets
#   deploy/docker/secrets/provider/openbao_provider_token
#                                                       mounted ONLY into langgraph-server
#                                                       (the Coordinator) and the
#                                                       openbao-unseal sidecar (renewal)
#   deploy/docker/secrets/connectors/openbao_token      mounted ONLY into connector-gateway
#                                                       and the openbao-unseal sidecar
#   deploy/docker/secrets/gateway-key/key               what langgraph-server shows the
#                                                       connector-gateway; both mount it
#
#   The provider token (#180) may create, read, update and delete only
#   secret/nettrades-providers/*: the credentials of the inference providers
#   the administrator registers on the Coordinator. It also wraps and opens
#   the data keys of the file store (#274) with transit/nettrades-files. The
#   services' token stays read-only and cannot do either; the provider token
#   cannot read anything else.
#
#   The credentials of the business systems (#267) are split further. The
#   provider token may write and delete secret/nettrades-connections/* and
#   can't read it. The gateway's token may read it and nothing else. So only
#   the Connector Gateway ever has such a credential.
#
#   The record of changes (#621) is signed with transit/nettrades-audit, whose
#   private part never leaves OpenBao. The provider token may use it, and may put
#   a checkpoint under secret/nettrades-audit/<hour> once: it can neither change
#   nor delete one.
#
#   The assistants that people save as a file (#288) are signed with
#   transit/nettrades-packages, in the same way.
#
#   Why split: in OpenBao 2.5.x, `bao operator generate-root` needed only the
#   unseal key, so anything that could read that key could mint a new root
#   token (reproduced against 2.5.0). 2.7.3 requires a token with sudo on
#   sys/generate-root-token/* AND the unseal key. The recovery token below is
#   stored alongside the unseal key, so an attacker needs BOTH files — which
#   is strictly stronger than the 2.5.0 behaviour. The application containers
#   must never see either file.
#
# SERVICE TOKEN: an ORPHAN, PERIODIC token, renewed daily by the sidecar. The
#   previous `-ttl=87600h` was silently capped to the server maximum: the
#   token actually received 32 days and then expired, and nothing renewed it,
#   so every service reading secrets would have started failing about a month
#   after install.
#
# RECOVERY TOKEN: an ORPHAN, PERIODIC token with a narrow policy (sudo on
#   sys/generate-root-token/*, auth/token/lookup-self, auth/token/renew-self).
#   It can only bootstrap generate-root; it cannot read secrets or mint other
#   tokens. Needed on OpenBao 2.7.3+ for `rotate-token` and `put` to work.
#
# WRITES: the services' token is read-only by design. Operators store secrets
#   with the `put` mode, which derives a short-lived root token from the
#   recovery token + unseal key, writes, and revokes the root. The value is
#   read from stdin, never argv.
#
# SNAPSHOT: OpenBao's own copy of itself, complete while it is in use. It is
#   encrypted with keys that only the unseal key opens. No token that could make
#   one is kept: the mode derives a short-lived root token.
#
# TESTING: with BAO_LOCAL=1 the `bao` binary on PATH is used directly instead
#   of `docker compose exec openbao`; NETTRADES_SECRETS_DIR / NETTRADES_ENV_FILE
#   relocate the files. (tests/test_openbao_init.py drives a real server.)
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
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
RECOVER_FILE="$UNSEAL_DIR/openbao_recover_token"
TOKEN_FILE="$TOKEN_DIR/openbao_token"
PROVIDER_DIR="$SECRETS_DIR/provider"
PROVIDER_TOKEN_FILE="$PROVIDER_DIR/openbao_provider_token"
GATEWAY_DIR="$SECRETS_DIR/connectors"
GATEWAY_TOKEN_FILE="$GATEWAY_DIR/openbao_token"
GATEWAY_KEY_DIR="$SECRETS_DIR/gateway-key"
GATEWAY_KEY_FILE="$GATEWAY_KEY_DIR/key"
TOKEN_PERIOD="${OPENBAO_TOKEN_PERIOD:-720h}"

# -----------------------------------------------------------------------------
# Logging (self-contained; this script may run outside nettrades-setup.sh)
# -----------------------------------------------------------------------------
# shellcheck source=scripts/lib/key-files.sh
source "$SCRIPT_DIR/lib/key-files.sh"

log()  { printf '[openbao-init] %s\n' "$*"; }
warn() { printf '[openbao-init] WARN: %s\n' "$*" >&2; }
die()  { printf '[openbao-init] ERROR: %s\n' "$*" >&2; exit 1; }

# bao <args...>: run inside the container (or locally with BAO_LOCAL=1).
# Callers write `bao bao status` / `bao env BAO_TOKEN=... bao ...`.
# The token goes on in the environment, and keys and tokens that are values go
# through standard input (KEY=- below).
bao() {
    if [[ "$1" == env && "${2:-}" == BAO_TOKEN=* ]]; then
        local -x BAO_TOKEN="${2#BAO_TOKEN=}"
        shift 2
        if [[ -n "${BAO_LOCAL:-}" ]]; then
            command "$@"
        else
            docker compose -f "$COMPOSE_FILE" exec -T -e BAO_TOKEN openbao "$@"
        fi
    elif [[ -n "${BAO_LOCAL:-}" ]]; then
        command "$@"
    else
        docker compose -f "$COMPOSE_FILE" exec -T openbao "$@"
    fi
}

# unseal_vault KEY
unseal_vault() { printf '%s' "$1" | bao bao write sys/unseal key=- >/dev/null; }

# revoke_token BY TOKEN: revoke TOKEN with the rights of BY.
revoke_token() {
    printf '%s' "$2" | bao env BAO_TOKEN="$1" bao write auth/token/revoke token=- >/dev/null 2>&1
}

# json '<python expression over d>' < input
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

# -----------------------------------------------------------------------------
# Directories, legacy migration, host uid
# -----------------------------------------------------------------------------
prepare_dirs() {
    mkdir -p "$UNSEAL_DIR" "$TOKEN_DIR" "$PROVIDER_DIR" "$GATEWAY_DIR" "$GATEWAY_KEY_DIR"
    chmod 700 "$SECRETS_DIR" "$UNSEAL_DIR" "$TOKEN_DIR" "$PROVIDER_DIR" "$GATEWAY_DIR" \
        "$GATEWAY_KEY_DIR"
    [[ -s "$GATEWAY_KEY_FILE" ]] \
        || write_secret_file "$GATEWAY_KEY_FILE" "$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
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
# Policies
# -----------------------------------------------------------------------------
POLICY='path "secret/data/nettrades/*" {
  capabilities = ["read"]
}
path "secret/metadata/nettrades/*" {
  capabilities = ["read", "list"]
}'

# The Coordinator's own token: the provider credentials (#180), and wrapping
# and opening the data keys of the file store (#274). The key of the file
# store never leaves OpenBao: this token can use it, not read, change or
# delete it.
PROVIDER_POLICY='path "secret/data/nettrades-providers/*" {
  capabilities = ["create", "update", "read", "delete"]
}
path "secret/metadata/nettrades-providers/*" {
  capabilities = ["read", "list", "delete"]
}
path "transit/encrypt/nettrades-files" {
  capabilities = ["update"]
}
path "transit/decrypt/nettrades-files" {
  capabilities = ["update"]
}
path "secret/data/nettrades-connections/*" {
  capabilities = ["create", "update"]
}
path "transit/sign/nettrades-audit" {
  capabilities = ["update"]
}
path "transit/keys/nettrades-audit" {
  capabilities = ["read"]
}
path "transit/sign/nettrades-packages" {
  capabilities = ["update"]
}
path "transit/keys/nettrades-packages" {
  capabilities = ["read"]
}
path "secret/data/nettrades-audit/*" {
  capabilities = ["create", "read"]
}
path "secret/metadata/nettrades-audit" {
  capabilities = ["list"]
}
path "secret/metadata/nettrades-audit/" {
  capabilities = ["list"]
}
path "secret/metadata/nettrades-connections/*" {
  capabilities = ["list", "delete"]
}'

GATEWAY_POLICY='path "secret/data/nettrades-connections/*" {
  capabilities = ["read"]
}'

# Narrow recovery policy. On OpenBao 2.7.3+ the `generate-root` flow requires
# a token with sudo on sys/generate-root-token/*; this policy grants exactly
# that and nothing else. The token still needs the unseal key to advance the
# nonce (step 2 of the flow), so neither file is sufficient on its own.
RECOVER_POLICY='path "sys/generate-root-token/*" {
  capabilities = ["create", "read", "update", "delete", "sudo"]
}
path "sys/generate-root/*" {
  capabilities = ["create", "read", "update", "delete", "sudo"]
}
path "auth/token/lookup-self" {
  capabilities = ["read"]
}
path "auth/token/renew-self" {
  capabilities = ["update"]
}'

# -----------------------------------------------------------------------------
# Tokens
# -----------------------------------------------------------------------------
# -orphan is essential. A token created by root is root's CHILD, and `token
# revoke` revokes children too, so revoking root (as init does, and as
# release_root does for the temporary root) used to kill the service token
# immediately: openbao_token was dead on arrival and every secret read would
# have returned 403. Reproduced against OpenBao 2.5.0.
create_policy_token() {  # root_token policy display_name
    bao env BAO_TOKEN="$1" bao token create -orphan -policy="$2" \
        -period="$TOKEN_PERIOD" -display-name="$3" -format=json \
        | json 'd["auth"]["client_token"]'
}

create_service_token()  { create_policy_token "$1" nettrades-read    nettrades-services; }
create_recovery_token() { create_policy_token "$1" nettrades-recover nettrades-recover; }
create_provider_token() { create_policy_token "$1" nettrades-providers nettrades-providers; }
create_gateway_token()  { create_policy_token "$1" nettrades-connectors nettrades-connectors; }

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

# gen_root <recover_token_or_empty> -- <generate-root args...>
# On 2.7.3+ the recovery token is required (for sudo on generate-root-token/*).
# On 2.5.x the empty form still works (unauth). We try with the recovery token
# first; if the file is absent, we fall back to the unauthenticated form so a
# legacy 2.5.0 deployment keeps working.
gen_root() {
    local recover="${1:-}"; shift
    [[ "${1:-}" == "--" ]] && shift
    if [[ -n "$recover" ]]; then
        bao env BAO_TOKEN="$recover" bao operator generate-root "$@"
    else
        bao bao operator generate-root "$@"
    fi
}

# Derive a short-lived root token from the unseal key (+ recovery token on
# 2.7.3+); revoked on exit.
acquire_root() {
    [[ -f "$UNSEAL_FILE" ]] || die "cannot derive a root token: $UNSEAL_FILE is missing"
    local key nonce otp enc recover=""
    key="$(cat "$UNSEAL_FILE")"
    [[ -f "$RECOVER_FILE" ]] && recover="$(cat "$RECOVER_FILE")"

    local attempt
    for attempt in 1 2 3; do
        gen_root "$recover" -- -cancel >/dev/null 2>&1 || true

        local init
        if ! init="$(gen_root "$recover" -- -init -format=json)"; then
            [[ $attempt -lt 3 ]] && { sleep 1; continue; }
            if [[ -n "$recover" ]]; then
                die "generate-root -init failed after 3 attempts (recovery token expired? rotate-recover)"
            fi
            die "generate-root -init failed after 3 attempts and $RECOVER_FILE is missing"
        fi
        nonce="$(echo "$init" | json 'd["nonce"]')"
        otp="$(echo "$init" | json 'd["otp"]')"
        enc="$(printf '%s' "$key" | gen_root "$recover" -- -nonce="$nonce" -format=json - \
            | json 'd["encoded_token"]')"
        ROOT_TOKEN="$(printf '%s' "$enc" | gen_root "$recover" -- -decode=- -otp="$otp")"
        [[ -n "$ROOT_TOKEN" ]] && break
        warn "generate-root -decode returned empty (attempt $attempt/3)"
        sleep 1
    done
    [[ -n "$ROOT_TOKEN" ]] || die "generate-root -decode failed after 3 attempts"
    trap release_root EXIT
}

rotate_token() {
    acquire_root
    local old="" new
    [[ -f "$TOKEN_FILE" ]] && old="$(cat "$TOKEN_FILE")"
    new="$(create_service_token "$ROOT_TOKEN")"
    write_secret_file "$TOKEN_FILE" "$new"
    if [[ -n "$old" ]]; then
        revoke_token "$ROOT_TOKEN" "$old" || true
    fi
    log "issued a periodic service token (period $TOKEN_PERIOD, renewed daily by openbao-unseal)"
    release_root
}

rotate_recover() {
    acquire_root
    local old="" new
    [[ -f "$RECOVER_FILE" ]] && old="$(cat "$RECOVER_FILE")"
    new="$(create_recovery_token "$ROOT_TOKEN")"
    write_secret_file "$RECOVER_FILE" "$new"
    if [[ -n "$old" ]]; then
        revoke_token "$ROOT_TOKEN" "$old" || true
    fi
    log "issued a periodic recovery token (period $TOKEN_PERIOD, renewed daily by openbao-unseal)"
    release_root
}

# The key that wraps the file store's data keys (#274). Without it no file can
# be opened, so nothing here deletes it, and OpenBao refuses to.
ensure_files_key() {  # root_token
    local out
    if ! out="$(bao env BAO_TOKEN="$1" bao secrets enable transit 2>&1)"; then
        grep -q "path is already in use" <<<"$out" || die "enabling transit failed: $out"
    fi
    # Leaves a key that is there as it is.
    bao env BAO_TOKEN="$1" bao write -f transit/keys/nettrades-files type=aes256-gcm96 >/dev/null \
        || die "making the key of the file store failed"
}

# The key that signs the record of changes (#621). It can't be taken out of
# OpenBao. Who has lost it can still check what it has signed: the public key is
# in every export.
ensure_audit_key() {  # root_token
    bao env BAO_TOKEN="$1" bao write -f transit/keys/nettrades-audit type=ed25519 >/dev/null \
        || die "making the key of the record of changes failed"
}

# The key that signs the assistants that people save as a file (#288). It can't be
# taken out either: the public key is in every file.
ensure_packages_key() {  # root_token
    bao env BAO_TOKEN="$1" bao write -f transit/keys/nettrades-packages type=ed25519 >/dev/null \
        || die "making the key of the saved assistants failed"
}

# Exit 0 when the Coordinator's token may do all that PROVIDER_POLICY says: use
# the key of the file store, store the credentials of connections, and sign the
# record of changes and the saved assistants.
provider_policy_current() {
    local can
    can="$(bao env BAO_TOKEN="$(cat "$PROVIDER_TOKEN_FILE")" bao token capabilities transit/decrypt/nettrades-files 2>/dev/null)" || return 1
    [[ "$can" == *update* ]] || return 1
    can="$(bao env BAO_TOKEN="$(cat "$PROVIDER_TOKEN_FILE")" bao token capabilities secret/data/nettrades-connections/any 2>/dev/null)" || return 1
    [[ "$can" == *create* ]] || return 1
    can="$(bao env BAO_TOKEN="$(cat "$PROVIDER_TOKEN_FILE")" bao token capabilities transit/sign/nettrades-audit 2>/dev/null)" || return 1
    [[ "$can" == *update* ]] || return 1
    can="$(bao env BAO_TOKEN="$(cat "$PROVIDER_TOKEN_FILE")" bao token capabilities transit/sign/nettrades-packages 2>/dev/null)" || return 1
    [[ "$can" == *update* ]]
}

# Writes the provider policy and issues a fresh provider token, revoking the
# old one. With a root token already held ($1), it uses it; otherwise it
# derives and releases one.
issue_provider_token() {
    local root="${1:-}" own=0 old="" new
    if [[ -z "$root" ]]; then acquire_root; root="$ROOT_TOKEN"; own=1; fi
    ensure_files_key "$root"
    ensure_audit_key "$root"
    ensure_packages_key "$root"
    printf '%s\n' "$PROVIDER_POLICY" | bao env BAO_TOKEN="$root" bao policy write nettrades-providers - >/dev/null
    [[ -f "$PROVIDER_TOKEN_FILE" ]] && old="$(cat "$PROVIDER_TOKEN_FILE")"
    new="$(create_provider_token "$root")"
    write_secret_file "$PROVIDER_TOKEN_FILE" "$new"
    if [[ -n "$old" ]]; then
        revoke_token "$root" "$old" || true
    fi
    log "issued a periodic provider credential token (period $TOKEN_PERIOD, renewed daily by openbao-unseal)"
    [[ $own -eq 1 ]] && release_root
    return 0
}

# The Connector Gateway's token: it reads the credentials of the connected
# business systems, and nothing else.
issue_gateway_token() {
    local root="${1:-}" own=0 old="" new
    if [[ -z "$root" ]]; then acquire_root; root="$ROOT_TOKEN"; own=1; fi
    printf '%s\n' "$GATEWAY_POLICY" | bao env BAO_TOKEN="$root" bao policy write nettrades-connectors - >/dev/null
    [[ -f "$GATEWAY_TOKEN_FILE" ]] && old="$(cat "$GATEWAY_TOKEN_FILE")"
    new="$(create_gateway_token "$root")"
    write_secret_file "$GATEWAY_TOKEN_FILE" "$new"
    if [[ -n "$old" ]]; then
        revoke_token "$root" "$old" || true
    fi
    log "issued a periodic token for the Connector Gateway (period $TOKEN_PERIOD, renewed daily by openbao-unseal)"
    [[ $own -eq 1 ]] && release_root
    return 0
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

check_admin_args() {  # NAME GROUP
    [[ "$1" =~ ^[A-Za-z_][A-Za-z0-9_]{0,127}$ ]] || die "invalid secret name: '$1'"
    [[ "$2" =~ ^[a-z0-9][a-z0-9_-]{0,62}$ ]] || die "invalid group: '$2'"
}

admin_put() {  # NAME [GROUP]; value on stdin
    local name="${1:-}" group="${2:-keycloak}" value
    check_admin_args "$name" "$group"
    value="$(cat)"
    [[ -n "$value" ]] || die "no value on stdin"
    acquire_root
    # `NAME=-` reads the value from stdin, so it never appears in a process list.
    if ! printf '%s' "$value" | bao env BAO_TOKEN="$ROOT_TOKEN" bao kv patch \
            -mount=secret "nettrades-admin/$group" "$name=-" >/dev/null 2>&1; then
        printf '%s' "$value" | bao env BAO_TOKEN="$ROOT_TOKEN" bao kv put \
            -mount=secret "nettrades-admin/$group" "$name=-" >/dev/null
    fi
    log "stored administrator secret $name ($group)"
    release_root
}

admin_get() {  # NAME [GROUP]
    local name="${1:-}" group="${2:-keycloak}" value
    check_admin_args "$name" "$group"
    acquire_root
    if ! value="$(bao env BAO_TOKEN="$ROOT_TOKEN" bao kv get -mount=secret \
            -field="$name" "nettrades-admin/$group" 2>/dev/null)"; then
        release_root
        die "no administrator secret $name ($group)"
    fi
    release_root
    printf '%s' "$value"
}

# The access of a connected system (secret/nettrades-connections/NAME/access).
# No service but the Connector Gateway can read it. Here it is for programs of
# the server: keycloak-mail-console.py gives Keycloak the mail server (#624).
connection_get() {  # NAME
    local name="${1:-}" value
    [[ "$name" =~ ^[a-z0-9][a-z0-9-]{0,62}$ ]] || die "invalid name of a connection: '$name'"
    acquire_root
    if ! value="$(bao env BAO_TOKEN="$ROOT_TOKEN" bao kv get -mount=secret \
            -format=json "nettrades-connections/$name/access" 2>/dev/null)"; then
        release_root
        die "no access is stored for $name"
    fi
    release_root
    printf '%s' "$value" | json 'json.dumps(d["data"]["data"])'
}

admin_delete() {  # NAME [GROUP]
    local name="${1:-}" group="${2:-keycloak}"
    check_admin_args "$name" "$group"
    acquire_root
    bao env BAO_TOKEN="$ROOT_TOKEN" bao kv patch -mount=secret \
        -remove-data="$name" "nettrades-admin/$group" >/dev/null 2>&1 || true
    log "removed administrator secret $name ($group)"
    release_root
}

# Raft files that are copied while OpenBao writes may not fit together, so the
# copy is OpenBao's own.
snapshot() {
    acquire_root
    bao env BAO_TOKEN="$ROOT_TOKEN" bao operator raft snapshot save /dev/stdout \
        || die "OpenBao did not make a snapshot"
    release_root
}

# The snapshot brings its own keys and tokens with it. A new OpenBao must be
# initialised to accept it; the key and token of that moment end with it and are
# written nowhere. Afterwards the unseal key of the backup counts.
restore_snapshot() {
    local status="" init key root
    # `docker compose exec` reads the standard input of whoever calls it, so the
    # snapshot is put aside until it is its turn.
    exec 3<&0 </dev/null
    for _ in $(seq 1 60); do
        status="$(bao bao status 2>&1 || true)"
        grep -q "Initialized" <<<"$status" && break
        sleep 1
    done
    grep -q "Initialized.*false" <<<"$status" \
        || die "a snapshot is only restored into an empty OpenBao. This one has data already, or can't be reached"
    init="$(bao bao operator init -key-shares=1 -key-threshold=1 -format=json)"
    key="$(json 'd["unseal_keys_b64"][0]' <<<"$init")"
    root="$(json 'd["root_token"]' <<<"$init")"
    unseal_vault "$key"
    wait_active
    bao env BAO_TOKEN="$root" bao operator raft snapshot restore -force /dev/stdin <&3 >/dev/null \
        || die "OpenBao did not accept the snapshot"
    # It seals itself once the snapshot is in place.
    for _ in $(seq 1 60); do
        grep -q "Sealed.*true" <<<"$(bao bao status 2>&1 || true)" && break
        sleep 0.5
    done
    if [[ ! -f "$UNSEAL_FILE" ]]; then
        warn "the snapshot is restored, and sealed: $UNSEAL_FILE is missing"
        return 0
    fi
    unseal_vault "$(cat "$UNSEAL_FILE")" \
        || die "the unseal key in $UNSEAL_FILE doesn't open the snapshot: it belongs to another installation"
    wait_active
    log "snapshot restored"
}

# wait_active: after unseal, a single-node Raft server answers reads but
# refuses every write with "local node not active but active cluster node not
# found" until it has elected itself leader (issue #60): milliseconds on an
# idle machine, seconds under load. Poll until `bao status -format=json`
# reports "is_self": true, i.e. this node is the active leader (or HA is off),
# before writing. The JSON has no "ha_mode" field; that is only in the text
# output. Default budget: 120 x 0.25 s = 30 s.
wait_active() {
    local tries="${OPENBAO_ACTIVE_TRIES:-120}" interval="${OPENBAO_ACTIVE_POLL_INTERVAL:-0.25}" state=""
    for _ in $(seq 1 "$tries"); do
        state="$(bao bao status -format=json 2>/dev/null \
            | json '"active" if (not d.get("ha_enabled") or d.get("is_self")) else "standby"' 2>/dev/null || true)"
        [[ "$state" == active ]] && return 0
        sleep "$interval"
    done
    die "OpenBao is unsealed but did not become the active node (${state:-no status}); writes would fail. Check: bao status"
}

# -----------------------------------------------------------------------------
# ensure: wait, initialise on first run, unseal, repair the tokens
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
        unseal_vault "$UNSEAL_KEY"
        wait_active
        log "mounting kv v2 at secret/"
        local out
        if ! out="$(bao env BAO_TOKEN="$root" bao secrets enable -path=secret -version=2 kv 2>&1)"; then
            # Only "already mounted" is harmless; anything else is a real failure.
            grep -q "path is already in use" <<<"$out" || die "mounting kv v2 at secret/ failed: $out"
            warn "kv mount already existed"
        fi
        log "writing nettrades-read policy"
        printf '%s\n' "$POLICY" | bao env BAO_TOKEN="$root" bao policy write nettrades-read - >/dev/null
        log "writing nettrades-recover policy (for generate-root on 2.7.3+)"
        printf '%s\n' "$RECOVER_POLICY" | bao env BAO_TOKEN="$root" bao policy write nettrades-recover - >/dev/null
        log "creating periodic service token"
        write_secret_file "$TOKEN_FILE" "$(create_service_token "$root")"
        log "creating periodic recovery token"
        write_secret_file "$RECOVER_FILE" "$(create_recovery_token "$root")"
        log "writing nettrades-providers policy and its token"
        issue_provider_token "$root"
        issue_gateway_token "$root"
        log "revoking root token"
        bao env BAO_TOKEN="$root" bao token revoke -self >/dev/null 2>&1 || \
            warn "root token could not be revoked; revoke manually"
        log "initialisation complete"
        return 0
    fi

    if grep -q "Sealed.*true" <<<"$STATUS"; then
        [[ -f "$UNSEAL_FILE" ]] || die "vault is sealed but $UNSEAL_FILE is missing"
        log "unsealing"
        unseal_vault "$(cat "$UNSEAL_FILE")"
    fi
    # rotate_token below writes; wait for the election after any unseal,
    # including one the openbao-unseal sidecar has just done.
    wait_active

    [[ -f "$TOKEN_FILE" ]] || die "vault is open but $TOKEN_FILE is missing (run: $0 rotate-token)"
    if ! token_is_periodic "$(cat "$TOKEN_FILE")"; then
        warn "service token is not periodic (or has expired): replacing it"
        rotate_token
    fi

    # An install from before #180 has no provider token yet; a token that is
    # no longer periodic (or has expired) is replaced.
    if [[ ! -f "$PROVIDER_TOKEN_FILE" ]] || ! token_is_periodic "$(cat "$PROVIDER_TOKEN_FILE")"; then
        warn "provider credential token is missing or not periodic: issuing one"
        issue_provider_token
    elif ! provider_policy_current; then
        log "bringing the Coordinator's rights in OpenBao up to date"
        issue_provider_token
    fi
    if [[ ! -f "$GATEWAY_TOKEN_FILE" ]] || ! token_is_periodic "$(cat "$GATEWAY_TOKEN_FILE")"; then
        log "the Connector Gateway has no valid token yet: issuing one"
        issue_gateway_token
    fi

    if [[ ! -f "$RECOVER_FILE" ]]; then
        warn "recovery token is missing ($RECOVER_FILE): rotate-token and put will fail on 2.7.3+ until it exists"
        warn "  if you upgraded from 2.5.x, see docs/developer/rpc-fabric.md for manual recovery"
    fi
    log "ready"
}

case "${1:-ensure}" in
    ensure)         ensure ;;
    prepare)        prepare_dirs; migrate_legacy; ensure_host_ids ;;
    renew)          renew_token ;;
    rotate-token)   prepare_dirs; migrate_legacy; rotate_token ;;
    rotate-recover) prepare_dirs; migrate_legacy; rotate_recover ;;
    rotate-provider-token) prepare_dirs; migrate_legacy; issue_provider_token ;;
    rotate-gateway-token)  prepare_dirs; migrate_legacy; issue_gateway_token ;;
    put)            shift; put_secret "$@" ;;
    admin-put)      shift; admin_put "$@" ;;
    admin-get)      shift; admin_get "$@" ;;
    admin-delete)   shift; admin_delete "$@" ;;
    connection-get) shift; connection_get "$@" ;;
    snapshot)       snapshot ;;
    restore-snapshot) restore_snapshot ;;
    *)              die "usage: $0 [ensure|prepare|renew|rotate-token|rotate-recover|rotate-provider-token|rotate-gateway-token|put NAME [TENANT]|admin-put NAME [GROUP]|admin-get NAME [GROUP]|admin-delete NAME [GROUP]|connection-get NAME|snapshot|restore-snapshot]" ;;
esac

# These may have changed the key files, which the administrator screen
# reminds about (#240). When the database isn't running yet, the next backup
# records it.
case "${1:-ensure}" in
    ensure|prepare|rotate-*)
        # Not in local mode (BAO_LOCAL): then no container belongs to this run.
        [[ -n "${BAO_LOCAL:-}" ]] || nettrades_record_key_files "$DEPLOY_DIR" || true
        ;;
esac
