#!/bin/sh
# =============================================================================
# FILE: deploy/docker/grafana/entrypoint.sh
# PURPOSE:
#   Start Grafana with the address that people open it at (#841), because the
#   way back from the sign-in leads there: https://grafana.DOMAIN when the
#   administrator gave it an address on the web, by the same rule as in
#   traefik/monitoring.yml, and http://localhost:3001 otherwise.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -eu

if [ "${MONITORING_ON_WEB:-}" = "true" ] && [ "$ID_HOST" != "$DOMAIN" ]; then
    at="https://grafana.$DOMAIN"
    export GF_SECURITY_COOKIE_SECURE=true
else
    at="http://localhost:3001"
fi
export GF_SERVER_ROOT_URL="$at/"
# Signing out of Grafana signs the person out of the platform, and leads back.
back="$(printf '%s' "$at/login" | sed 's|:|%3A|g; s|/|%2F|g')"
export GF_AUTH_GENERIC_OAUTH_SIGNOUT_REDIRECT_URL="$OIDC_ISSUER/protocol/openid-connect/logout?client_id=nettrades-grafana&post_logout_redirect_uri=$back"
exec /run.sh "$@"
