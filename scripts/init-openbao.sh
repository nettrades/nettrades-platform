#!/bin/bash
# =============================================================================
# FILE: scripts/init-openbao.sh
# =============================================================================
# PURPOSE:
#   First-run initialisation and idempotent unsealing of OpenBao.
#
#   Runs from one place:
#     - phase-deploy.sh, after `docker compose up -d`, before validation
#
#   The openbao-unseal sidecar does its own inline unseal loop; it does NOT
#   call this script (it has no Docker socket, so it couldn't).
#
#   It is safe to run any number of times. When the vault is already
#   initialised and unsealed and the token file exists, the script does
#   nothing and exits 0.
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
SECRETS_DIR="$DEPLOY_DIR/secrets"

# -----------------------------------------------------------------------------
# Logging (self-contained; this script may run outside nettrades-setup.sh)
# -----------------------------------------------------------------------------
log()  { printf '[openbao-init] %s\n' "$*"; }
warn() { printf '[openbao-init] WARN: %s\n' "$*" >&2; }
die()  { printf '[openbao-init] ERROR: %s\n' "$*" >&2; exit 1; }

mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"

# -----------------------------------------------------------------------------
# A small helper so every bao invocation goes through one place
# -----------------------------------------------------------------------------
bao() {
    docker compose -f "$COMPOSE_FILE" exec -T openbao "$@"
}

# -----------------------------------------------------------------------------
# Wait for the API to be reachable. `bao status` returns non-zero when
# sealed, so we tolerate non-zero and only require that stdout contains
# "Initialized:". That proves the listener is up.
# -----------------------------------------------------------------------------
log "waiting for OpenBao API..."
for _ in $(seq 1 60); do
    if bao bao status 2>&1 | grep -q "Initialized:"; then
        break
    fi
    sleep 2
done
STATUS="$(bao bao status 2>&1 || true)"
echo "$STATUS" | grep -q "Initialized:" || die "OpenBao API did not become reachable"

# -----------------------------------------------------------------------------
# Case 1: not yet initialised — full first-run bootstrap
# -----------------------------------------------------------------------------
if echo "$STATUS" | grep -q "Initialized.*false"; then
    log "first run — initialising"

    INIT_JSON="$(bao bao operator init -key-shares=1 -key-threshold=1 -format=json)"
    UNSEAL_KEY="$(echo "$INIT_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["unseal_keys_b64"][0])')"
    ROOT_TOKEN="$(echo "$INIT_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["root_token"])')"

    # Persist the unseal key so the sidecar can re-unseal after a reboot.
    umask 077
    printf '%s' "$UNSEAL_KEY" > "$SECRETS_DIR/openbao_unseal"
    chmod 600 "$SECRETS_DIR/openbao_unseal"

    log "unsealing"
    bao bao operator unseal "$UNSEAL_KEY" >/dev/null

    log "mounting kv v2 at secret/"
    bao env BAO_TOKEN="$ROOT_TOKEN" bao secrets enable -path=secret -version=2 kv >/dev/null 2>&1 || \
        warn "kv mount already existed"

    log "writing nettrades-read policy"
    cat > "$SECRETS_DIR/_policy.hcl" <<'POLICY'
# Read secrets under secret/nettrades/. Scoped tokens receive this policy.
path "secret/data/nettrades/*" {
  capabilities = ["read"]
}
path "secret/metadata/nettrades/*" {
  capabilities = ["read", "list"]
}
POLICY
    chmod 600 "$SECRETS_DIR/_policy.hcl"
    docker compose -f "$COMPOSE_FILE" exec -T openbao \
        env BAO_TOKEN="$ROOT_TOKEN" \
        bao policy write nettrades-read - < "$SECRETS_DIR/_policy.hcl"
    rm -f "$SECRETS_DIR/_policy.hcl"

    log "creating scoped token"
    TOKEN_JSON="$(bao env BAO_TOKEN="$ROOT_TOKEN" \
        bao token create -policy=nettrades-read -ttl=87600h -format=json)"
    SCOPED_TOKEN="$(echo "$TOKEN_JSON" \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["auth"]["client_token"])')"
    printf '%s' "$SCOPED_TOKEN" > "$SECRETS_DIR/openbao_token"
    chmod 600 "$SECRETS_DIR/openbao_token"

    log "revoking root token"
    bao env BAO_TOKEN="$ROOT_TOKEN" bao token revoke "$ROOT_TOKEN" >/dev/null 2>&1 || \
        warn "root token could not be revoked; revoke manually"

    log "initialisation complete"
    exit 0
fi

# -----------------------------------------------------------------------------
# Case 2: initialised but sealed — unseal only
# -----------------------------------------------------------------------------
if echo "$STATUS" | grep -q "Sealed.*true"; then
    [[ -f "$SECRETS_DIR/openbao_unseal" ]] \
        || die "vault is sealed but $SECRETS_DIR/openbao_unseal is missing"
    log "unsealing"
    bao bao operator unseal "$(cat "$SECRETS_DIR/openbao_unseal")" >/dev/null
fi

# -----------------------------------------------------------------------------
# Case 3: initialised and unsealed — verify token file exists
# -----------------------------------------------------------------------------
[[ -f "$SECRETS_DIR/openbao_token" ]] \
    || die "vault is open but $SECRETS_DIR/openbao_token is missing"

log "ready"