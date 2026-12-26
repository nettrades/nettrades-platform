#!/bin/bash
# =============================================================================
# FILE: scripts/compose.sh
# =============================================================================
# PURPOSE:
#   Docker Compose with the files that count on this computer: the services,
#   the changes for a graphics card when Docker can use one, and the images of
#   an installed release. Everything after the name goes to docker compose:
#
#       scripts/compose.sh ps
#       scripts/compose.sh logs --tail=50 langgraph-server
#
# ENVIRONMENT:
#   NETTRADES_COMPOSE_DIR  the deploy/docker folder with the installation's
#                          .env and data, when these Compose files lie
#                          elsewhere (the updater reads a new release's files
#                          before it installs them)
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Standard output belongs to docker compose: other programs read it.
log_info() { echo "$*" >&2; }
# shellcheck source=lib/compose-gpu.sh
source "$PROJECT_ROOT/scripts/lib/compose-gpu.sh"
# These name the files of the shell that called us.
unset COMPOSE_FILE COMPOSE_CMD

nettrades_compose --project-directory "${NETTRADES_COMPOSE_DIR:-$PROJECT_ROOT/deploy/docker}" "$@"
