#!/bin/bash
# =============================================================================
# FILE: scripts/deploy-staging.sh
# =============================================================================
# PURPOSE: Deploy one commit of the Coordinator to a staging machine and prove
#          it works. The staging workflow (.github/workflows/staging.yml) runs
#          it; an operator can run it by hand on a staging server too.
#
#   fresh           Install from nothing, as a new customer would:
#                   nettrades-setup.sh coordinator --auto. Used on a new
#                   GitHub runner for every change merged to main.
#   server <commit> Upgrade a staging server that already runs a Coordinator
#                   to <commit>: back up, check out <commit>, run the upgrade,
#                   then the health gate. If the gate fails, the previous
#                   commit is checked out and upgraded again, and the script
#                   still exits 1 so the deployment shows as failed.
#
#   The health gate, after either:
#     1. a backup (backup.sh --auto), so the backup path is tested and the
#        status line for it has something to report;
#     2. scripts/status.sh: every subsystem PASS (one WARN allowed: disk);
#     3. scripts/doctor.sh: every deployment check in verify-deployment.sh,
#        with the fix for each failure printed.
#   After a fresh install the acceptance tests use the Coordinator as people
#   do (tests/acceptance/README.md). They change data, so they never run on a
#   staging server. A test that couldn't run counts as a failure.
#   Containers get NETTRADES_STAGING_WAIT seconds (default 600) to come up
#   before the gate counts a failure.
#
#   Nothing here prints .env or a secrets file. On failure it prints the
#   state of each service and the last lines of the failed services' logs;
#   the workflow masks every value of .env before this runs.
#
# USAGE:   ./scripts/deploy-staging.sh fresh
#          ./scripts/deploy-staging.sh server <commit>
# ENV:     NETTRADES_MODEL          the model a fresh install writes to .env
#                                   (default qwen3-0.6b, small enough for a
#                                   runner; phase-env.sh)
#          NETTRADES_STAGING_WAIT   seconds to wait for the stack (600)
#          NETTRADES_ROOT           the checkout (default: this script's)
# EXITS:   0 deployed and healthy; 1 install, upgrade or gate failed;
#          2 usage
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
# =============================================================================

set -uo pipefail

# NETTRADES_ROOT: the checkout to deploy. The staging workflow runs the
# target commit's copy of this script from outside the checkout (so the
# script that deploys is the one being deployed), and sets it.
PROJECT_ROOT="${NETTRADES_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
PROJECT_ROOT="$(cd "$PROJECT_ROOT" && pwd)" || { echo "deploy-staging: no such directory" >&2; exit 2; }
SCRIPT_DIR="$PROJECT_ROOT/scripts"
DEPLOY_DIR="$PROJECT_ROOT/deploy/docker"
WAIT_S="${NETTRADES_STAGING_WAIT:-600}"
export NETTRADES_MODEL="${NETTRADES_MODEL:-qwen3-0.6b}"

say()  { printf '\n=== %s ===\n' "$*"; }
die()  { printf 'deploy-staging: %s\n' "$*" >&2; exit 1; }

usage() {
    sed -n '/^# USAGE:/,/^# EXITS:/p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
}

# The service's state and the end of its log, for each service that is not
# running. Logs only: never .env or the secrets directory.
diagnose() {
    say "Diagnostics"
    (cd "$DEPLOY_DIR" && docker compose ps -a --format '{{.Service}}\t{{.State}}\t{{.Status}}') || true
    say "Programs that listen on a port"
    { sudo -n ss -Hltnp 2>/dev/null || ss -Hltnp; } | awk '{print $4 "\t" $6}' || true
    local svc
    while read -r svc; do
        [[ -z "$svc" ]] && continue
        say "Last log lines: $svc"
        (cd "$DEPLOY_DIR" && docker compose logs --no-color --tail=60 "$svc" 2>&1) || true
    done < <(cd "$DEPLOY_DIR" && docker compose ps -a --format '{{.Service}} {{.State}}' 2>/dev/null \
                | awk '$2 != "running" {print $1}')
}

# What isn't ready yet, one name on each line: a subsystem that status.sh fails,
# and a service that starts, starts again or doesn't answer. The backup isn't
# among them: after a fresh install the gate makes the first one itself.
not_ready() {
    local said
    said="$(bash "$SCRIPT_DIR/status.sh" 2>/dev/null)"
    awk '$1 == "FAIL" && $2 != "backup" {print $2}' <<<"$said"
    said="$(cd "$DEPLOY_DIR" && docker compose ps -a --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null)" \
        || echo "docker"
    awk '$2 == "restarting" || $3 == "starting" || $3 == "unhealthy" {print $1}' <<<"$said"
}

# Wait until everything is ready, or WAIT_S passes.
wait_for_stack() {
    local began waits=""
    began=$(date +%s)
    while (( $(date +%s) - began < WAIT_S )); do
        waits="$(not_ready)"
        if [[ -z "$waits" ]]; then
            echo "ready after $(( $(date +%s) - began )) s"
            return 0
        fi
        sleep "${LOOK_S:-15}"
    done
    echo "not ready: ${waits//$'\n'/, }"
    return 1
}

# The health gate; returns 0 only when every step passes.
gate() {
    local rc=0
    say "Waiting up to ${WAIT_S}s for the stack"
    wait_for_stack || echo "the stack is not healthy yet; the gate will say which part"

    say "Backup (backup.sh --auto)"
    bash "$SCRIPT_DIR/backup.sh" --auto || { echo "backup failed"; rc=1; }

    say "nettrades status"
    bash "$SCRIPT_DIR/status.sh" || rc=1

    say "nettrades doctor"
    bash "$SCRIPT_DIR/doctor.sh" || rc=1
    return "$rc"
}

# The acceptance tests, in a Python environment of their own.
#   $1: a folder for it; $2: the installer's output, to look for secrets in it
acceptance() {
    local python="$1/venv/bin/python"
    say "Acceptance tests"
    python3 -m venv "$1/venv" && "$python" -m pip install --quiet pytest || return 1
    # A runner has no public name, and installing again takes too long here
    NETTRADES_ROOT="$PROJECT_ROOT" NETTRADES_INSTALL_LOG="$2" \
        NETTRADES_ACCEPTANCE_STRICT=1 \
        NETTRADES_ACCEPTANCE_MAY_SKIP=front-door.certificate,front-door.ports,data.install-again \
        "$python" -m pytest "$PROJECT_ROOT/tests/acceptance" -q -p no:cacheprovider --changes-data
}

fresh() {
    say "Fresh install: nettrades-setup.sh coordinator --auto (model $NETTRADES_MODEL)"
    local rc=0 work
    work="$(mktemp -d)" || return 1
    bash "$SCRIPT_DIR/nettrades-setup.sh" coordinator --auto 2>&1 | tee "$work/install.log"
    rc=${PIPESTATUS[0]}
    if (( rc != 0 )); then
        echo "the installer exited $rc"
        diagnose
        return 1
    fi
    if gate && acceptance "$work" "$work/install.log"; then
        say "Staging: deployed and healthy ($(git -C "$PROJECT_ROOT" rev-parse --short HEAD))"
        return 0
    fi
    diagnose
    return 1
}

upgrade_to() {   # upgrade_to <commit>: check it out and run the upgrade
    git -C "$PROJECT_ROOT" checkout --quiet --detach "$1" || return 1
    bash "$SCRIPT_DIR/nettrades-setup.sh" coordinator --auto --upgrade
}

server() {
    local target="$1"
    [[ "$target" =~ ^[0-9a-f]{7,40}$ ]] || die "the commit must be a hex SHA, not '$target'"
    git -C "$PROJECT_ROOT" diff --quiet HEAD -- || die "the checkout has local changes; refusing to deploy over them"
    local previous
    previous="$(git -C "$PROJECT_ROOT" rev-parse HEAD)" || die "not a git checkout: $PROJECT_ROOT"

    say "Backup before the upgrade"
    bash "$SCRIPT_DIR/backup.sh" --auto || die "the backup before the upgrade failed; nothing was changed"

    say "Fetching $target"
    git -C "$PROJECT_ROOT" fetch --quiet origin || die "git fetch failed; nothing was changed"
    git -C "$PROJECT_ROOT" cat-file -e "${target}^{commit}" 2>/dev/null \
        || die "commit $target is not on origin; nothing was changed"

    say "Upgrading ${previous:0:12} -> $target"
    if upgrade_to "$target" && gate; then
        say "Staging: deployed and healthy ($target)"
        return 0
    fi
    diagnose

    say "Rolling back to ${previous:0:12}"
    # Migrations are expand-only (ADR-041), so the previous release runs on
    # the newer schema; the backup above is the last resort.
    if upgrade_to "$previous" && gate; then
        echo "rolled back to ${previous:0:12}: the server is healthy on the previous release"
    else
        echo "ROLLBACK FAILED: restore from the backup taken above (scripts/restore.sh)"
        diagnose
    fi
    return 1
}

case "${1:-}" in
    fresh)  [[ $# -eq 1 ]] || usage; fresh ;;
    server) [[ $# -eq 2 ]] || usage; server "$2" ;;
    *)      usage ;;
esac
