#!/bin/bash
# =============================================================================
# FILE: scripts/phase-monitoring.sh
# =============================================================================
# PURPOSE:
#   Phase 5: Monitoring Setup – deploys Prometheus and Grafana.
#   This phase can be run on either Docker Compose or Kubernetes deployments.
#   It configures:
#   - Prometheus for metrics collection
#   - Grafana for visualisation
#   - Alertmanager for alerting
#   - The dashboards of NETTRADES (deploy/docker/grafana)
#
# UPDATES (2026-07-29):
#   - Removed GPUStack scrape targets (replaced by Dynamo, no native metrics yet).
#   - Added a placeholder job for Dynamo (commented out) for future use.
#
# UPDATES (2026-08):
#   - Removed GPUStack scrape targets (replaced by Dynamo).
#   - Added placeholder job for Dynamo metrics.
#   - Added conditional integration with Grove if enabled.
#
# USAGE:
#   ./phase-monitoring.sh [--auto] [--force]
# =============================================================================

set -euo pipefail

# -----------------------------------------------------------------------------
# Source shared libraries
# -----------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/lib/colors.sh"
source "$SCRIPT_DIR/lib/logging.sh"
source "$SCRIPT_DIR/lib/common.sh"

# -----------------------------------------------------------------------------
# Parse arguments
# -----------------------------------------------------------------------------
AUTO="${AUTO:-false}"
FORCE="${FORCE:-false}"
export FORCE

# -----------------------------------------------------------------------------
# Production Safety Check
# -----------------------------------------------------------------------------
confirm_force_production "5"

# -----------------------------------------------------------------------------
# Phase marker
# -----------------------------------------------------------------------------
if phase_completed 5; then
    log_warning "Phase 5 already completed. Use --force to re-run."
    exit 0
fi

# How Docker is called (with or without sudo), decided once for this script.
init_docker_cmd

# -----------------------------------------------------------------------------
# Helper: Check if a Docker Compose service exists
# -----------------------------------------------------------------------------
compose_service_exists() {
    local service_name="$1"
    if grep -q . < <(docker_compose ps -q "$service_name" 2>/dev/null); then
        return 0
    else
        return 1
    fi
}

# -----------------------------------------------------------------------------
# Detect deployment type
# -----------------------------------------------------------------------------
DEPLOYMENT_TYPE="unknown"

if docker_compose version &>/dev/null && [[ -f "$PROJECT_ROOT/deploy/docker/docker-compose.yaml" ]]; then
    if grep -q prometheus < <(docker_compose -f "$PROJECT_ROOT/deploy/docker/docker-compose.yaml" ps --services 2>/dev/null); then
        DEPLOYMENT_TYPE="docker"
        log_info "Detected Docker Compose deployment"
    fi
fi

if command -v kubectl &>/dev/null && kubectl get namespace monitoring &>/dev/null; then
    DEPLOYMENT_TYPE="kubernetes"
    log_info "Detected Kubernetes deployment"
fi

if [[ "$DEPLOYMENT_TYPE" == "unknown" ]]; then
    log_error "No existing deployment detected. Please run Phase 2 (Docker) or Phase 4 (Kubernetes) first."
    exit 1
fi

# -----------------------------------------------------------------------------
# Deploy monitoring (Docker)
# -----------------------------------------------------------------------------
if [[ "$DEPLOYMENT_TYPE" == "docker" ]]; then
    DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
    cd "$DEPLOY_DIR"

    log_step "Restarting Prometheus and Grafana (Docker)..."

    # Restart prometheus and grafana (always present)
    docker_compose up -d prometheus grafana

    # Restart alertmanager only if it exists
    if compose_service_exists "alertmanager"; then
        log_step "Restarting alertmanager..."
        docker_compose up -d alertmanager
    else
        log_info "alertmanager not defined in compose – skipping"
    fi

    # If Grove is enabled, ensure it's running and configured
    if [[ "${WITH_GROVE:-false}" == "true" ]]; then
        log_info "Grove is enabled – ensuring Grove stack is running..."
        if compose_service_exists "grove"; then
            docker_compose up -d grove
        else
            log_warning "Grove service not found in compose. Please ensure docker-compose.grove.yaml is applied."
        fi
    fi

    # Grafana reads its data source (grafana-datasources, written by
    # phase-deploy.sh) and its dashboards (grafana) when it starts.

    cd "$PROJECT_ROOT"
fi

# -----------------------------------------------------------------------------
# Deploy monitoring (Kubernetes)
# -----------------------------------------------------------------------------
if [[ "$DEPLOYMENT_TYPE" == "kubernetes" ]]; then
    log_step "Ensuring Prometheus & Grafana are running (Kubernetes)..."
    if ! kubectl get namespace monitoring &>/dev/null; then
        helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
        helm repo update
        helm install prometheus prometheus-community/kube-prometheus-stack -n monitoring --create-namespace
    else
        log_success "Prometheus & Grafana already deployed"
    fi
fi

# The dashboards are files that Grafana reads itself (deploy/docker/grafana).
if [[ "$DEPLOYMENT_TYPE" == "kubernetes" ]]; then
    log_warning "The dashboards of NETTRADES come with an installation in Docker only, so far."
fi

# -----------------------------------------------------------------------------
# Mark phase complete
# -----------------------------------------------------------------------------
mark_phase_complete 5
log_success "Phase 5 completed – monitoring stack deployed"

echo ""
echo "Access monitoring:"
echo "  Prometheus: http://localhost:9090"
echo "  Grafana: http://localhost:3001 (admin / password in deploy/docker/.env GRAFANA_PASSWORD)"
echo "  Alertmanager: http://localhost:9093"