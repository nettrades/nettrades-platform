#!/bin/bash
# =============================================================================
# FILE: scripts/lib/doctor-hints.sh
# =============================================================================
# PURPOSE: The remediation step for a failed check in verify-deployment.sh.
#
#   `nettrades doctor` (scripts/doctor.sh) runs verify-deployment.sh with
#   DOCTOR=1. Each time a check fails, fail() passes its message here and
#   prints the step this function returns under it, as "Fix: ...".
#
#   The table matches on the failure message, so the checks themselves are
#   not changed: every check, its pass/fail rule and the exit code are the
#   same with and without DOCTOR=1. A message with no entry prints the
#   general step at the end of the table.
#
#   Steps name commands only. They never print a token, a password or the
#   contents of a secrets file.
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

# doctor_hint MESSAGE -> prints one remediation line (no "Fix:" prefix).
doctor_hint() {
    local msg="$1"
    case "$msg" in
        *"can see the unseal key"*)
            echo "remove the unseal secret from that service in deploy/docker/docker-compose.yaml, then: docker compose up -d --force-recreate <service>" ;;
        "openbao-unseal cannot read"*)
            echo "set HOST_UID and HOST_GID in deploy/docker/.env to your user's id -u / id -g, then: scripts/init-openbao.sh prepare && docker compose up -d openbao-unseal" ;;
        "openbao-unseal sidecar is not running"*)
            echo "cd deploy/docker && docker compose up -d openbao-unseal; then docker compose logs --tail=50 openbao-unseal" ;;
        "openbao container is not running"*|"OpenBao is sealed"*)
            echo "scripts/init-openbao.sh ensure (starts and unseals OpenBao); check: docker compose logs --tail=50 openbao" ;;
        "OpenBao scoped token"*"missing"*)
            echo "scripts/init-openbao.sh rotate-token" ;;
        "OpenBao scoped token"*)
            echo "scripts/init-openbao.sh rotate-token, then: docker compose up -d --force-recreate langgraph-server" ;;
        "OpenBao recovery token"*)
            echo "scripts/init-openbao.sh rotate-recover" ;;
        "postgres container is not running"*)
            echo "cd deploy/docker && docker compose up -d postgres; then docker compose logs --tail=50 postgres (a full disk is the usual cause: df -h)" ;;
        *" container is not running"*)
            echo "cd deploy/docker && docker compose up -d ${msg%% container*}; then docker compose logs --tail=50 ${msg%% container*}" ;;
        *"database exists"*|"nettrades_infra has "*|"checkpoints has only"*)
            echo "scripts/init-databases.sh (idempotent: creates the missing databases and tables)" ;;
        "odoo database still has"*)
            echo "the checkpoint tables belong in the checkpoints database: scripts/init-databases.sh, then restart langgraph-server" ;;
        "nettrades_app has"*|"nettrades_keycloak has"*|*"is owned by nettrades_keycloak"*|*"connects to nettrades_infra as nettrades_app"*)
            echo "scripts/init-databases.sh resets the role rights and ownership; then: docker compose up -d --force-recreate langgraph-server keycloak" ;;
        "Keycloak's admin port"*)
            echo "bind the keycloak port to 127.0.0.1 in deploy/docker/docker-compose.yaml, then: docker compose up -d keycloak" ;;
        "Keycloak is ready"*)
            echo "docker compose logs --tail=80 keycloak; if the realm is missing: scripts/init-keycloak.sh" ;;
        "Not installed: "*)
            local mods="${msg#Not installed: }"
            echo "scripts/install-modules.sh --auto --modules=${mods// /,}" ;;
        "Retired but installed"*)
            echo "uninstall the module in Odoo (Apps, remove the Apps filter, Uninstall)" ;;
        *"_sql_constraints"*)
            echo "replace the _sql_constraints assignment with models.Constraint fields (Odoo 19)" ;;
        *"is tracked (should be gitignored)"*)
            echo "git rm --cached ${msg%% is tracked*}" ;;
        "Launcher rename incomplete"*)
            echo "git pull to get the current tree (launcher/ and installer/ replaced the old directories)" ;;
        "Odoo /web/health"*)
            echo "cd deploy/docker && docker compose logs --tail=80 odoo" ;;
        "LangGraph /health"*|"LangGraph /ready"*)
            echo "cd deploy/docker && docker compose logs --tail=80 langgraph-server (a /ready failure names the database it cannot reach)" ;;
        *)
            echo "re-run with --verbose for the command output; then see docs/developer/troubleshooting.md" ;;
    esac
}
