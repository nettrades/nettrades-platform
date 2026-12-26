#!/bin/bash
# =============================================================================
# FILE: scripts/rehearse-demo.sh
# =============================================================================
# PURPOSE:
#   DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE
#   Exercises the four demo claims end-to-end.
#
# USAGE:
#   ./scripts/rehearse-demo.sh                    # interactive (prompts at failover)
#   ./scripts/rehearse-demo.sh --auto             # fully automated (needs SSH to AMD)
#   ./scripts/rehearse-demo.sh --claim 2          # single claim
#   ./scripts/rehearse-demo.sh --help
#
# PREREQUISITES:
#   1. invoke.py patched to honour _force_track in the request input
#   2. V100 stack running (Odoo 8069, LangGraph 8000, vLLM 8001, llama.cpp 8080)
#   3. AMD spoke registered (systemctl status nettrades-node on the AMD rig)
#   4. Passwordless SSH from V100 to amd@$AMD_HOST (for --auto failover tests)
#   5. An RPC cluster (number CLUSTER_ID, default 1) with its workers and its
#      model chosen (docs/developer/rpc-clusters.md)
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source=lib/published-host.sh
source "$SCRIPT_DIR/lib/published-host.sh"
cd "$PROJECT_ROOT" || { echo "ERROR: cannot cd to $PROJECT_ROOT" >&2; exit 1; }

ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"
COMPOSE_FILE="$PROJECT_ROOT/deploy/docker/docker-compose.yaml"

[[ -f "$ENV_FILE" ]] || { echo "ERROR: $ENV_FILE missing" >&2; exit 1; }
set -a
# shellcheck source=/dev/null  # path is validated above; content is dynamic
source "$ENV_FILE"
set +a

# Fast-fail on missing env vars so the user gets one clear error, not twelve
# auth failures scattered across the claims.
: "${LANGGRAPH_API_KEY:?LANGGRAPH_API_KEY not set (check $ENV_FILE)}"
: "${DYNAMO_API_KEY:?DYNAMO_API_KEY not set (check $ENV_FILE)}"

case "${LANGGRAPH_URL:-}" in
    "" | http://langgraph-server*) LANGGRAPH_URL="http://$(published_host):8000" ;;
esac
AMD_HOST="${AMD_HOST:-192.168.1.189}"
CLUSTER_ID="${CLUSTER_ID:-1}"
MODEL_NAME="${MODEL_NAME:-deepseek-7b}"

MODE="interactive"
CLAIM=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --auto) MODE="auto"; shift ;;
        --claim) CLAIM="$2"; shift 2 ;;
        --help|-h) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; MAGENTA='\033[0;35m'; NC='\033[0m'

banner() { echo ""; echo -e "${BLUE}════════════════════════════════════════════════════════════════════${NC}"; echo -e "${BLUE}  $*${NC}"; echo -e "${BLUE}════════════════════════════════════════════════════════════════════${NC}"; }
step()   { echo -e "${MAGENTA}▶ $*${NC}"; }
pass()   { echo -e "${GREEN}✅ $*${NC}"; }
fail()   { echo -e "${RED}❌ $*${NC}"; }
warn()   { echo -e "${YELLOW}⚠️  $*${NC}"; }

PASS=0; FAIL=0; RESULTS=()
check() {
    local name="$1"; local status="$2"
    if [[ "$status" == "0" ]]; then pass "$name"; RESULTS+=("✅ $name"); PASS=$((PASS+1))
    else fail "$name"; RESULTS+=("❌ $name"); FAIL=$((FAIL+1)); fi
}

invoke_chat() {
    local tid="$1"; local force="$2"; local msg="$3"
    local extra=""
    [[ -n "$force" ]] && extra=", \"_force_track\": \"$force\""
    curl -s --max-time 180 -X POST "$LANGGRAPH_URL/invoke" \
        -H "Content-Type: application/json" \
        -H "X-API-Key: $LANGGRAPH_API_KEY" \
        -d "{\"input\":{\"messages\":[{\"role\":\"user\",\"content\":\"$msg\"}], \"company_id\": 1 $extra},\"config\":{\"configurable\":{\"thread_id\":\"$tid\"}}}"
}

last_track() {
    curl -s "$LANGGRAPH_URL/routing/events?limit=1" -H "X-API-Key: $LANGGRAPH_API_KEY" \
        | python3 -c "import sys,json; d=json.load(sys.stdin); e=d.get('events') or []; print(e[-1]['track'] if e else 'none')"
}
last_event() {
    curl -s "$LANGGRAPH_URL/routing/events?limit=1" -H "X-API-Key: $LANGGRAPH_API_KEY" \
        | python3 -c "import sys,json; d=json.load(sys.stdin); e=d.get('events') or []; print(json.dumps(e[-1]) if e else '{}')"
}
healthy_count() {
    local role="$1"
    curl -s "$LANGGRAPH_URL/nodes" -H "X-API-Key: $LANGGRAPH_API_KEY" \
        | python3 -c "import sys,json; d=json.load(sys.stdin); print(sum(1 for n in d.get('nodes',[]) if n.get('role')=='$role' and n.get('is_healthy')))"
}

# cluster_api <method> <path below the cluster> [body]: the RPC cluster.
cluster_api() {
    curl -s --max-time 60 -X "$1" "$LANGGRAPH_URL/rpc-clusters/$CLUSTER_ID$2" \
        -H "Content-Type: application/json" -H "X-API-Key: $LANGGRAPH_API_KEY" \
        -d "${3:-{\}}"
}
# engine_state: "ready", or another state with the reason.
engine_state() {
    cluster_api GET "" | python3 -c "
import json, sys
e = json.load(sys.stdin).get('engine') or {}
print(e.get('state', 'no cluster'), e.get('why', ''))" 2>/dev/null || echo "no answer"
}

# -----------------------------------------------------------------------------
# Pre-flight
# -----------------------------------------------------------------------------
banner "PRE-FLIGHT"

step "Verifying _force_track support in invoke.py"
if grep -q '"_force_track"' src/core/routes/invoke.py 2>/dev/null || grep -q "'_force_track'" src/core/routes/invoke.py 2>/dev/null; then
    pass "invoke.py supports _force_track"
else
    fail "invoke.py does NOT support _force_track — Claim 2 and 4 will fail"
    echo "  Apply the 3-line change from the review and restart langgraph-server."
    [[ -z "$CLAIM" || "$CLAIM" == "2" || "$CLAIM" == "4" ]] && exit 1
fi

step "Containers running"
grep -q '"Health":"healthy"' < <(docker compose -f "$COMPOSE_FILE" ps postgres --format json); check "postgres healthy" $?
grep -q '"State":"running"' < <(docker compose -f "$COMPOSE_FILE" ps odoo     --format json) ; check "odoo up" $?
grep -q '"State":"running"' < <(docker compose -f "$COMPOSE_FILE" ps langgraph-server --format json) ; check "langgraph up" $?
grep -q 'Up' < <(docker ps --filter name=vllm-demo --format '{{.Status}}') ; check "vllm-demo up" $?

step "Endpoints"
curl -sf --max-time 5 -o /dev/null http://localhost:8080/health ; check "llama.cpp 8080" $?
curl -sf --max-time 5 -o /dev/null -H "Authorization: Bearer $DYNAMO_API_KEY" http://localhost:8001/v1/models ; check "vLLM 8001" $?
curl -sf --max-time 5 -o /dev/null "$LANGGRAPH_URL/health" ; check "LangGraph 8000" $?

step "Node health (from /nodes)"
RPC=$(healthy_count rpc_worker)
DYN=$(healthy_count dynamo_worker)
rc=1; [[ "$RPC" -ge 1 ]] && rc=0
check "rpc_worker healthy (got $RPC)" "$rc"
rc=1; [[ "$DYN" -ge 1 ]] && rc=0
check "dynamo_worker healthy (got $DYN)" "$rc"

[[ "$FAIL" -gt 0 ]] && { banner "PRE-FLIGHT FAILED"; for r in "${RESULTS[@]}"; do echo "  $r"; done; exit 1; }

# -----------------------------------------------------------------------------
# Claim 1 — llama.cpp CPU baseline
# -----------------------------------------------------------------------------
if [[ -z "$CLAIM" || "$CLAIM" == "1" ]]; then
    banner "CLAIM 1 — llama.cpp baseline (port 8080)"
    step "POST /v1/chat/completions"
    RESP=$(curl -s --max-time 300 http://localhost:8080/v1/chat/completions \
        -H "Content-Type: application/json" \
        -d "{\"model\":\"$MODEL_NAME\",\"messages\":[{\"role\":\"user\",\"content\":\"Say hello in one short sentence.\"}],\"max_tokens\":128}")
    REPLY=$(echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print((d.get('choices') or [{}])[0].get('message',{}).get('content',''))" 2>/dev/null || echo "")
    rc=1; [[ -n "$REPLY" ]] && rc=0
    check "llama.cpp replied" "$rc"
    echo "  Reply: ${REPLY:0:120}"
fi

# -----------------------------------------------------------------------------
# Claim 3 — V100 vLLM
# -----------------------------------------------------------------------------
if [[ -z "$CLAIM" || "$CLAIM" == "3" ]]; then
    banner "CLAIM 3 — V100 vLLM (port 8001)"
    step "POST /v1/chat/completions"
    RESP=$(curl -s --max-time 120 -X POST http://localhost:8001/v1/chat/completions \
        -H "Content-Type: application/json" \
        -H "Authorization: Bearer $DYNAMO_API_KEY" \
        -d "{\"model\":\"$MODEL_NAME\",\"messages\":[{\"role\":\"user\",\"content\":\"Say hello in one short sentence.\"}],\"max_tokens\":32}")
    REPLY=$(echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print((d.get('choices') or [{}])[0].get('message',{}).get('content',''))" 2>/dev/null || echo "")
    rc=1; [[ -n "$REPLY" ]] && rc=0
    check "vLLM replied" "$rc"
    echo "  Reply: ${REPLY:0:120}"
fi

# -----------------------------------------------------------------------------
# Claim 2 — Distributed RPC across six AMD GPUs
# -----------------------------------------------------------------------------
if [[ -z "$CLAIM" || "$CLAIM" == "2" ]]; then
    banner "CLAIM 2 — Distributed RPC (six AMD GPUs)"

    step "Starting the RPC cluster (POST /rpc-clusters/$CLUSTER_ID/start)"
    START=$(cluster_api POST /start)
    echo "  Response: ${START:0:200}"

    step "Waiting for the cluster's engine to load the model"
    STATE=""
    for _ in $(seq 1 60); do
        STATE="$(engine_state)"
        [[ "$STATE" == ready* ]] && break
        sleep 5
    done
    echo "  Engine: $STATE"
    rc=1; [[ "$STATE" == ready* ]] && rc=0
    check "RPC cluster ready" "$rc"
    [[ "$rc" == 0 ]] || { echo "  Last lines of the engine:"; docker logs llama-rpc-master --tail 20 2>&1 | sed 's/^/    /'; }

    step "POST /invoke with _force_track=rpc"
    RESP=$(invoke_chat "rehearse-rpc-$(date +%s)" "rpc" "Explain pipeline parallelism briefly.")
    TRACK=$(last_track)
    rc=1; [[ "$TRACK" == "rpc" ]] && rc=0
    check "routing went to rpc track" "$rc"
    echo "  Active track: $TRACK"
    [[ "$TRACK" != "rpc" ]] && echo "  Last event: $(last_event)"

    REPLY=$(echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('analysis') or d.get('response') or '')" 2>/dev/null || echo "")
    rc=1; [[ -n "$REPLY" && "$REPLY" != "(no response)" ]] && rc=0
    check "rpc reply non-empty" "$rc"
    echo "  Reply: ${REPLY:0:120}"
fi

# -----------------------------------------------------------------------------
# Claim 4 — Fail-loud failover
# -----------------------------------------------------------------------------
if [[ -z "$CLAIM" || "$CLAIM" == "4" ]]; then
    banner "CLAIM 4 — Fail-loud failover"

    # Check SSH availability (needed for --auto)
    if ssh -o BatchMode=yes -o ConnectTimeout=5 "amd@$AMD_HOST" true 2>/dev/null; then
        SSH_OK=1
        pass "SSH to amd@$AMD_HOST"
    else
        SSH_OK=0
        warn "SSH to amd@$AMD_HOST not configured"
        [[ "$MODE" == "auto" ]] && { fail "auto mode requires SSH"; exit 1; }
    fi

    banner "CLAIM 4a — Tier 2 failover (rpc → dynamo)"

    if [[ "$SSH_OK" == "1" ]]; then
        step "Stopping AMD spoke"
        ssh "amd@$AMD_HOST" "sudo systemctl stop nettrades-node" || warn "stop failed"
    else
        echo "  On the AMD rig, run: sudo systemctl stop nettrades-node"
        read -r -p "  Press Enter when done... " _
    fi

    step "Waiting for AMD to be marked unhealthy (up to 90s)"
    for i in $(seq 1 18); do
        [[ "$(healthy_count rpc_worker)" == "0" ]] && { echo "  Unhealthy after $((i*5))s"; break; }
        sleep 5
    done
    rc=1; [[ "$(healthy_count rpc_worker)" == "0" ]] && rc=0
    check "AMD marked unhealthy" "$rc"

    step "POST /invoke with _force_track=rpc (expect Tier 2 → dynamo)"
    RESP=$(invoke_chat "rehearse-tier2-$(date +%s)" "rpc" "Hello after AMD stop.")
    TRACK=$(last_track)
    rc=1; [[ "$TRACK" == "dynamo" ]] && rc=0
    check "Tier 2: routed to dynamo" "$rc"
    echo "  Active track: $TRACK"
    [[ "$TRACK" != "dynamo" ]] && echo "  Last event: $(last_event)"

    banner "CLAIM 4b — Tier 6 fail-loud (HTTP 503 + Retry-After: 30)"

    step "Disabling dynamo fallback (allow_dynamo_fallback=false)"
    CHANGED=$(cluster_api PATCH "" '{"allow_dynamo_fallback": false}')
    if [[ "$CHANGED" == *'"allow_dynamo_fallback":false'* ]]; then
        pass "dynamo fallback disabled"
    else
        fail "could not disable dynamo fallback — Claim 4b will not test Tier 6"
    fi

    step "POST /invoke with _force_track=rpc (expect 503)"
    HDRS=$(mktemp)
    HTTP=$(curl -s -o /dev/null -D "$HDRS" -w '%{http_code}' --max-time 60 \
        -X POST "$LANGGRAPH_URL/invoke" \
        -H "Content-Type: application/json" -H "X-API-Key: $LANGGRAPH_API_KEY" \
        -d "{\"input\":{\"messages\":[{\"role\":\"user\",\"content\":\"hello\"}],\"company_id\":1,\"_force_track\":\"rpc\"},\"config\":{\"configurable\":{\"thread_id\":\"rehearse-tier6-$(date +%s)\"}}}")
    RETRY=$(grep -i '^retry-after:' "$HDRS" | tr -d '\r' | awk '{print $2}')
    rm -f "$HDRS"
    echo "  HTTP: $HTTP  Retry-After: ${RETRY:-<missing>}"
    rc=1; [[ "$HTTP" == "503" ]] && rc=0
    check "HTTP 503" "$rc"
    rc=1; [[ "$RETRY" == "30" ]] && rc=0
    check "Retry-After: 30" "$rc"

    step "Restoring dynamo fallback"
    CHANGED=$(cluster_api PATCH "" '{"allow_dynamo_fallback": true}')
    if [[ "$CHANGED" == *'"allow_dynamo_fallback":true'* ]]; then
        pass "dynamo fallback restored"
    else
        fail "could not restore dynamo fallback — MANUAL FIX NEEDED:"
        echo "  PATCH /rpc-clusters/$CLUSTER_ID {\"allow_dynamo_fallback\": true}"
    fi

    banner "RECOVERY"

    if [[ "$SSH_OK" == "1" ]]; then
        step "Starting AMD spoke"
        ssh "amd@$AMD_HOST" "sudo systemctl start nettrades-node" || warn "start failed"
    else
        echo "  On the AMD rig, run: sudo systemctl start nettrades-node"
        read -r -p "  Press Enter when done... " _
    fi

    step "Waiting for AMD to become healthy again (up to 120s)"
    for i in $(seq 1 24); do
        [[ "$(healthy_count rpc_worker)" -ge 1 ]] && { echo "  Healthy after $((i*5))s"; break; }
        sleep 5
    done
    rc=1; [[ "$(healthy_count rpc_worker)" -ge 1 ]] && rc=0
    check "AMD recovered" "$rc"
fi

# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------
banner "REHEARSAL SUMMARY"
for r in "${RESULTS[@]}"; do echo "  $r"; done
echo ""
if [[ "$FAIL" -eq 0 ]]; then
    echo -e "${GREEN}🎉 All checks passed — demo is ready.${NC}"
    exit 0
else
    echo -e "${RED}❌ $FAIL check(s) failed.${NC}"
    exit 1
fi