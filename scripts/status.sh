#!/bin/bash
# =============================================================================
# FILE: scripts/status.sh
# =============================================================================
# PURPOSE: A one-screen health summary of a Coordinator, one line per
#          subsystem. `nettrades status` runs it.
#
#   PASS|WARN|FAIL  <subsystem>  <reason>
#
#   containers  every core service, and those of the modules that are on
#               (nettrades modules), is running (docker compose ps)
#   api         the Coordinator API answers /health on the address in HUB_BIND_IP, port 8000
#   postgres    PostgreSQL accepts TCP connections (pg_isready -h 127.0.0.1 in the container)
#   openbao     the secret store is initialised and unsealed (bao status)
#   disk        free space on the Docker data root: WARN below 10 %, FAIL below 5 %
#   backup      the last successful backup (backup.sh writes its time to
#               deploy/docker/node-exporter-textfile/nettrades_backup.prom):
#               FAIL when there is none or it is older than 24 hours
#
#   For the full list of checks, and a fix for each failure, run
#   `nettrades doctor`.
#
#   Read-only. It reads no secrets file and prints no token or password.
#
# USAGE:   ./scripts/status.sh
# EXITS:   0 - no subsystem failed (WARN lines allowed)
#          1 - at least one subsystem failed, or this terminal can't use Docker
# ENV:     NETTRADES_BACKUP_MAX_AGE_HOURS  backup age that fails (default 24)
#          NO_COLOR                         plain output
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source=lib/published-host.sh
source "$SCRIPT_DIR/lib/published-host.sh"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
# One message instead of a failure of every line.
# shellcheck source=lib/docker-access.sh
source "$SCRIPT_DIR/lib/docker-access.sh"
nettrades_need_docker "${BASH_SOURCE[0]}" "$@"
BACKUP_PROM="$DEPLOY_DIR/node-exporter-textfile/nettrades_backup.prom"
MAX_AGE_H="${NETTRADES_BACKUP_MAX_AGE_HOURS:-24}"

# The services verify-deployment.sh checks in Milestone 1, plus OpenBao.
CORE_SERVICES=(postgres langgraph-server nettrades-ui valkey openbao connector-gateway document-reader)

if [[ -n "${NO_COLOR:-}" || ! -t 1 ]]; then
    G=""; Y=""; R=""; N=""
else
    G='\033[0;32m'; Y='\033[1;33m'; R='\033[0;31m'; N='\033[0m'
fi
FAILED=0
line() {   # line STATE NAME REASON
    local colour
    case "$1" in PASS) colour=$G ;; WARN) colour=$Y ;; *) colour=$R; FAILED=1 ;; esac
    printf "${colour}%-4s${N}  %-10s  %s\n" "$1" "$2" "$3"
}

cd "$DEPLOY_DIR" || { line FAIL containers "cannot cd to $DEPLOY_DIR"; exit 1; }

# ── containers ──────────────────────────────────────────────────────────────
if ! MODULE_SERVICES="$(python3 "$SCRIPT_DIR/modules.py" services)"; then
    line FAIL modules "which modules are on can't be read (nettrades modules)"
fi
read -ra MODULE_SERVICES <<< "${MODULE_SERVICES:-}"
CORE_SERVICES+=("${MODULE_SERVICES[@]}")
PS_JSON="$(docker compose ps --format json 2>/dev/null || true)"
down=()
for svc in "${CORE_SERVICES[@]}"; do
    grep -q "\"Service\":\"$svc\"[^}]*\"State\":\"running\"\|\"State\":\"running\"[^}]*\"Service\":\"$svc\"" \
        <<< "$PS_JSON" || down+=("$svc")
done
up=$(( ${#CORE_SERVICES[@]} - ${#down[@]} ))
if [[ ${#down[@]} -eq 0 ]]; then
    line PASS containers "$up/${#CORE_SERVICES[@]} services running"
else
    line FAIL containers "$up/${#CORE_SERVICES[@]} running; not running: ${down[*]}"
fi

# ── api ─────────────────────────────────────────────────────────────────────
if curl -sf -o /dev/null --max-time 5 "http://$(published_host):8000/health"; then
    line PASS api "Coordinator API /health answers"
else
    line FAIL api "Coordinator API /health does not answer on $(published_host):8000"
fi

# ── postgres ────────────────────────────────────────────────────────────────
if docker compose exec -T postgres pg_isready -h 127.0.0.1 -q >/dev/null 2>&1; then
    line PASS postgres "accepting connections"
else
    line FAIL postgres "not accepting connections"
fi

# ── openbao ─────────────────────────────────────────────────────────────────
BAO="$(docker compose exec -T openbao bao status 2>/dev/null || true)"
if ! grep -q "Initialized[[:space:]]*true" <<< "$BAO"; then
    line FAIL openbao "not reachable or not initialised (scripts/init-openbao.sh ensure)"
elif grep -q "Sealed[[:space:]]*false" <<< "$BAO"; then
    line PASS openbao "initialised and unsealed"
else
    line FAIL openbao "sealed: secrets are unavailable (scripts/init-openbao.sh ensure)"
fi

# ── disk ────────────────────────────────────────────────────────────────────
ROOT_DIR="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)"
[[ -d "$ROOT_DIR" ]] || ROOT_DIR="$PROJECT_ROOT"
USED="$(df --output=pcent "$ROOT_DIR" 2>/dev/null | tail -n 1 | tr -dc '0-9')"
if [[ -z "$USED" ]]; then
    line WARN disk "could not read free space on $ROOT_DIR"
else
    FREE=$(( 100 - USED ))
    if (( FREE < 5 )); then
        line FAIL disk "$FREE% free on $ROOT_DIR (PostgreSQL stops writing when it is full)"
    elif (( FREE < 10 )); then
        line WARN disk "$FREE% free on $ROOT_DIR"
    else
        line PASS disk "$FREE% free on $ROOT_DIR"
    fi
fi

# ── backup ──────────────────────────────────────────────────────────────────
LAST="$(awk '$1=="nettrades_backup_last_success_timestamp"{print $2}' "$BACKUP_PROM" 2>/dev/null | tail -n 1)"
LAST="${LAST%%.*}"
if [[ ! "$LAST" =~ ^[0-9]+$ ]]; then
    line FAIL backup "no backup recorded (run: nettrades backup)"
else
    AGE_H=$(( ($(date +%s) - LAST) / 3600 ))
    WHEN="$(date -d "@$LAST" '+%Y-%m-%d %H:%M' 2>/dev/null || echo "$LAST")"
    if (( AGE_H >= MAX_AGE_H )); then
        line FAIL backup "last backup $WHEN, ${AGE_H} h ago (limit ${MAX_AGE_H} h)"
    else
        line PASS backup "last backup $WHEN, ${AGE_H} h ago"
    fi
fi

exit "$FAILED"
