#!/bin/bash
# =============================================================================
# FILE: deploy/docker/keycloak/entrypoint.sh
# PURPOSE:
#   Start the Coordinator's Keycloak (#261) with its database password read
#   from a file, so the password is in no environment file and no compose
#   variable. infra-migrate writes the file (db_roles.ensure_keycloak_database)
#   and hands it to this container's user.
#
#   Arguments are passed to kc.sh; with none, the server starts. The
#   bootstrap step of scripts/init-keycloak.sh runs `bootstrap-admin user`
#   through this same entrypoint.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -euo pipefail

password_file="${KC_DB_PASSWORD_FILE:-/run/keycloak-db/keycloak_db_password}"
if [[ ! -r "$password_file" ]]; then
    echo "keycloak: $password_file is missing or unreadable (infra-migrate writes it)" >&2
    exit 1
fi
KC_DB_PASSWORD="$(cat "$password_file")"
export KC_DB_PASSWORD

if [[ $# -eq 0 ]]; then
    set -- start
fi
exec /opt/keycloak/bin/kc.sh "$@"
