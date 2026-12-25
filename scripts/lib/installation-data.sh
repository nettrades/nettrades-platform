#!/bin/bash
# =============================================================================
# FILE: scripts/lib/installation-data.sh      (source me; do not execute)
# =============================================================================
# PURPOSE: What the setup does with the data of an installation that exists.
#
#   The data is in Docker volumes: the databases, the accounts, the stored
#   keys, the uploaded files. Running the setup again keeps them, with --force
#   too. Only --reset-data deletes them.
#
#   nettrades_confirm_reset_data ENV_FILE
#     The one question before --reset-data. Returns 1 when the data stays.
#     --auto asks nothing and goes on, except on an installation in production
#     mode (ENVIRONMENT in its .env): there a person has to confirm it.
#
#   nettrades_set_database_password
#     Gives the database's account the password in .env. PostgreSQL reads
#     POSTGRES_PASSWORD only when it makes a new volume. An existing one keeps
#     the password it had, also when .env was written again or restored since.
#     Run it in the folder of docker-compose.yaml, with PostgreSQL running.
#
#   Needs colors.sh, logging.sh and common.sh.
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

# Inside its container PostgreSQL asks for no password. The container has the
# value from .env in its environment (docker-compose.yaml), and psql takes it
# from there: it is no argument, which every user of the computer could read.
nettrades_set_database_password() {
    docker compose exec -T postgres psql -qX -U odoo -d postgres -v ON_ERROR_STOP=1 <<'SQL'
\getenv password POSTGRES_PASSWORD
ALTER ROLE odoo PASSWORD :'password';
SQL
}
