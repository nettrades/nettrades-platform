#!/bin/bash
# =============================================================================
# FILE: scripts/migrate-to-issues.sh
# PURPOSE: Migrate BUG-CATALOG.md (active bugs) and HANDOFF.md (next steps)
#          into GitHub Issues. Idempotent — safe to re-run.
#
# USAGE:
#   bash scripts/migrate-to-issues.sh              # create issues
#   bash scripts/migrate-to-issues.sh --dry-run    # preview only
#
# AFTER RUNNING:
#   1. Review the created issues on GitHub.
#   2. If all look correct: archive BUG-CATALOG.md
#      git mv BUG-CATALOG.md docs/archive/BUG-CATALOG-2026-12-07.md
#      Add a one-line header to the archived copy: "Active bugs now live in GitHub Issues."
#      Do NOT delete — the catalog is institutional memory for future agents.
#   3. Update HANDOFF.md to point at GitHub Issues (see inline notes).
# =============================================================================

set -euo pipefail

DRY_RUN=false
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=true

# -----------------------------------------------------------------------------
# Preflight
# -----------------------------------------------------------------------------
echo "=== Preflight ==="

if ! command -v gh >/dev/null 2>&1; then
    echo "ERROR: gh CLI not installed. Install from https://cli.github.com/"
    exit 1
fi

if ! gh auth status >/dev/null 2>&1; then
    echo "ERROR: gh not authenticated. Run: gh auth login"
    exit 1
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "ERROR: not inside a git repository."
    exit 1
fi

REPO=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
echo "Repo: $REPO"

if [[ -n "$(git status --porcelain)" ]]; then
    echo "WARNING: working tree not clean. Proceeding anyway, but consider committing first."
fi

if [[ "$DRY_RUN" == "true" ]]; then
    echo "=== DRY RUN — no changes will be made ==="
fi
echo ""

# -----------------------------------------------------------------------------
# Helper: create label if missing
# -----------------------------------------------------------------------------
create_label() {
    local name="$1" color="$2" desc="$3"
    if gh label list --json name --jq '.[].name' 2>/dev/null | grep -qxF "$name"; then
        return 0
    fi
    if [[ "$DRY_RUN" == "true" ]]; then
        echo "[dry] label: $name"
        return 0
    fi
    gh label create "$name" --color "$color" --description "$desc" >/dev/null 2>&1 \
        && echo "  + label: $name" \
        || echo "  ! label failed: $name"
}

# -----------------------------------------------------------------------------
# Helper: create milestone if missing
# -----------------------------------------------------------------------------
create_milestone() {
    local title="$1" desc="$2"
    if gh api "repos/$REPO/milestones" --jq '.[].title' 2>/dev/null | grep -qxF "$title"; then
        return 0
    fi
    if [[ "$DRY_RUN" == "true" ]]; then
        echo "[dry] milestone: $title"
        return 0
    fi
    gh api "repos/$REPO/milestones" -X POST -f title="$title" -f description="$desc" >/dev/null 2>&1 \
        && echo "  + milestone: $title" \
        || echo "  ! milestone failed: $title"
}

# -----------------------------------------------------------------------------
# Helper: create issue if missing
# Args: key  title  body  milestone  label1 label2 ...
# -----------------------------------------------------------------------------
create_issue() {
    local key="$1" title="$2" body="$3" milestone="$4"
    shift 4
    local labels=("$@")

    # Search for existing issue containing the key in the title
    if gh issue list --state all --search "in:title \"$key\"" --json number --jq '.[].number' 2>/dev/null | grep -q .; then
        local existing
        existing=$(gh issue list --state all --search "in:title \"$key\"" --json number --jq '.[0].number')
        echo "  = #$existing (exists): $title"
        return 0
    fi

    if [[ "$DRY_RUN" == "true" ]]; then
        echo "  [dry] $title"
        return 0
    fi

    # Write body to temp file (avoids shell-escaping issues)
    local tmp
    tmp=$(mktemp)
    printf '%s' "$body" > "$tmp"

    local label_args=()
    for l in "${labels[@]}"; do
        label_args+=(--label "$l")
    done

    local ms_arg=()
    [[ -n "$milestone" ]] && ms_arg=(--milestone "$milestone")

    local url
    if url=$(gh issue create --title "$title" --body-file "$tmp" "${label_args[@]}" "${ms_arg[@]}" 2>&1); then
        echo "  + $url"
    else
        echo "  ! FAILED: $title -> $url"
    fi
    rm -f "$tmp"
}

# -----------------------------------------------------------------------------
# 1. Labels
# -----------------------------------------------------------------------------
echo "=== Labels ==="
create_label "bug"              "d73a4a" "Something is not working"
create_label "security"         "b60205" "Security or data-sovereignty impact"
create_label "feature"          "a2eeef" "New functionality"
create_label "refactor"         "fbca04" "Restructuring without behaviour change"
create_label "docs"             "0075ca" "Documentation only"
create_label "launcher"         "5319e7" "launcher/ (Electron Node + Coordinator UI)"
create_label "coordinator"      "1d76db" "Coordinator control plane (src/core, odoo-proxy, deploy/docker)"
create_label "inference"        "c5def5" "Inference tracks: Dynamo, RPC, llama.cpp"
create_label "ui"               "d4c5f9" "nettrades-ui"
create_label "scripts"          "bfd4f2" "scripts/ directory"
create_label "odoo-modules"     "8b4789" "odoo-modules/"
create_label "phase-a"          "fbca04" "Phase A — Coordinator production maintainability"
create_label "node-mvp"         "fbca04" "Node MVP — zero-Docker, signed installer"
create_label "blocked"          "d93f0b" "Blocked by an external dependency"
create_label "partial"          "fef2c0" "Partially addressed"
create_label "deferred"         "ededed" "Acknowledged, not scheduled"
create_label "p0"               "b60205" "Blocks the current milestone"
create_label "p1"               "d93f0b" "Next in line"
create_label "p2"               "ededed" "Nice to have"
create_label "good-first-issue" "7057ff" "Good for a newcomer"
echo ""

# -----------------------------------------------------------------------------
# 2. Milestones
# -----------------------------------------------------------------------------
echo "=== Milestones ==="
create_milestone "Node MVP" \
    "SQLite + OS keychain + bundled llama.cpp; signed installer; no Docker or WSL."
create_milestone "Coordinator Phase A" \
    "upgrade.sh, migrations, status, doctor, scheduled backup. Makes the Coordinator maintainable at scale."
echo ""

# -----------------------------------------------------------------------------
# 3. BUG-CATALOG issues (active only — FIXED/CLOSED/RETIRED stay in git history)
# -----------------------------------------------------------------------------
echo "=== BUG-CATALOG issues (active only) ==="

create_issue \
    "BUG-003" \
    "BUG-003 — odoo-proxy uses fixed admin UID for /jsonrpc" \
"## From BUG-CATALOG.md (BUG-003)

**Status:** DEFERRED (ADR-021 / Phase 4)
**Severity:** Critical (security)
**Location:** \`src/core/odoo_proxy/main.py\` (constant \`ODOO_USER\`); \`src/connectors/odoo.py\` (\`_authenticate_internal\`)

### Symptom
The legacy \`/jsonrpc\` path runs as UID 1 (admin). Odoo record rules are bypassed. Multi-company isolation is defeated on that path. Audit logs say \"admin\".

### Current state
JSON-2 path uses \`ODOO_SERVICE_API_KEY\` (scoped, via \`nettrades-service\` user). The legacy \`/jsonrpc\` path still defaults \`ODOO_USER\` to \`1\` (see \`main.py\` L36).

### Why deferred
Not on the demo path. Fix as part of the Coordinator migration (ADR-020 / ADR-021) when \`odoo-proxy\` is refactored.

### Acceptance criteria
- [ ] The legacy \`/jsonrpc\` path uses \`nettrades-service\` (or a per-tenant scoped user), not UID 1.
- [ ] \`verify-deployment.sh\` still passes (\`PASS: 32+\`).

Ref: \`DECISIONS.md\` ADR-021; \`HANDOFF.md\` known issues." \
    "" \
    "bug" "security" "coordinator" "deferred" "p2"

create_issue \
    "BUG-007" \
    "BUG-007 — gpu.cluster fields (partial; UI polish remaining)" \
"## From BUG-CATALOG.md (BUG-007)

**Status:** PARTIAL (fields added; methods superseded)
**Severity:** High (functional)
**Location:** \`odoo-modules/nettrades_gpu_admin/models/gpu_cluster.py\`

### What's done
- \`layer_assignment\` field — added, verified in DB
- \`rpc_master_node_id\` field — added
- \`recompute_layers()\` — not needed; algorithm lives in \`src/core/rpc_scheduler.py::compute_layer_assignment()\`
- \`llama_rpc_cluster\` trust_mode option — not needed; supervisor distinguishes tracks by \`trust_mode == 'company_multi_gpu'\`

### What's left (cosmetic)
- [ ] Add \`llama_rpc_cluster\` as an explicit \`trust_mode\` option in the UI (not functional).

Ref: \`DECISIONS.md\` ADR-019." \
    "" \
    "bug" "odoo-modules" "partial" "p2"

create_issue \
    "BUG-042" \
    "BUG-042 — audit-views.py false positive on nested One2many fields" \
"## From BUG-CATALOG.md (BUG-042)

**Status:** OPEN (diagnostic tool only)
**Severity:** Low
**Location:** \`scripts/audit-views.py\`

### Symptom
Files like \`self_improving_config_views.xml\` are flagged for referencing \`name\`, \`trigger_type\`, \`threshold_value\` on \`self.improving.config\` — but those fields are inside a nested \`<list>\` for the \`trigger_ids\` One2many, so they refer to \`trigger.config\`, not \`self.improving.config\`.

### Fix when scheduled
Track model context in \`check_view_file\`. When descending into a relational field, switch to the comodel.

### Impact
Only affects the \`audit-views.py\` diagnostic tool. Not on any production path." \
    "" \
    "bug" "scripts" "p2" "good-first-issue"

create_issue \
    "BUG-043" \
    "BUG-043 — Discovery thread calls self.env from a background thread" \
"## From BUG-CATALOG.md (BUG-043)

**Status:** OPEN (latent — blocked by avahi not installed)
**Severity:** Medium (will break when avahi is installed)
**Location:** \`nettrades_bridge/controllers/discovery.py\`

### Symptom
\`_get_version\`, \`_get_gpu_count\`, \`_get_model_count\` are called from inside \`_discovery_loop\`, which runs in a background thread. Odoo cursors are not thread-safe.

### Why it doesn't fire now
\`python-avahi\` is not installed, so \`AVAHI_AVAILABLE is False\` and \`_discovery_loop\` never runs.

### Fix when avahi is enabled
- [ ] Resolve env-dependent values before spawning the thread; pass them as plain Python data in the runtime state dict. Example already in the file as a comment." \
    "" \
    "bug" "coordinator" "blocked" "p1"
echo ""

# -----------------------------------------------------------------------------
# 4. HANDOFF next steps → issues
# -----------------------------------------------------------------------------
echo "=== HANDOFF next steps ==="

create_issue \
    "launcher-split" \
    "Launcher: split main.js into node-runtime and local-store modules" \
"## From HANDOFF.md — Next step 1

### Context
\`launcher/main.js\` is a single large file that still reads \`PROJECT_ROOT\`, \`COMPOSE_FILE\`, and \`.env\`. That assumes Docker, WSL, and a repo clone — the opposite of LM Studio-style mass-market install. See \`docs/developer/launcher-architecture.md\` and \`DECISIONS.md\` ADR-025.

### What to do
- [ ] Create \`launcher/src/node-runtime.js\` — bundled \`llama-server\` spawner, hardware detection, VRAM admission.
- [ ] Create \`launcher/src/local-store.js\` — SQLite WAL + OS keychain.
- [ ] Create \`launcher/src/coordinator-client.js\` — HTTP client for Coordinator mode.
- [ ] Create \`launcher/src/docker-manager.js\` — Docker Compose, for Coordinator-only installs.
- [ ] Keep \`launcher/main.js\` for window lifecycle, auto-updater, IPC registration only.
- [ ] Delete \`launcher/electron/\` (dead prototype; \`package.json\` points to \`main.js\`).

### Acceptance criteria
- [ ] \`npm test\` passes.
- [ ] The app still launches in Local mode without Docker or WSL.
- [ ] No shell-string handlers remain (only \`spawn(bin, argsArray)\`).

Ref: \`DECISIONS.md\` ADR-025; \`docs/developer/launcher-architecture.md\`." \
    "Node MVP" \
    "refactor" "launcher" "node-mvp" "p0"

create_issue \
    "bundled-llama-binary" \
    "Launcher: bundle llama-server per platform; spawn from ~/.nettrades/bin/" \
"## From HANDOFF.md — Next step 2

### Context
The Launcher must spawn a **bundled** \`llama-server\` binary as a sidecar — not \`docker compose\`. Arguments passed as an array (\`spawn(bin, argsArray)\`), never a shell string. See \`DECISIONS.md\` ADR-025.

### What to do
- [ ] Add \`scripts/download-llama-binaries.sh\` that fetches platform-specific \`llama-server\` builds into \`launcher/resources/bin/<platform>/\`.
- [ ] Launcher spawns from \`~/.nettrades/bin/<platform>/\` on first run.
- [ ] Poll \`/health\` until the server is ready; keep a stderr tail for diagnostics.
- [ ] Support CUDA, Metal, Vulkan per platform.

### Acceptance criteria
- [ ] On a fresh Windows machine without Docker, the Node starts \`llama-server\` and serves a model.
- [ ] No shell strings in the spawn path.

Ref: \`DECISIONS.md\` ADR-025." \
    "Node MVP" \
    "feature" "launcher" "node-mvp" "p0"

create_issue \
    "sqlite-local-store" \
    "Launcher: SQLite WAL local store replacing .env and Odoo reads" \
"## From HANDOFF.md — Next step 3

### Context
The Node must not use Postgres or Odoo. State lives in SQLite WAL at \`~/.nettrades/node.db\`. Secrets live in the OS keychain. See \`DECISIONS.md\` ADR-022 and ADR-025.

### What to do
- [ ] Add \`better-sqlite3\` to \`launcher/package.json\`.
- [ ] On first launch, create \`~/.nettrades/node.db\` with:
  - \`PRAGMA journal_mode = WAL\`
  - \`PRAGMA synchronous = NORMAL\`
  - \`busy_timeout = 5000\`
- [ ] Tables: \`local_users\`, \`local_tokens\`, \`chat_history\`, \`model_catalog_cache\`, \`settings\`.
- [ ] Replace \`.env\` reads with reads from \`local-store.js\`.
- [ ] Replace Odoo JSON-RPC reads with SQLite reads.

### Acceptance criteria
- [ ] \`node.db\` exists at \`~/.nettrades/node.db\`.
- [ ] Chat history survives app restart.
- [ ] No \`.env\` reads remain in the Launcher local path.

Ref: \`DECISIONS.md\` ADR-022, ADR-025." \
    "Node MVP" \
    "refactor" "launcher" "node-mvp" "p0"

create_issue \
    "code-signing" \
    "Launcher: acquire OV Authenticode cert; configure electron-builder + auto-update" \
"## From HANDOFF.md — Next step 4

### Context
The Node cannot ship without a signed installer. \`electron-updater\` rejects unsigned installs. See \`DECISIONS.md\` ADR-026.

### What to do
- [ ] Acquire an OV Authenticode certificate (~\$150–300/yr; Azure Trusted Signing preferred at ~\$10/mo).
- [ ] Configure \`electron-builder\`:
  - Windows: NSIS + \`forceCodeSigning: true\`.
  - macOS: DMG + \`hardenedRuntime: true\` + \`notarize: true\`.
  - Linux: AppImage + \`.deb\`.
- [ ] Configure \`electron-updater\` with a \`publish\` provider pointing at GitHub Releases (or S3).
- [ ] On Windows, the updater re-runs the installer silently (Ollama pattern).
- [ ] Every release is a signed git tag (\`vX.Y.Z\`) and a signed GitHub Release.

### Acceptance criteria
- [ ] Build produces signed artifacts on all three platforms.
- [ ] Auto-update downloads and installs a new version on a test machine.

Ref: \`DECISIONS.md\` ADR-026." \
    "Node MVP" \
    "feature" "launcher" "node-mvp" "p1"

create_issue \
    "coordinator-upgrade" \
    "Coordinator: upgrade.sh with migrations, backup, rollback" \
"## From HANDOFF.md — Next step 5

### Context
The Coordinator currently installs via \`git clone\` + \`nettrades-setup.sh\`. There is no upgrade path that reaches existing installs. See \`STRATEGIC-ROADMAP.md\` Phase A.

### What to do
- [ ] Add \`VERSION\` file (\`0.1.0\`).
- [ ] Add \`scripts/migrations/\` with numbered SQL files and a \`schema_versions\` table.
- [ ] Add \`scripts/apply-migrations.py\` (idempotent, transactional per file).
- [ ] Add \`scripts/upgrade.sh\`:
  \`\`\`
  1. git fetch --tags
  2. BACKUP: pg_dump × 3 + bao raft snapshot + .env → backups/<date>.tgz
  3. git checkout vX.Y.Z
  4. docker compose pull
  5. docker compose up -d --wait
  6. python scripts/apply-migrations.py
  7. verify-deployment.sh → PASS: 34+
     on failure: git checkout <previous tag> && docker compose up -d
       if that fails: restore.sh backups/<date>.tgz
  \`\`\`
- [ ] Tested \`restore.sh\` (take backup → destroy → restore → verify PASS: 32+).
- [ ] No \`:latest\` tags in production.

### Acceptance criteria
- [ ] \`upgrade.sh --dry-run\` prints the plan without changing state.
- [ ] A real upgrade from \`v0.1.0\` to \`v0.1.1\` succeeds.
- [ ] \`restore.sh\` restores a real backup and \`verify-deployment.sh\` passes.

Ref: \`STRATEGIC-ROADMAP.md\` Phase A; \`DECISIONS.md\` ADR-026." \
    "Coordinator Phase A" \
    "feature" "coordinator" "phase-a" "p0"

create_issue \
    "status-doctor" \
    "Coordinator: add status.sh and doctor.sh operator commands" \
"## From HANDOFF.md — operational gap

### Context
Operators have \`verify-deployment.sh\` (32 checks) but no single green/red summary and no remediation hints when checks fail.

### What to do
- [ ] \`scripts/status.sh\` — one-screen green/red: containers, endpoints, vault, disk, last backup.
- [ ] \`scripts/doctor.sh\` — runs \`verify-deployment.sh\` and prints a remediation hint for each failed check.
- [ ] Both callable via a \`nettrades\` CLI dispatcher (\`status\`, \`doctor\`, \`backup\`, \`upgrade\`, \`version\`).

### Acceptance criteria
- [ ] \`status.sh\` prints one line per subsystem with PASS/FAIL.
- [ ] \`doctor.sh\` prints remediation for each failure.
- [ ] \`verify-deployment.sh\` still passes (\`PASS: 32+\`).

Ref: \`STRATEGIC-ROADMAP.md\` Phase A." \
    "Coordinator Phase A" \
    "feature" "coordinator" "phase-a" "p1"

create_issue \
    "scheduled-backup" \
    "Coordinator: scheduled backup.sh + systemd timer" \
"## From HANDOFF.md — operational gap

### Context
\`backup.sh\` exists but only runs when someone remembers. The first disaster is the last one.

### What to do
- [ ] Add \`systemd/nettrades-backup.timer\` (daily 02:00, \`Persistent=true\`).
- [ ] Add \`systemd/nettrades-backup.service\`.
- [ ] Install both via \`nettrades-setup.sh\`.
- [ ] \`backup.sh\` writes \`nettrades_backup_last_success_timestamp\` metric; \`BackupTooOld\` alert fires if stale by 24h.

### Acceptance criteria
- [ ] Timer fires nightly; metric updates.
- [ ] Restoring from a timer-created backup succeeds (see \`coordinator-upgrade\` issue).

Ref: \`STRATEGIC-ROADMAP.md\` Phase A; \`DECISIONS.md\` ADR-014." \
    "Coordinator Phase A" \
    "feature" "coordinator" "phase-a" "p1"

# --- Open questions from HANDOFF ---

create_issue \
    "install-root" \
    "Decision: Coordinator install root — /opt/nettrades or ~/nettrades-platform?" \
"## From HANDOFF.md — open question

### Context
Every subsequent script (\`upgrade.sh\`, \`status.sh\`, \`backup.sh\`) depends on this. Changing it later requires a migration script on every existing install.

### Options
- **\`/opt/nettrades\`** — matches FHS, survives user deletion, proper permissions.
- **\`~/nettrades-platform\`** — current, simpler, but user-owned and fragile.

### Recommendation
\`/opt/nettrades\`. Node tier stays at \`~/.nettrades\` (per-user); no conflict.

### Blocked by
This decision blocks \`coordinator-upgrade\`, \`status-doctor\`, \`scheduled-backup\`.

### Acceptance
- [ ] Decision recorded in \`DECISIONS.md\` as an ADR.
- [ ] Path reflected in \`STRATEGIC-ROADMAP.md\` Phase A." \
    "Coordinator Phase A" \
    "docs" "coordinator" "phase-a" "p1"

create_issue \
    "upgrade-mechanism" \
    "Decision: Coordinator upgrade mechanism — git tag checkout or Docker image tags?" \
"## From HANDOFF.md — open question

### Context
Determines how \`upgrade.sh\` is written. Changing it later means rewriting the upgrade path.

### Options
- **A: git tag checkout** — \`git fetch --tags && git checkout vX.Y.Z\`. Zero infrastructure. The compose file and code are always in sync.
- **B: Docker image tags** — \`ghcr.io/nettrades/coordinator:X.Y.Z\`. Needs CI image publishing.

### Recommendation
Start with **A**. Move to **B** when CI publishes images (Phase B). Both can coexist.

### Blocked by
This decision blocks \`coordinator-upgrade\`.

### Acceptance
- [ ] Decision recorded in \`DECISIONS.md\` ADR-026 (or a new ADR)." \
    "Coordinator Phase A" \
    "docs" "coordinator" "phase-a" "p1"

# --- Gotcha from HANDOFF ---

create_issue \
    "license-header" \
    "docker-compose.yaml header still says AGPL-3.0 — change to BUSL-1.1" \
"## From HANDOFF.md — known gotcha

### Context
Every other artifact (\`README.md\`, \`DECISIONS.md\` ADR-016, \`main.go\`, \`LICENSE.txt\`) says **BUSL-1.1 → Open RAIL-S**. \`deploy/docker/docker-compose.yaml\` still has the old AGPL-3.0 header. A file under two incompatible licenses is a legal defect.

### What to do
- [ ] Replace the AGPL paragraph in \`deploy/docker/docker-compose.yaml\` with the BUSL header block from \`nettrades-netsvc/main.go\`:
  \`\`\`
  # SPDX-License-Identifier: BUSL-1.1 OR LicenseRef-NETTRADES-Commercial
  # Licensed under LICENSE.txt (BUSL-1.1 -> Open RAIL-S) and strictly conditioned
  # upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
  # NETTRADES LIMITED (UK Company No. 08160657). Patent Pending.
  # THE FUTURE OF WORK is a registered trade mark in the United Kingdom
  # (No. UK00004257743) of NETTRADES LIMITED.
  # Distributed WITHOUT ANY WARRANTY.
  \`\`\`
- [ ] Grep the repo for \`AGPL-3.0\` in first-party files (exclude \`third-party/\`, \`notices\`, \`node_modules\`):
  \`\`\`bash
  grep -rln \"AGPL-3.0\" --include=\"*.yaml\" --include=\"*.py\" --include=\"*.md\" --include=\"*.sh\" . 2>/dev/null | grep -v \"archive\\|notices\\|third-party\\|node_modules\"
  \`\`\`

### Acceptance
- [ ] No first-party file says AGPL-3.0.
- [ ] \`verify-deployment.sh\` still passes." \
    "" \
    "bug" "docs" "phase-a" "p1"

echo ""
echo "=== Done ==="
echo ""
echo "Summary:"
gh issue list --limit 100 --state open --json number,title,labels \
    --jq '.[] | \"#\\(.number)\t\\(.title)\"' | head -30
echo ""
echo "Next steps:"
echo "  1. Review the created issues on GitHub."
echo "  2. If all look correct, delete BUG-CATALOG.md:"
echo "       git rm BUG-CATALOG.md"
echo "       git commit -m \"chore: migrate BUG-CATALOG to GitHub Issues\""
echo "  3. Update HANDOFF.md: replace the 'Known Issues' table with:"
echo "       **Open work:** see GitHub Issues."
echo "       Filter by \`milestone:Node MVP\` for the current milestone."
echo "  4. Future commits should close issues:"
echo "       git commit -m \"fix(launcher): split main.js\n\nCloses #<issue-number>\""