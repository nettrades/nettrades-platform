#!/bin/bash
# =============================================================================
# FILE: scripts/pre-demo-check.sh
# =============================================================================
# PURPOSE:
#  DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE
#   Save as scripts/pre-demo-check.sh and run before every demo session.
#   Run it like this:
#   chmod +x scripts/pre-demo-check.sh
#   ./scripts/pre-demo-check.sh
#
# UPDATES (2026-10-28):
#   - Fixed the vLLM check: DYNAMO_API_KEY extraction now anchors to
#     '^DYNAMO_API_KEY=' (previously matched commented lines too) and
#     strips both single and double quotes. safe_sed_replace writes .env
#     values via repr(), so they land in the file single-quoted; the
#     previous `tr -d '"'` left the quotes intact and the Bearer header
#     went out as 'Bearer 'abc...' ' instead of 'Bearer abc...'.
#   - Replaced the LLM_BASE_URL string-match check with a reachability
#     probe from inside the Odoo container. The V100 is a multi-NIC
#     host: five LAN interfaces all share 192.168.1.0/24 and both
#     .56 (eno49) and .212 (ens1f1np1) answer on 8001. `ip route get
#     1.1.1.1` picks .212 because ens1f1np1 has the lower DHCP metric,
#     but the installer wrote .56 into LLM_BASE_URL. Both IPs work.
#     The old check failed on a working system because it compared a
#     string; the new check verifies what actually matters — can the
#     Odoo container reach the endpoint?
#   - Fixed the LANGGRAPH_API_KEY extraction in the Spoke section: same
#     quote/anchor bugs as DYNAMO_API_KEY.
#   - Fixed the container checks (postgres/odoo/langgraph/vllm-demo and
#     "dynamo has profile"). They were written as:
#         check "label" cmd1 | cmd2
#     which bash parses as `(check "label" cmd1) | cmd2`. The check
#     function only sees cmd1 and evaluates its exit code; cmd1 itself
#     (e.g. `docker compose ps`) exits 0 whether the container is
#     healthy, unhealthy, or exited. The grep on the right of the pipe
#     filters the check's ✅/❌ echo (never the docker output), so the
#     whole line had no effect on FAIL. The net effect: those checks
#     always printed ✅ even when the container was unhealthy. All such
#     checks are now wrapped in `bash -c "..."` so the pipeline runs
#     inside a single command whose exit code the check function can
#     see.
#   - Added a `llama-rpc-master up` check. Claims 2 and 4b cannot pass
#     if the RPC master container is not running. The pre-demo-check
#     used to silently accept a crashing master; now it fails loudly.
#   - Added an `rpc_worker`-specific health check (was: any node
#     healthy). A healthy dynamo_worker does not satisfy the RPC
#     claims; we require at least one healthy rpc_worker.
#   - Replaced the hardcoded `cd ~/nettrades-platform` with a
#     SCRIPT_DIR-based derivation. The old form coupled the script to
#     one developer's home directory and broke the moment it was
#     invoked from anywhere else or from a different checkout path.
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

set -uo pipefail

# Derive the project root from the script's location so the check works
# from any checkout and any working directory.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source=lib/published-host.sh
source "$SCRIPT_DIR/lib/published-host.sh"
cd "$PROJECT_ROOT" || { echo "ERROR: cannot cd to $PROJECT_ROOT" >&2; exit 1; }

ENV_FILE="deploy/docker/.env"
COMPOSE_FILE="deploy/docker/docker-compose.yaml"

FAIL=0

# -----------------------------------------------------------------------------
# check <label> <cmd...>
# -----------------------------------------------------------------------------
# Runs <cmd> with both stdout and stderr silenced. On exit code 0 prints
# ✅ and continues; on non-zero prints ❌ and sets FAIL=1. Any command that
# contains a pipeline MUST be invoked via `bash -c "..."` so the check
# function sees the pipeline's exit code (see UPDATES above).
# -----------------------------------------------------------------------------
check() {
    local label="$1"; shift
    if "$@" > /dev/null 2>&1; then
        echo "  ✅ $label"
    else
        echo "  ❌ $label"
        FAIL=1
    fi
}

# -----------------------------------------------------------------------------
# env_get <KEY>
# -----------------------------------------------------------------------------
# Reads <KEY>=<value> from .env and returns the value with any surrounding
# single or double quotes stripped. safe_sed_replace writes values with
# repr(), so most secrets land single-quoted in .env. Anything that reads
# .env in this script uses env_get so the quote-stripping rule lives in
# exactly one place.
# -----------------------------------------------------------------------------
env_get() {
    local key="$1"
    grep "^${key}=" "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d "\"'"
}

# =============================================================================
# CONTAINERS
# =============================================================================
echo "== Containers =="
check "postgres healthy" \
    bash -c "docker compose -f '$COMPOSE_FILE' ps postgres --format json | grep -q '\"Health\":\"healthy\"'"
check "odoo up" \
    bash -c "docker compose -f '$COMPOSE_FILE' ps odoo --format json | grep -q '\"State\":\"running\"'"
check "langgraph up" \
    bash -c "docker compose -f '$COMPOSE_FILE' ps langgraph-server --format json | grep -q '\"State\":\"running\"'"
check "vllm-demo up" \
    bash -c "docker ps --filter name=vllm-demo --format '{{.Status}}' | grep -q 'Up'"
# The RPC master is required for Claim 2 (distributed RPC) and Claim 4b
# (fail-loud). A crashing master produces a container whose .Status is
# "Restarting (127) N seconds ago", which does not contain "Up", so the
# check fails and surfaces the compose path bug at pre-flight rather
# than mid-rehearsal.
check "llama-rpc-master up" \
    bash -c "docker ps --filter name=llama-rpc-master --format '{{.Status}}' | grep -q 'Up'"

# =============================================================================
# ENDPOINTS
# =============================================================================
echo ""
echo "== Endpoints =="
check "Odoo health" \
    curl -sf -o /dev/null "http://$(published_host):8069/web/health"
check "LangGraph health" \
    curl -sf -o /dev/null "http://$(published_host):8000/health"

DYNAMO_KEY="$(env_get DYNAMO_API_KEY)"
if [[ -z "$DYNAMO_KEY" ]]; then
    echo "  ❌ vLLM models (DYNAMO_API_KEY not set in .env)"
    FAIL=1
else
    check "vLLM models" \
        bash -c "curl -sf -o /dev/null -H 'Authorization: Bearer ${DYNAMO_KEY}' http://localhost:8001/v1/models"
fi

# =============================================================================
# CONFIG
# =============================================================================
echo ""
echo "== Config =="

# LLM_BASE_URL reachability.
#
# The old check was a string match against the primary interface of this
# host (via `ip route get 1.1.1.1`). On a multi-NIC host like the V100
# (five LAN interfaces, all routable on 192.168.1.0/24), the primary
# interface the routing table picks can differ from the interface the
# installer wrote into .env while both are correct. The string match
# then fails on a working system.
#
# The correct check is reachability from inside the Odoo container,
# because that is the caller that will actually try to reach the
# endpoint at inference time. Whatever hostname / IP / port LLM_BASE_URL
# points at, if Odoo can reach it, the demo works. If Odoo cannot reach
# it, nothing else matters.
LLM_URL="$(env_get LLM_BASE_URL)"
if [[ -z "$LLM_URL" ]]; then
    echo "  ❌ LLM_BASE_URL not set in .env"
    FAIL=1
else
    check "LLM_BASE_URL reachable from Odoo container" \
        bash -c "docker compose -f '$COMPOSE_FILE' exec -T odoo \
                 curl -sf --max-time 5 -o /dev/null \
                 -H 'Authorization: Bearer ${DYNAMO_KEY}' \
                 '${LLM_URL}/models'"
fi

check "OpenBLAS cap present" \
    grep -q 'OPENBLAS_NUM_THREADS=1' "$COMPOSE_FILE"

# The dynamo service is behind profiles: ["dynamo"] so it does not start
# by default (it collides with vllm-demo on port 8001). The check
# verifies the collision protection is still in place. -A20 covers the
# comment block above `profiles:` (there are ~15 lines between the
# service name and the profiles key).
check "dynamo has profile" \
    bash -c "grep -A20 '^  dynamo:' '$COMPOSE_FILE' | grep -q 'profiles:'"

# =============================================================================
# SPOKE
# =============================================================================
echo ""
echo "== Spoke =="

LANGGRAPH_KEY="$(env_get LANGGRAPH_API_KEY)"
NODES_JSON="$(curl -s -H "X-API-Key: ${LANGGRAPH_KEY}" "http://$(published_host):8000/nodes" 2>/dev/null)"

# The rpc_worker-specific check is what the RPC claims need. A healthy
# dynamo_worker alone does not satisfy Claim 2 (distributed RPC across
# the six AMD GPUs) or Claim 4a (Tier 2 failover from a failed
# rpc_worker to dynamo). We require at least one healthy rpc_worker.
if [[ -z "$NODES_JSON" ]]; then
    echo "  ❌ spoke check: /nodes returned empty response"
    FAIL=1
elif echo "$NODES_JSON" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(1)
rpc = [n for n in d.get('nodes', [])
       if n.get('role') == 'rpc_worker' and n.get('is_healthy')]
sys.exit(0 if rpc else 1)
" 2>/dev/null; then
    echo "  ✅ rpc_worker spoke healthy"
else
    echo "  ❌ rpc_worker spoke not healthy (check AMD box; see: journalctl -u nettrades-spoke)"
    FAIL=1
fi

# =============================================================================
# DYNAMO WORKER REGISTRATION (Tier 2 gate)
# =============================================================================
echo ""
echo "== Dynamo worker registration (Tier 2 gate) =="
check "dynamo_worker registered" \
    bash -c "docker compose -f '$COMPOSE_FILE' exec -T postgres \
             psql -U odoo -d odoo -tAc \
             \"SELECT COUNT(*) FROM gpu_node WHERE inference_capability='dynamo_worker'\" \
             | grep -q '^1$'"

# =============================================================================
# SUMMARY
# =============================================================================
echo ""
if [[ $FAIL -eq 0 ]]; then
    echo "🎉 Demo ready."
    exit 0
else
    echo "❌ Fix the ❌ items above before the demo."
    exit 1
fi