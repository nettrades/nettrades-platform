#!/bin/bash
# =============================================================================
# FILE: scripts/check-health.sh
# =============================================================================
set -u

# -----------------------------------------------------------------------------
# Auto-detect GPU and pick the compose invocation (shared helper)
# -----------------------------------------------------------------------------
# shellcheck source=lib/compose-gpu.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/compose-gpu.sh"
# shellcheck source=lib/published-host.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/published-host.sh"

COMPOSE="docker compose -f deploy/docker/docker-compose.yaml"

echo "Containers:"
$COMPOSE ps --format "table {{.Name}}\t{{.Status}}"

echo ""
echo "Service health:"
printf "LangGraph: "; curl -s -o /dev/null -w "%{http_code}\n" "http://$(published_host):8000/health"
