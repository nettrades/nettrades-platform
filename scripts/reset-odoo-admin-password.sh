#!/bin/bash
# =============================================================================
# FILE: scripts/reset-odoo-admin-password.sh
# =============================================================================
# PURPOSE: Give Odoo's administrator ("admin") a new password when nobody can
#          sign in any more.
#
#   Odoo sets the password itself (`odoo shell`), so it gets the kind of hash
#   that the running version accepts. SQL can't do that: Odoo refuses the
#   hashes of pgcrypto. The script then has Odoo check the new password, and
#   reports success only after that.
#
#   deploy/docker/.env (ODOO_ADMIN_PASSWORD) gets the new password too:
#   otherwise the next deployment would set the old one again.
#
# USAGE:   ./scripts/reset-odoo-admin-password.sh          asks for it, twice
#          ... | ./scripts/reset-odoo-admin-password.sh    one line on stdin
# EXITS:   0 changed and checked; 1 not changed; 2 the password isn't usable
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$SCRIPT_DIR/../deploy/docker"
# shellcheck source=lib/colors.sh
source "$SCRIPT_DIR/lib/colors.sh"
# shellcheck source=lib/logging.sh
source "$SCRIPT_DIR/lib/logging.sh"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

if [[ -t 0 ]]; then
    read -rsp "New password for Odoo's administrator (12 characters or more): " password
    echo
    read -rsp "The same password again: " again
    echo
    if [[ "$password" != "$again" ]]; then
        log_error "The two passwords are not the same. Nothing was changed."
        exit 2
    fi
else
    IFS= read -r password || true
fi

# It is also written to .env, which has no safe way to quote every character.
if [[ ! "$password" =~ ^[A-Za-z0-9._@%+=:,-]{12,128}$ ]]; then
    log_error "Use 12 to 128 characters: letters, digits and . _ @ % + = : , -"
    log_error "Nothing was changed."
    exit 2
fi

cd "$DEPLOY_DIR"
log_info "Setting the password (Odoo needs some seconds to start its shell)..."
# The password goes in on standard input, never on a command line, where
# every user of this computer could read it. It has no quote or backslash
# (checked above). The container knows the database's address and password.
# shellcheck disable=SC2016
if ! answer="$(docker_cmd compose exec -T odoo bash -c '
        PGPASSWORD="$PASSWORD" exec odoo shell -d odoo --db_host="$HOST" \
            --db_port="${PORT:-5432}" --db_user="$USER" --no-http --log-level=error' <<PYEOF
new = '$password'
admin = env['res.users'].search([('login', '=', 'admin')], limit=1)
if admin:
    admin.password = new
    env.cr.commit()
    try:
        env['res.users'].authenticate({'type': 'password', 'login': 'admin', 'password': new}, {'interactive': False})
        print('PASSWORD' + '_CHECKED')
    except Exception as e:
        print('Odoo refused the new password:', type(e).__name__)
else:
    print('There is no user with the login admin.')

PYEOF
)"; then
    log_error "Odoo's shell could not be started. Is the odoo container running? (docker compose ps odoo)"
    exit 1
fi

if ! grep -q 'PASSWORD_CHECKED' <<< "$answer"; then
    log_error "The password was not changed: $(grep -v '^>>>' <<< "$answer" | tail -n 1)"
    exit 1
fi
log_success "Odoo accepts the new password for the login 'admin'."

if [[ -f .env ]]; then
    safe_sed_replace "$PWD/.env" "ODOO_ADMIN_PASSWORD" "$password"
    chmod 600 .env
    log_success "deploy/docker/.env has the new password."
fi
