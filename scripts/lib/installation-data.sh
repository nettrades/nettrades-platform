#!/bin/bash
# =============================================================================
# FILE: scripts/lib/installation-data.sh      (source me; do not execute)
# =============================================================================
# PURPOSE: What the setup does with an installation that exists.
#
#   Running the setup again repeats its steps and brings the new code, with
#   --force too. What belongs to the people who use the installation stays:
#     - the data: databases, accounts, conversations, stored keys and uploaded
#       files, in Docker volumes;
#     - the settings in deploy/docker/.env and the keys in deploy/docker/secrets;
#     - the passwords that the administrators chose in Odoo and Grafana;
#     - their own model server and their own Odoo modules;
#     - the certificate of the web address.
#   Only --reset-data deletes data.
#
#   nettrades_confirm_reset_data ENV_FILE
#     The one question before --reset-data. Returns 1 when the data stays.
#     --auto asks nothing and goes on, except on an installation in production
#     mode (ENVIRONMENT in its .env): there a person has to confirm it.
#
#   nettrades_load_env ENV_FILE
#     Exports the settings in .env. What a run was asked to do stays as its
#     command line says: .env holds settings, not orders such as RESET_DATA.
#
#   nettrades_set_database_password
#     Gives the database's account the password in .env. PostgreSQL reads
#     POSTGRES_PASSWORD only when it makes a new volume. An existing one keeps
#     the password it had, also when .env was written again or restored since.
#
#   nettrades_odoo_database_state
#     Prints "ready" when Odoo's base module is installed, "new" when Odoo's
#     database still has to be set up. When PostgreSQL gives no answer it is
#     neither: then this prints nothing and returns 1, and the caller stops.
#
#   nettrades_own_model_server ENV_FILE
#     Prints LLM_BASE_URL when it is the address of a model server that an
#     administrator chose. Returns 1 when it is one the setup writes itself.
#
#   nettrades_certificate_end DOMAIN
#     Prints until when Traefik's certificate for DOMAIN is valid. Returns 1
#     when it has none.
#
#   nettrades_set_grafana_password
#     Gives Grafana's administrator the password in .env when it is new there.
#     Prints "set", or "kept" when it was given before: a password chosen in
#     Grafana since then stays. (Odoo: configure-odoo-admin.sh.)
#
#   Needs colors.sh, logging.sh and common.sh. The functions that ask a service
#   run in the folder of docker-compose.yaml, with that service running.
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

nettrades_confirm_reset_data() {
    local env_file="$1" mode="" answer=""
    [[ ! -f "$env_file" ]] || mode="$(env_get ENVIRONMENT "$env_file")" || mode=""

    if [[ "${AUTO:-false}" != true ]]; then
        echo ""
        echo -e "${RED}--reset-data deletes all the data of this installation:${NC}"
        echo "  the databases, the accounts, the conversations, the stored keys and the"
        echo "  uploaded files. Only a backup can bring them back (./scripts/backup.sh)."
        echo "  Downloaded models and deploy/docker/.env stay."
        [[ "$mode" != production ]] || echo "  This installation is in production mode."
        read -rp "Type DELETE to delete it all: " answer || answer=""
        [[ "$answer" == DELETE ]] && return 0
        log_info "The data stays."
        return 1
    fi

    if [[ "$mode" == production ]]; then
        log_error "This installation is in production mode, so --reset-data needs a person: run it without --auto."
        return 1
    fi
    log_warning "--reset-data with --auto: deleting all the data of this installation."
}

nettrades_load_env() {
    local orders=(FORCE AUTO UPGRADE REGENERATE_SECRETS RESET_DATA RESET_DATA_CONFIRMED)
    local order given=() i=0
    for order in "${orders[@]}"; do given+=("${!order:-false}"); done
    set -a
    # Without the carriage returns a copy from Windows can have.
    # shellcheck source=/dev/null
    source <(tr -d '\r' < "$1")
    set +a
    for order in "${orders[@]}"; do
        printf -v "$order" '%s' "${given[i]}"
        i=$((i + 1))
    done
}

# Inside its container PostgreSQL asks for no password. The container has the
# value from .env in its environment (docker-compose.yaml), and psql takes it
# from there: it is no argument, which every user of the computer could read.
nettrades_set_database_password() {
    docker compose exec -T postgres psql -qX -U odoo -d postgres -v ON_ERROR_STOP=1 <<'SQL'
\getenv password POSTGRES_PASSWORD
ALTER ROLE odoo PASSWORD :'password';
SQL
}

# An update of Odoo that was interrupted leaves "to upgrade".
nettrades_odoo_database_state() {
    docker compose exec -T postgres psql -qtAX -U odoo -d postgres -v ON_ERROR_STOP=1 <<'SQL'
\set ready false
SELECT count(*) > 0 AS there FROM pg_database WHERE datname = 'odoo' \gset
\if :there
    \connect odoo
    SELECT to_regclass('public.ir_module_module') IS NOT NULL AS has_modules \gset
    \if :has_modules
        SELECT count(*) > 0 AS ready FROM ir_module_module
            WHERE name = 'base' AND state IN ('installed', 'to upgrade') \gset
    \endif
\endif
\if :ready
    \echo ready
\else
    \echo new
\endif
SQL
}

nettrades_own_model_server() {
    local address host
    address="$(env_get LLM_BASE_URL "$1")" || return 1
    case "$address" in
        "" | changeit | http://dynamo:8000/v1 | http://llama-cpp:8080/v1) return 1 ;;
        http://*:8001/v1)
            # Phase 6 writes this for the engine that it starts on this computer.
            host="${address#http://}"
            host="${host%:8001/v1}"
            [[ " $(hostname -I 2>/dev/null) " != *" $host "* ]] || return 1 ;;
    esac
    echo "$address"
}

# acme.json belongs to root, so Traefik's own container reads it.
nettrades_certificate_end() {
    local certificate end
    certificate="$(docker compose exec -T traefik cat /letsencrypt/acme.json 2>/dev/null \
        | jq -r --arg name "$1" '[.[]?.Certificates[]?
            | select(.domain.main == $name or any(.domain.sans[]?; . == $name))
            | .certificate][0] // empty' 2>/dev/null)" || return 1
    [[ -n "$certificate" ]] || return 1
    end="$(base64 -d <<< "$certificate" | openssl x509 -noout -enddate 2>/dev/null)" || return 1
    echo "${end#notAfter=}"
}

# Grafana takes GF_SECURITY_ADMIN_PASSWORD, the value from .env, by itself only
# when it makes its database. Which one was given last is noted beside that
# database, as a hash.
nettrades_set_grafana_password() {
    docker compose exec -T grafana sh -s <<'SH'
set -eu
noted=/var/lib/grafana/nettrades-password.sha256
new="$(printf '%s' "$GF_SECURITY_ADMIN_PASSWORD" | sha256sum | cut -d' ' -f1)"
if [ -f "$noted" ] && [ "$(cat "$noted")" = "$new" ]; then
    echo kept
    exit 0
fi
printf '%s' "$GF_SECURITY_ADMIN_PASSWORD" \
    | grafana cli admin reset-admin-password --password-from-stdin >/dev/null 2>&1
umask 077
printf '%s\n' "$new" > "$noted"
echo set
SH
}
