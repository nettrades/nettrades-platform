#!/bin/bash
# =============================================================================
# FILE: scripts/verify-deployment.sh
# =============================================================================
# PURPOSE: Read-only verification of the running NETTRADES stack.
#          Confirms every milestone reached since the Qatar demo, without
#          changing state. Safe to run any time, on any deployment.
#
# USAGE:
#   ./scripts/verify-deployment.sh
#   ./scripts/verify-deployment.sh --verbose   # show full pass/fail detail
#   DOCTOR=1 ./scripts/verify-deployment.sh    # also print a fix under each failure
#                                              # (what `nettrades doctor` runs)
#   RESULTS_TO=<file> ./scripts/verify-deployment.sh
#                                              # also write the results for a program:
#                                              # one line for each check, with tabs
#                                              # between outcome (pass, warn, fail,
#                                              # unknown), text and fix. What is
#                                              # printed and the exit code stay the
#                                              # same (service-console.py reads it)
#
# EXITS:
#   0 - all checks pass
#   1 - one or more checks failed or couldn't look (details printed), or this
#       terminal can't use Docker, and then no check ran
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

# One message instead of a failure of every check.
# shellcheck source=lib/docker-access.sh
source "$SCRIPT_DIR/lib/docker-access.sh"
nettrades_need_docker "${BASH_SOURCE[0]}" "$@"

# shellcheck source=lib/doctor-hints.sh
source "$SCRIPT_DIR/lib/doctor-hints.sh"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
PASS=0; FAIL=0; WARN=0; UNKNOWN=0
VERBOSE="${1:-}"

# One result for a program. Never what a command answered, only our own words.
result() {
    [[ -n "${RESULTS_TO:-}" ]] || return 0
    printf '%s\t%s\t%s\n' "$1" "${2//[$'\t\n']/ }" "${3:-}" >> "$RESULTS_TO"
}

section() { echo; echo -e "${BLUE}═══ $* ═══${NC}"; }
pass()    { PASS=$((PASS+1)); result pass "$*"; echo -e "  ${GREEN}✓${NC} $*"; }
fail()    {
    FAIL=$((FAIL+1)); result fail "$*" "$(doctor_hint "$*")"
    echo -e "  ${RED}✗${NC} $*"
    # `nettrades doctor` (DOCTOR=1): the remediation step for this failure.
    # Output only; the count and the exit code are the same either way.
    [[ "${DOCTOR:-}" == "1" ]] && echo -e "      ${YELLOW}Fix:${NC} $(doctor_hint "$*")"
    return 0
}
# A check that couldn't look: neither passed nor failed, and not healthy.
unknown() { UNKNOWN=$((UNKNOWN+1)); result unknown "$*"; echo -e "  ${YELLOW}?${NC} not known: $*"; }
warn()    { WARN=$((WARN+1)); result warn "$*"; echo -e "  ${YELLOW}⚠${NC} $*"; }

run_check() {
    local description="$1"; shift
    local output
    output=$("$@" 2>&1)
    local rc=$?
    if [[ $rc -eq 0 ]]; then
        pass "$description"
        [[ "$VERBOSE" == "--verbose" ]] && echo "      $output"
    else
        fail "$description"
        echo -e "      ${RED}$output${NC}"
    fi
}

cd "$DEPLOY_DIR" || { echo "Cannot cd to $DEPLOY_DIR"; exit 1; }

# ─── Milestone 1: Core containers up ────────────────────────────────────────
section "Milestone 1: Core containers up and healthy"
# With them, those of the modules that are on (nettrades modules).
if ! MODULE_SERVICES="$(python3 "$SCRIPT_DIR/modules.py" services)"; then
    fail "which modules are on can't be read"
fi
# shellcheck disable=SC2086  # names of services, one word each
for svc in postgres langgraph-server nettrades-ui valkey connector-gateway document-reader $MODULE_SERVICES; do
    if grep -q '"State":"running"' < <(docker compose ps "$svc" --format json 2>/dev/null); then
        pass "$svc container is running"
    else
        fail "$svc container is not running"
    fi
done

# ─── Milestone 2: The databases ─────────────────────────────────────────────
section "Milestone 2: The Coordinator's own databases (ADR-002 / ADR-003)"

run_check "nettrades_infra database exists" \
    bash -c "docker compose exec -T postgres psql -U odoo -d postgres -tAc \"SELECT 1 FROM pg_database WHERE datname='nettrades_infra'\" | grep -q 1"

run_check "checkpoints database exists" \
    bash -c "docker compose exec -T postgres psql -U odoo -d postgres -tAc \"SELECT 1 FROM pg_database WHERE datname='checkpoints'\" | grep -q 1"

# Least-privilege roles (#262): the control plane's role has no special rights.
run_check "nettrades_app has no superuser, CREATEROLE, CREATEDB or BYPASSRLS right" \
    bash -c "docker compose exec -T postgres psql -U odoo -d postgres -tAc \"SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls FROM pg_roles WHERE rolname='nettrades_app'\" | grep -qx f"

run_check "langgraph-server connects to nettrades_infra as nettrades_app" \
    bash -c "docker compose exec -T postgres psql -U odoo -d postgres -tAc \"SELECT count(*) FROM pg_stat_activity WHERE datname='nettrades_infra' AND usename='odoo' AND application_name NOT LIKE 'psql%' AND pid <> pg_backend_pid()\" | grep -qx 0"

# Keycloak (#261): its own role without special rights, owning only its
# database; the admin console only on this computer's loopback address.
run_check "nettrades_keycloak has no superuser, CREATEROLE, CREATEDB or BYPASSRLS right" \
    bash -c "docker compose exec -T postgres psql -U odoo -d postgres -tAc \"SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls FROM pg_roles WHERE rolname='nettrades_keycloak'\" | grep -qx f"

run_check "the keycloak database is owned by nettrades_keycloak" \
    bash -c "docker compose exec -T postgres psql -U odoo -d postgres -tAc \"SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='keycloak'\" | grep -qx nettrades_keycloak"

run_check "Keycloak's admin port is bound to 127.0.0.1 only" \
    bash -c "out=\$(docker compose port keycloak 8080) && [[ \$out == 127.0.0.1:* ]]"

run_check "Keycloak is ready" \
    bash -c "docker compose exec -T keycloak bash -c \"exec 3<>/dev/tcp/127.0.0.1/9000 && printf 'GET /health/ready HTTP/1.1\\r\\nHost: localhost\\r\\nConnection: close\\r\\n\\r\\n' >&3 && grep -q UP <&3\""

INFRA_TABLES=$(docker compose exec -T postgres psql -U odoo -d nettrades_infra -tAc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';" 2>/dev/null | tr -d ' ')
# ADR-020 adds tables (nettrades_secret_reference etc.). Check is a
# floor, not an equality, so new tables do not fail the baseline.
if [[ "$INFRA_TABLES" -ge 10 ]]; then
    pass "nettrades_infra has at least 10 operational tables ($INFRA_TABLES found)"
else
    fail "nettrades_infra has $INFRA_TABLES tables (expected at least 10)"
fi

CKPT_TABLES=$(docker compose exec -T postgres psql -U odoo -d checkpoints -tAc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name LIKE 'checkpoint%';" 2>/dev/null | tr -d ' ')
if [[ "$CKPT_TABLES" -ge 3 ]]; then
    pass "checkpoints has LangGraph tables ($CKPT_TABLES found)"
else
    fail "checkpoints has only $CKPT_TABLES LangGraph tables (expected at least 3)"
fi

# ─── Milestones 3 to 5: No Odoo ──────────────────────────────────────────────
# The platform needs none (ADR-043). An organisation's own Odoo is a connected
# system, and it isn't part of this installation.
section "Milestones 3 to 5: The platform runs without Odoo (ADR-043)"

COMPOSE_CONFIG=$(docker compose --profile "*" config --format json 2>/dev/null)
RETIRED_SERVICES='odoo|odoo-proxy|self-improving|redirector'
if [[ -z "$COMPOSE_CONFIG" ]]; then
    fail "docker compose can't read docker-compose.yaml"
elif FOUND=$(jq -r '.services | keys[]' <<< "$COMPOSE_CONFIG" | grep -xE "$RETIRED_SERVICES"); then
    fail "Compose still has retired services: ${FOUND//$'\n'/, }"
else
    pass "Compose has no Odoo service"
fi

if [[ -z "$COMPOSE_CONFIG" ]]; then
    unknown "whether a service gets a setting for Odoo"
elif FOUND=$(jq -r '.services | to_entries[] | .key as $s | (.value.environment // {}) | keys[]
        | select(test("ODOO|NETTRADES_SERVICE_")) | "\($s): \(.)"' <<< "$COMPOSE_CONFIG" | grep .); then
    fail "Services get settings for Odoo: ${FOUND//$'\n'/, }"
else
    pass "No service gets a setting for Odoo"
fi

# A container of an earlier version goes on running until it is removed.
if ! RUNNING=$(docker ps --filter "label=com.docker.compose.project.working_dir=$DEPLOY_DIR" \
        --format '{{.Label "com.docker.compose.service"}}' 2>/dev/null); then
    unknown "whether a container of a retired service runs"
elif FOUND=$(grep -xE "$RETIRED_SERVICES" <<< "$RUNNING"); then
    fail "Containers of retired services still run: ${FOUND//$'\n'/, }"
else
    pass "No container of a retired service runs"
fi

# ─── Milestone 6: Runtime artifacts are untracked ──────────────────────────
section "Milestone 6: Runtime artifacts are gitignored"

cd "$PROJECT_ROOT" || { echo "Cannot cd to $PROJECT_ROOT"; exit 1; }
for f in deploy/docker/hub-manifest.json deploy/docker/rpc.env; do
    if [[ -f "$f" ]]; then
        if git ls-files --error-unmatch "$f" >/dev/null 2>&1; then
            fail "$f is tracked (should be gitignored)"
        else
            pass "$f is untracked (correct)"
        fi
    else
        warn "$f does not exist on disk (will be regenerated on deploy)"
    fi
done

# ─── Milestone 7: Launcher renamed, source clean ───────────────────────────
section "Milestone 7: Launcher rename and source cleanliness"

if [[ -d "launcher" ]] && [[ ! -d "installer" ]]; then
    pass "launcher/ exists, installer/ removed"
else
    fail "Launcher rename incomplete (launcher or installer directory check)"
fi

# ─── Milestone 8: Health endpoints ─────────────────────────────────────────
section "Milestone 8: Service health endpoints"

if curl -sf -o /dev/null --max-time 5 "http://$(published_host):8000/health"; then
    pass "LangGraph /health responds"
else
    fail "LangGraph /health unreachable"
fi

# Readiness (issue #23): the control plane's own databases answer.
if curl -sf -o /dev/null --max-time 5 "http://$(published_host):8000/ready"; then
    pass "LangGraph /ready: nettrades_infra and checkpoints reachable"
else
    fail "LangGraph /ready: a control-plane database is unavailable (curl -s http://$(published_host):8000/ready)"
fi

if curl -sf -o /dev/null --max-time 5 "http://localhost:3002/ui/health"; then
    pass "NETTRADES UI /ui/health responds"
else
    warn "NETTRADES UI /ui/health unreachable (may still be starting)"
fi

# ─── Milestone 9: OpenBao secret store ─────────────────────────────────────
cd "$DEPLOY_DIR" || { echo "Cannot cd to $DEPLOY_DIR"; exit 1; }
section "Milestone 9: OpenBao secret store (ADR-020)"

if grep -q '"State":"running"' < <(docker compose ps openbao --format json 2>/dev/null); then
    pass "openbao container is running"
else
    fail "openbao container is not running"
fi

if grep -q "Sealed[[:space:]]*false" < <(docker compose exec -T openbao bao status 2>&1); then
    pass "OpenBao is unsealed"
else
    fail "OpenBao is sealed (or unreachable)"
fi

TOKEN_FILE="$PROJECT_ROOT/deploy/docker/secrets/app/openbao_token"
if [[ -f "$TOKEN_FILE" ]]; then
    pass "OpenBao scoped token file exists"
    # Existence is not enough: a token created as a child of the root token is revoked
    # the moment root is revoked, and a non-periodic token silently expires after ~32 days.
    TOKEN_INFO="$(BAO_TOKEN="$(cat "$TOKEN_FILE")" docker compose exec -T -e BAO_TOKEN openbao \
        bao token lookup -format=json 2>/dev/null || true)"
    if [[ -n "$TOKEN_INFO" ]]; then
        pass "OpenBao scoped token is valid"
        if echo "$TOKEN_INFO" | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["data"].get("period") else 1)' 2>/dev/null; then
            pass "OpenBao scoped token is periodic (renewed by openbao-unseal)"
        else
            fail "OpenBao scoped token is not periodic and will expire: run scripts/init-openbao.sh rotate-token"
        fi
    else
        fail "OpenBao scoped token is rejected: run scripts/init-openbao.sh rotate-token"
    fi
else
    fail "OpenBao scoped token file is missing"
fi

# langgraph-server is the only service that reads secrets/app: it must not see
# the unseal key there.
if grep -q '"State":"running"' < <(docker compose ps langgraph-server --format json 2>/dev/null); then
    if ! SEEN=$(docker compose exec -T langgraph-server ls /run/secrets 2>/dev/null); then
        unknown "whether langgraph-server can see the unseal key"
    elif grep -qi unseal <<< "$SEEN"; then
        fail "langgraph-server can see the unseal key (anyone with it can mint a root token)"
    else
        pass "langgraph-server cannot see the unseal key"
    fi
fi

if grep -q '"State":"running"' < <(docker compose ps openbao-unseal --format json 2>/dev/null); then
    pass "openbao-unseal sidecar is running"
else
    fail "openbao-unseal sidecar is not running (vault will re-seal on restart)"
fi

if docker compose exec -T openbao-unseal test -r /openbao/unseal/openbao_unseal 2>/dev/null; then
    pass "openbao-unseal can read the unseal key"
else
    fail "openbao-unseal cannot read /openbao/unseal/openbao_unseal (check HOST_UID/HOST_GID in .env)"
fi

RECOVER_FILE="$PROJECT_ROOT/deploy/docker/secrets/unseal/openbao_recover_token"
if [[ -f "$RECOVER_FILE" ]]; then
    pass "OpenBao recovery token file exists"
    # Needed on 2.7.3+ for `rotate-token` and `put` (generate-root requires auth).
    RECOVER_INFO="$(BAO_TOKEN="$(cat "$RECOVER_FILE")" docker compose exec -T -e BAO_TOKEN openbao \
        bao token lookup -format=json 2>/dev/null || true)"
    if [[ -n "$RECOVER_INFO" ]]; then
        pass "OpenBao recovery token is valid (used by rotate-token and put)"
    else
        fail "OpenBao recovery token is rejected: run scripts/init-openbao.sh rotate-recover"
    fi
else
    fail "OpenBao recovery token file is missing (required on OpenBao 2.7.3+)"
fi

# ─── Summary ───────────────────────────────────────────────────────────────
echo
echo "═══════════════════════════════════════════════════════════════════════════"
echo -e "  ${GREEN}PASS${NC}: $PASS    ${YELLOW}WARN${NC}: $WARN    ${RED}FAIL${NC}: $FAIL$( ((UNKNOWN == 0)) || echo "    NOT KNOWN: $UNKNOWN")"
echo "═══════════════════════════════════════════════════════════════════════════"

if [[ $FAIL -eq 0 && $UNKNOWN -gt 0 ]]; then
    echo -e "  ${YELLOW}$UNKNOWN check(s) couldn't look, so nobody knows whether it is healthy.${NC}"
    exit 1
elif [[ $FAIL -eq 0 ]]; then
    echo -e "  ${GREEN}✅ Deployment is healthy.${NC}"
    exit 0
else
    echo -e "  ${RED}❌ $FAIL check(s) failed.${NC}"
    exit 1
fi