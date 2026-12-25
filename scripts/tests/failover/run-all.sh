#!/bin/bash
# =============================================================================
# FILE: scripts/tests/failover/run-all.sh
# PURPOSE:
#   Exercises tiers 2, 3 and 6 of the failover hierarchy with a real RPC
#   cluster (docs/developer/FAILOVER-HIERARCHY.md). Run it on the
#   Coordinator. It sets the cluster's failover settings itself, asks you to
#   stop and start the cluster's computers, and puts the settings back at the
#   end. One conversation goes through all of it: its first answer comes from
#   the cluster, and that ties it to the cluster.
#
#   Needs:
#     - LANGGRAPH_API_KEY in deploy/docker/.env
#     - a cluster that is started and ready (docs/developer/rpc-clusters.md);
#       CLUSTER_ID names it, default 1
#     - for tier 2: Dynamo workers; for tier 3: computers that can hold the
#       model without one of them
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
ENV_FILE="$PROJECT_ROOT/deploy/docker/.env"

if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: $ENV_FILE not found. Run this on the Coordinator, with the platform deployed."
    exit 1
fi

set -a
# shellcheck source=/dev/null  # path is validated above; content is dynamic
source "$ENV_FILE"
set +a

# .env has the address for the other containers; this computer reaches the
# Coordinator where it listens.
case "${LANGGRAPH_URL:-}" in
    "" | http://langgraph-server*) LANGGRAPH_URL="http://${HUB_BIND_IP:-127.0.0.1}:8000" ;;
esac
CLUSTER_ID="${CLUSTER_ID:-1}"

# api <method> <path> [body]: one request to the Coordinator. The key goes in
# on stdin, so it isn't in the list of processes.
api() {
    curl -s --max-time 180 -X "$1" "$LANGGRAPH_URL$2" \
        -H @- -H "Content-Type: application/json" ${3:+-d "$3"} \
        <<< "X-API-Key: $LANGGRAPH_API_KEY"
}

# field <name>: one failover setting, or the engine's state, of the cluster.
# Fails when there is no such cluster.
field() {
    api GET "/rpc-clusters/$CLUSTER_ID" | python3 -c '
import json, sys
cluster, name = json.load(sys.stdin), sys.argv[1]
if "engine" not in cluster:
    sys.exit(1)
print(json.dumps(cluster["engine"]["state"] if name == "state" else cluster[name]))
' "$1"
}

# policy <dynamo> <partial>: the cluster's failover settings for one test.
policy() {
    api PATCH "/rpc-clusters/$CLUSTER_ID" \
        "{\"allow_dynamo_fallback\": $1, \"allow_rpc_partial_fallback\": $2, \"allow_marketplace_fallback\": false, \"allow_external_api_fallback\": false}" \
        > /dev/null
}

CONVERSATION="failover-$(date +%s)"
ANSWER_FILE="$(mktemp)"
trap 'rm -f "$ANSWER_FILE"' EXIT

# ask: the conversation's next question. Prints the status (000: no answer
# within 180 seconds) and the Retry-After header; answered_by reads who has
# answered it.
ask() {
    curl -s -o "$ANSWER_FILE" -w '%{http_code} %header{retry-after}\n' --max-time 180 \
        -X POST "$LANGGRAPH_URL/invoke" -H @- -H "Content-Type: application/json" \
        -d "{\"input\": {\"messages\": [{\"role\": \"user\", \"content\": \"hello\"}], \"company_id\": 1}, \"config\": {\"configurable\": {\"thread_id\": \"$CONVERSATION\"}}}" \
        <<< "X-API-Key: $LANGGRAPH_API_KEY" || true
}

answered_by() {
    python3 -c '
import json, sys
try:
    with open(sys.argv[1]) as f:
        print(json.load(f).get("inference_provider") or "another engine")
except ValueError:
    print("nobody")
' "$ANSWER_FILE"
}

last_event() {
    api GET "/routing/events?limit=1" | python3 -c '
import json, sys
events = json.load(sys.stdin)["events"]
print(events[-1]["event"] if events else "none")
'
}

if ! curl -sf --max-time 10 -o /dev/null "$LANGGRAPH_URL/ready"; then
    echo "ERROR: the Coordinator doesn't answer at $LANGGRAPH_URL."
    exit 1
fi
if ! STATE="$(field state)"; then
    echo "ERROR: cluster $CLUSTER_ID not found. Create and start one first (docs/developer/rpc-clusters.md)."
    exit 1
fi
if [[ "$STATE" != '"ready"' ]]; then
    echo "ERROR: cluster $CLUSTER_ID is $STATE, not \"ready\". Start it first."
    exit 1
fi
ANSWER="$(ask)"
if [[ "$ANSWER" != 200* || "$(answered_by)" != "RPC cluster" ]]; then
    echo "ERROR: the first answer came from $(answered_by) (HTTP $ANSWER), not from the cluster."
    exit 1
fi

DYNAMO_BEFORE="$(field allow_dynamo_fallback)"
PARTIAL_BEFORE="$(field allow_rpc_partial_fallback)"
MARKET_BEFORE="$(field allow_marketplace_fallback)"
EXTERNAL_BEFORE="$(field allow_external_api_fallback)"
restore() {
    api PATCH "/rpc-clusters/$CLUSTER_ID" \
        "{\"allow_dynamo_fallback\": $DYNAMO_BEFORE, \"allow_rpc_partial_fallback\": $PARTIAL_BEFORE, \"allow_marketplace_fallback\": $MARKET_BEFORE, \"allow_external_api_fallback\": $EXTERNAL_BEFORE}" \
        > /dev/null && echo "The cluster's failover settings are as they were."
    rm -f "$ANSWER_FILE"
}
trap restore EXIT

FAILED=0
# result <tier> <passed: 0|1> <what was seen>
result() {
    if [[ "$2" -eq 1 ]]; then
        echo "✅ Tier $1 PASS: $3"
    else
        echo "❌ Tier $1 FAIL: $3"
        FAILED=1
    fi
}

echo "════════════════════════════════════════════════════════════════════"
echo "  Failover tiers of RPC cluster $CLUSTER_ID"
echo "════════════════════════════════════════════════════════════════════"

# -----------------------------------------------------------------------------
# Tier 3: the cluster goes on with fewer computers
# -----------------------------------------------------------------------------
echo ""
echo "── Tier 3: fewer computers ──"
echo "On ONE computer of the cluster: sudo systemctl stop nettrades-node"
echo "(the others must be able to hold the model)"
read -rp "Press Enter as soon as the command has returned… "
policy false true
ANSWER="$(ask)"
EVENT="$(last_event)"
if [[ "$ANSWER" == 200* && "$(answered_by)" == "RPC cluster" ]]; then
    result 3 1 "answered by the cluster without that computer ($EVENT)"
else
    result 3 0 "HTTP $ANSWER, last event $EVENT; expected 200 and an answer of the cluster"
fi

# -----------------------------------------------------------------------------
# Tier 6: nothing is allowed, so the person is told
# -----------------------------------------------------------------------------
echo ""
echo "── Tier 6: say so ──"
echo "On EVERY computer of the cluster: sudo systemctl stop nettrades-node"
read -rp "Press Enter when they are stopped… "
policy false false
ANSWER="$(ask)"
if [[ "$ANSWER" == "503 30" ]]; then
    result 6 1 "HTTP 503 with Retry-After: 30"
else
    result 6 0 "HTTP $ANSWER; expected 503 and Retry-After: 30"
fi

# -----------------------------------------------------------------------------
# Tier 2: the organisation's Dynamo workers
# -----------------------------------------------------------------------------
echo ""
echo "── Tier 2: Dynamo ──"
echo "Leave the computers stopped. Skip this one when there are no Dynamo workers."
read -rp "Test tier 2? (y/N) " REPLY_DYNAMO
if [[ "$REPLY_DYNAMO" =~ ^[Yy] ]]; then
    policy true false
    ANSWER="$(ask)"
    EVENT="$(last_event)"
    if [[ "$ANSWER" == 200* && "$EVENT" == failover_tier2 ]]; then
        result 2 1 "answered by Dynamo"
    else
        result 2 0 "HTTP $ANSWER, last event $EVENT; expected 200 and failover_tier2"
    fi
fi

echo ""
echo "Start the computers again: sudo systemctl start nettrades-node"
echo "The cluster starts again by itself once they are online."
trap - EXIT
restore
exit "$FAILED"
