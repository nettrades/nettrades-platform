#!/bin/bash
# =============================================================================
# FILE: scripts/init-keycloak.sh
# =============================================================================
# PURPOSE:
#   Set up the Coordinator's Keycloak (#261, ADR-034 decisions 1, 3, 11, 12).
#   Idempotent: a second run changes nothing and says so.
#
#   First run:
#     1. A temporary bootstrap administrator is generated and stored in
#        OpenBao (so a run that stops half-way can resume), then created
#        with Keycloak's own `bootstrap-admin` command while the server is
#        stopped.
#     2. identity/keycloak_admin.py configures the realm and clients.
#     3. A permanent break-glass administrator is generated, stored in
#        OpenBao FIRST, then created.
#     4. The temporary administrator is deleted from Keycloak and OpenBao.
#     5. Three client secrets are stored in OpenBao, and each in a file for the
#        service that uses it: nettrades-ui in deploy/docker/secrets/ui for the
#        web interface, nettrades-people in deploy/docker/secrets/people for the
#        Coordinator, which makes the accounts of the people it invites, and
#        nettrades-providers there too, for the organisation's own sign-in.
#     6. While the platform has no owner: an account for ADMIN_EMAIL (or
#        admin@nettrades.internal) and an invitation as owner. `nettrades first-sign-in` shows the password,
#        which is changed at the first sign-in.
#   Later runs sign in as the break-glass administrator and re-apply steps
#   2, 5 and 6.
#
#   Credentials are passed only through the environment (`-e NAME`, never a
#   value on a command line) and are never printed. Administrator secrets
#   are under secret/nettrades-admin/keycloak, which no service token can
#   read (init-openbao.sh admin-*). To read the break-glass password:
#       scripts/init-openbao.sh admin-get KEYCLOAK_BREAK_GLASS_PASSWORD
#
#   Usage:  init-keycloak.sh           set up or re-apply (default)
#           init-keycloak.sh --check   exit 0 if the break-glass administrator can sign in
#
#   Needs: OpenBao initialised and unsealed (init-openbao.sh), and DOMAIN in
#   deploy/docker/.env (or the environment).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yaml"
ENV_FILE="${NETTRADES_ENV_FILE:-$DEPLOY_DIR/.env}"
OPENBAO="$SCRIPT_DIR/init-openbao.sh"

GLASS_USER="nettrades-break-glass"
WAIT_SECONDS="${KEYCLOAK_WAIT_SECONDS:-240}"

log()  { printf '[keycloak-init] %s\n' "$*"; }
die()  { printf '[keycloak-init] ERROR: %s\n' "$*" >&2; exit 1; }

dc() { docker compose -f "$COMPOSE_FILE" "$@"; }

# A random value of URL-safe characters, never echoed.
random_secret() { head -c 36 /dev/urandom | base64 | tr -d '/+=\n' | head -c 40; }

domain() {
    local d="${DOMAIN:-}"
    if [[ -z "$d" && -f "$ENV_FILE" ]]; then
        d="$(sed -n 's/^DOMAIN=//p' "$ENV_FILE" | tail -1 | tr -d '"'"'"' ')"
    fi
    [[ "$d" =~ ^[A-Za-z0-9.-]+$ ]] || die "DOMAIN is missing or not a host name (set it in $ENV_FILE)"
    printf '%s' "$d"
}

# The host of the sign-in pages: NETTRADES_ID_HOST, or id.DOMAIN as in Compose.
id_host() {
    local h="${NETTRADES_ID_HOST:-}"
    if [[ -z "$h" && -f "$ENV_FILE" ]]; then
        h="$(sed -n 's/^NETTRADES_ID_HOST=//p' "$ENV_FILE" | tail -1 | tr -d '"'"'"' ')"
    fi
    printf '%s' "${h:-id.$1}"
}

# The adapter runs in the langgraph image (infra-migrate service) on the
# internal network. Credentials come from this script's environment.
adapter() {
    dc run --rm --no-deps -T \
        -e KC_ADMIN_USER -e KC_ADMIN_PASSWORD -e KC_NEW_ADMIN_PASSWORD \
        --entrypoint python infra-migrate \
        -m identity.keycloak_admin --base-url http://keycloak:8080 "$@"
}

wait_ready() {
    local waited=0
    log "waiting for Keycloak"
    until dc exec -T keycloak bash -c \
        "exec 3<>/dev/tcp/127.0.0.1/9000 && printf 'GET /health/ready HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n' >&3 && grep -q UP <&3" \
        >/dev/null 2>&1; do
        sleep 3
        waited=$((waited + 3))
        (( waited < WAIT_SECONDS )) || die "Keycloak was not ready after ${WAIT_SECONDS}s (docker compose logs keycloak)"
    done
}

admin_get() { "$OPENBAO" admin-get "$1" 2>/dev/null; }
admin_put() { printf '%s' "$2" | "$OPENBAO" admin-put "$1" >/dev/null; }

signs_in() {  # user password -> exit 0 if Keycloak accepts them
    KC_ADMIN_USER="$1" KC_ADMIN_PASSWORD="$2" adapter check >/dev/null 2>&1
}

# Create the temporary administrator with Keycloak's bootstrap-admin command.
# It writes to the database directly, so the server is stopped meanwhile.
bootstrap_admin() {  # user password
    log "creating the temporary bootstrap administrator (Keycloak stops briefly)"
    dc stop keycloak >/dev/null
    KC_TMP_USER="$1" KC_TMP_PASSWORD="$2" dc run --rm --no-deps -T \
        -e KC_TMP_USER -e KC_TMP_PASSWORD keycloak \
        bootstrap-admin user --username:env KC_TMP_USER --password:env KC_TMP_PASSWORD \
        --no-prompt >/dev/null 2>&1 \
        || { dc up -d keycloak >/dev/null; die "bootstrap-admin failed (docker compose logs keycloak)"; }
    dc up -d keycloak >/dev/null
    wait_ready
}

# A service reads the secret of its Keycloak client from a file that only it
# mounts. OpenBao keeps a copy.
hand_over_secret() {  # client, folder, name in OpenBao, for whom, name of the file
    local dir="${NETTRADES_SECRETS_DIR:-$DEPLOY_DIR/secrets}/$2" secret file
    file="$dir/${5:-keycloak_client_secret}"
    secret="$(adapter client-secret "$1")"
    [[ -n "$secret" ]] || die "could not read the $1 client secret"
    if [[ "$secret" != "$(admin_get "$3" || true)" ]]; then
        admin_put "$3" "$secret"
        log "stored the $1 client secret in OpenBao"
    fi
    mkdir -p "$dir"
    chmod 700 "$dir"
    [[ "$(cat "$file" 2>/dev/null)" == "$secret" ]] && return 0
    ( umask 077; printf '%s' "$secret" > "$file" )
    log "$4 has its client secret"
}

# The person who administers the platform, while there is no owner yet: an
# account with a first password, and an invitation as owner. The password is
# only in OpenBao, and has to be changed at the first sign-in.
first_administrator() {
    local email="${ADMIN_EMAIL:-}" password
    if [[ -z "$email" && -f "$ENV_FILE" ]]; then
        email="$(sed -n 's/^ADMIN_EMAIL=//p' "$ENV_FILE" | tail -1 | tr -d '"'"'"' ')"
    fi
    # An installation without a public domain name asks nobody for an address.
    # This one can't belong to anybody: .internal is reserved for private use.
    [[ "$email" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]] \
        || email="admin@nettrades.internal"
    # The same password when this runs again before the first sign-in.
    if ! password="$(admin_get FIRST_ADMIN_PASSWORD)" || [[ -z "$password" ]]; then
        password="$(random_secret | head -c 24)"
        admin_put FIRST_ADMIN_PASSWORD "$password"
    fi
    admin_put FIRST_ADMIN_EMAIL "$email"
    KC_FIRST_PASSWORD="$password" dc run --rm --no-deps -T \
        -e KC_ADMIN_USER -e KC_ADMIN_PASSWORD -e KC_FIRST_PASSWORD \
        --entrypoint python infra-migrate \
        -m identity.first_administrator --base-url http://keycloak:8080 --email "$email" \
        || die "the first administrator could not be made; run this again"
}

main() {
    local d glass_password tmp_user tmp_password
    d="$(domain)"
    dc up -d keycloak >/dev/null
    wait_ready

    if glass_password="$(admin_get KEYCLOAK_BREAK_GLASS_PASSWORD)" \
            && signs_in "$GLASS_USER" "$glass_password"; then
        export KC_ADMIN_USER="$GLASS_USER" KC_ADMIN_PASSWORD="$glass_password"
        export KC_NEW_ADMIN_PASSWORD="$glass_password"
        adapter configure --ui-redirect "https://$d/auth/callback" --web-origin "https://$d" \
            --grafana "https://grafana.$d"
        adapter ensure-admin --username "$GLASS_USER"
    else
        # Resume a half-finished first run, or start one.
        if tmp_user="$(admin_get KEYCLOAK_BOOTSTRAP_USER)" \
                && tmp_password="$(admin_get KEYCLOAK_BOOTSTRAP_PASSWORD)"; then
            log "resuming a first run that did not finish"
        elif [[ -n "${glass_password:-}" ]]; then
            die "the break-glass password in OpenBao is not accepted by Keycloak; see docs/developer/identity.md (break-glass recovery)"
        else
            glass_password=""
            tmp_user="tmp-admin-$(random_secret | head -c 8 | tr '[:upper:]' '[:lower:]')"
            tmp_password="$(random_secret)"
            admin_put KEYCLOAK_BOOTSTRAP_USER "$tmp_user"
            admin_put KEYCLOAK_BOOTSTRAP_PASSWORD "$tmp_password"
        fi
        signs_in "$tmp_user" "$tmp_password" || bootstrap_admin "$tmp_user" "$tmp_password"

        export KC_ADMIN_USER="$tmp_user" KC_ADMIN_PASSWORD="$tmp_password"
        adapter configure --ui-redirect "https://$d/auth/callback" --web-origin "https://$d" \
            --grafana "https://grafana.$d"

        # Stored before it exists in Keycloak, so it can never be lost. A
        # resumed run reuses the one already stored.
        if [[ -z "${glass_password:-}" ]]; then
            glass_password="$(random_secret)"
            admin_put KEYCLOAK_BREAK_GLASS_USER "$GLASS_USER"
            admin_put KEYCLOAK_BREAK_GLASS_PASSWORD "$glass_password"
        fi
        export KC_NEW_ADMIN_PASSWORD="$glass_password"
        adapter ensure-admin --username "$GLASS_USER" --reset-password

        export KC_ADMIN_USER="$GLASS_USER" KC_ADMIN_PASSWORD="$glass_password"
        signs_in "$GLASS_USER" "$glass_password" || die "the break-glass administrator cannot sign in"
        adapter delete-user --username "$tmp_user"
        "$OPENBAO" admin-delete KEYCLOAK_BOOTSTRAP_USER >/dev/null
        "$OPENBAO" admin-delete KEYCLOAK_BOOTSTRAP_PASSWORD >/dev/null
        log "break-glass administrator $GLASS_USER created; its password is only in OpenBao"
    fi

    hand_over_secret nettrades-ui ui KEYCLOAK_UI_CLIENT_SECRET "the web interface"
    hand_over_secret nettrades-people people KEYCLOAK_PEOPLE_CLIENT_SECRET "the Coordinator"
    hand_over_secret nettrades-providers people KEYCLOAK_PROVIDERS_CLIENT_SECRET \
        "the Coordinator, for the organisation's own sign-in," providers_client_secret
    first_administrator
    log "ready: sign-in at https://$(id_host "$d")/realms/nettrades"
}

case "${1:-}" in
    "")       main ;;
    --check)
        glass_password="$(admin_get KEYCLOAK_BREAK_GLASS_PASSWORD)" || die "no break-glass password in OpenBao"
        if signs_in "$GLASS_USER" "$glass_password"; then
            log "break-glass administrator signs in"
        else
            die "break-glass administrator cannot sign in"
        fi
        ;;
    -h|--help) sed -n '3,39p' "$0" ;;
    *)        die "usage: $0 [--check]" ;;
esac
