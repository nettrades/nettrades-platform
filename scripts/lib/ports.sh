#!/bin/bash
# =============================================================================
# FILE: scripts/lib/ports.sh      (source me; do not execute)
# =============================================================================
# PURPOSE: Whether the ports of the web address are free, and if not, which
#   program has them. Docker only says "address already in use".
#
#   nettrades_port_holder PORT
#       Prints who has the TCP port: a container of another application, or a
#       program with its process number. Prints nothing when the port is free
#       or when this installation's own containers have it (a second run).
#       The name of another person's program needs administrator rights; it is
#       only asked for when sudo needs no password, else the answer is
#       "another program".
#   nettrades_ports_free PORT...
#       0 when every port is free. Waits up to NETTRADES_PORT_WAIT seconds
#       (default 30) for a program that is just stopping, then says who has
#       the port and what to do, and returns 1. Stops no program itself.
#
#   Sourced by phase-deploy.sh, after common.sh and logging.sh.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

nettrades_port_holder() {
    local port="$1" project="${COMPOSE_PROJECT_NAME:-docker}" container listeners program
    # Containers first: for these ss only knows docker-proxy, or nothing.
    # shellcheck disable=SC2086  # DOCKER_CMD may be "sudo docker"
    container="$(${DOCKER_CMD:-docker} ps --filter "publish=$port/tcp" \
        --format '{{.Label "com.docker.compose.project"}}|{{.Names}}' 2>/dev/null | head -n 1)"
    if [[ -n "$container" ]]; then
        [[ "${container%%|*}" == "$project" ]] || echo "the container ${container#*|}"
        return 0
    fi
    # Without ss there is no answer; Docker still reports a port in use.
    command -v ss >/dev/null 2>&1 || return 0
    listeners="$(ss -Hltn "sport = :$port" 2>/dev/null)"
    [[ -n "$listeners" ]] || return 0
    # users:(("nginx",pid=812,fd=6)) -> nginx (process 812)
    program="$( { sudo -n ss -Hltnp "sport = :$port" 2>/dev/null || ss -Hltnp "sport = :$port" 2>/dev/null; } \
        | sed -nE 's/.*users:\(\("([^"]+)",pid=([0-9]+).*/\1 (process \2)/p' | head -n 1)"
    echo "${program:-another program}"
}

nettrades_ports_free() {
    local port holder waited busy limit="${NETTRADES_PORT_WAIT:-30}"
    waited=0
    while :; do
        busy=""
        for port in "$@"; do
            holder="$(nettrades_port_holder "$port")"
            [[ -z "$holder" ]] || busy+="Port $port is used by $holder."$'\n'
        done
        [[ -n "$busy" ]] || return 0
        (( waited < limit )) || break
        sleep 2
        waited=$((waited + 2))
    done
    while IFS= read -r holder; do
        [[ -z "$holder" ]] || log_error "$holder"
    done <<< "$busy"
    log_error "NETTRADES answers on these ports. Stop that program, or move it to another port, and run this again."
    return 1
}
