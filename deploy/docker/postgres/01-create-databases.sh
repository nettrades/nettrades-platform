#!/bin/bash
# =============================================================================
# FILE: deploy/docker/postgres/01-create-databases.sh
# =============================================================================
# PURPOSE:
#   Creates the two databases that are NOT the primary Odoo database:
#     * nettrades_infra  — operational state (ADR-002)
#     * checkpoints      — LangGraph checkpoints (ADR-003)
#
#   Runs only on FIRST container start. The schema is not created here:
#   the infra-migrate service applies deploy/docker/migrations/nettrades_infra
#   on every start, so fresh and existing deployments both stay current
#   (ADR-041).
#
#   The primary `odoo` database is created by POSTGRES_DB, so it already
#   exists by the time this script runs.
# =============================================================================

set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE DATABASE nettrades_infra;
    CREATE DATABASE checkpoints;
EOSQL

echo "[postgres-init] created nettrades_infra and checkpoints databases"