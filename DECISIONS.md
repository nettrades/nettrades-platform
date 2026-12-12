# Architectural Decisions

**Format:** ADR (Architecture Decision Record), adapted from Michael Nygard.
**Status legend:**
- **Accepted** — the decision holds; do not change without a new ADR.
- **Accepted — revised** — the original text was updated; this version is authoritative.
- **Superseded by ADR-XXX** — historical only.

**Reading order:** Start with the **Strategic context** below, then read ADR-020, ADR-021, ADR-022, ADR-025, ADR-026, and ADR-028. Those six define the current product. The rest are supporting decisions or historical context.

---

## Strategic context — why the platform is being decoupled from Odoo

The platform started as an Odoo-centric sovereign AI stack. That was the wrong long-term shape, for three reasons:

1. **Odoo's release cadence is incompatible with a mass-market product.** Odoo ships a major version every year. Every major version breaks custom modules. If NETTRADES' core lived in Odoo, every customer would need an Odoo migration every year. With millions of Node installs, that migration burden is unmanageable.

2. **Odoo 20 moved AI behind IAP credits and the Custom/Enterprise plan.** On-premise customers no longer get "bring your own key" through Settings; external AI goes through MCP, and the commercial framing is IAP-first[reference:6]. Building the platform "inside Odoo" would make Odoo's AI monetisation NETTRADES' AI monetisation.

3. **The product differentiators are not in the ERP layer.** Sovereign inference on the customer's own GPUs, fail-loud failover across heterogeneous hardware, and multi-ERP orchestration (Odoo, Salesforce, SAP in the same tenant) do not require Odoo to be the core.

**The product strategy is therefore: Node first, Coordinator second, Odoo third.**
- **Node** is a standalone desktop application that installs like LM Studio: signed installer, auto-update, no Docker, no WSL, no repo clone, SQLite + OS keychain, bundled inference binary.
- **Coordinator** is the governance/control plane. It runs on any Node; it does not require Odoo or PostgreSQL for a single-user deployment.
- **Odoo** is an optional connector. `odoo-proxy` remains the low-latency transport for Odoo; MCP is the standard connector for SAP, Salesforce, and n8n.

Everything below is consistent with that strategy. ADRs that are not have been marked superseded.

---

## ADR-001 — Business entities live in Odoo ORM; operational state lives in `nettrades_infra`

**Date:** 2026-08
**Revised:** 2026-09-17, 2026-11-05
**Status:** **Superseded by ADR-020**

This ADR described the Odoo-centric split. ADR-020 replaces it: platform entities (node, cluster, session, person, agent_run, secret_reference) live in the Coordinator database, and Odoo is referenced through `external_refs`. Do not implement ADR-001.

---

## ADR-002 — `nettrades_infra` is the operational system of record

**Date:** 2026-09-17
**Revised:** 2026-11-05, 2026-12-07
**Status:** **Accepted — revised (2026-12-07)**

### Context

Agents and services produce operational telemetry that is not business data: GPU heartbeats every 10 seconds, inference job queue entries, saga coordination state, idempotency keys, admin action audit, egress audit, and operator secrets.

### Decision

The following tables live in a separate PostgreSQL database (`nettrades_infra`), not in the Odoo DB:

| Table | Purpose | Added |
|---|---|---|
| `nettrades_rpc_cluster` | RPC topology snapshots | 2026-09 |
| `nettrades_rpc_node` | RPC worker membership | 2026-09 |
| `nettrades_session_binding` | thread → track pinning | 2026-09 |
| `nettrades_failure_log` | Failover audit trail | 2026-09 |
| `nettrades_saga_log` | Cross-system coordination state | 2026-11 |
| `nettrades_idempotency_keys` | Retry safety | 2026-11 |
| `nettrades_admin_audit` | Admin console action log | 2026-11 |
| `nettrades_egress_audit` | Outbound connection log | 2026-11 |

**Revision note (2026-12-07):** `nettrades_secrets` and `nettrades_secrets_audit` are **removed from this table list**. Secrets now live in OpenBao on the Coordinator and in the OS keychain on the Node (ADR-022). If envelope-encrypted secret references are needed in `nettrades_infra`, they get a new table (`nettrades_secret_reference`) with a `key_id` column, and that change requires its own ADR.

The schema is defined in `init-infra.sql`.

### Consequences

- Odoo upgrades do not touch agent infrastructure.
- The infra DB is unaffected by which CRM/ERP the tenant uses.
- Backups can have different retention policies per database.
- Heartbeat traffic does not compete with Odoo queries for connection pool slots or CPU.

### Alternatives considered

- Store all in the Odoo DB — rejected. It couples agent infrastructure to Odoo's schema.
- Keep secrets in `.env` — rejected. See ADR-015 (superseded by ADR-022).
- Keep secrets in `ir.config_parameter` — rejected. Cleartext and included in every dump.

---

## ADR-003 — LangGraph checkpoints are independent of the ERP

**Date:** 2026-09-17
**Status:** **Accepted**

### Context

LangGraph persists agent execution state (message history, graph decisions, tool results) to support resumption after failures.

### Decision

Checkpoints live in their own PostgreSQL database (`checkpoints`), managed by `AsyncPostgresSaver`. Tables: `checkpoints`, `checkpoint_writes`, `checkpoint_blobs`. The checkpointer is instantiated against `checkpoints`, not `odoo`.

### Consequences

- A spoke failure loses only the in-flight generation. The full conversation transcript survives.
- Checkpoints have their own retention policy (default 90 days).
- Tenants are isolated by `thread_id` namespacing (e.g. `f"{tenant_id}:{user_thread_id}"`).
- An ERP swap does not require migrating checkpoint data.

### Alternatives considered

- Store checkpoints in Odoo tables — rejected. Checkpoints are the agent's own memory, not business entities.
- Store checkpoints in memory — rejected. A process restart loses all conversation state.

---

## ADR-004 — The Enterprise Gateway is the single path to any business system

**Date:** 2026-09-17
**Status:** **Superseded by ADR-021**

ADR-004 described a `ConnectorRegistry` that resolves connector classes per tenant. ADR-021 replaces that with MCP server manifests and a platform gateway. The gateway's role (auth, mode, sessions, audit) survives; the `ConnectorRegistry` does not. Do not implement ADR-004's registry.

---

## ADR-005 — NETTRADES owns business entities; Odoo is a connector

**Date:** 2026-09-17
**Status:** **Superseded by ADR-020**

ADR-005 introduced `nettrades_core` as the source of truth. ADR-020 names the Coordinator database as the owner of platform entities and keeps Odoo as an external reference. The intent is the same; the vocabulary and the ownership boundary are now in ADR-020. Do not create a parallel `nettrades_core` database.

---

## ADR-006 — Hub / Sub-hub / Spoke physical topology

**Date:** 2026-08
**Revised:** 2026-12-07
**Status:** **Accepted — revised (2026-12-07)**

### Context

The platform serves multiple tenants across multiple physical sites. Centralising everything loses data sovereignty; distributing everything loses manageability.

### Decision

Three-tier topology, mapped to the current vocabulary:

- **Hub** (`nettrades.ai`): cross-tenant federation, marketplace, central management. Holds no tenant business data.
- **Coordinator** (one per client company or network): governance (identity, keys, budgets, audit, tenancy) + control (node registry, model-aware routing, failover policy). Runs on any Node. **Odoo is an optional connector, not a defining component.**
- **Node** (per computer): the standalone desktop agent. SQLite + OS keychain. Bundled inference binary. No Docker, no WSL, no repo clone. ~200 MB RAM when idle.

### Consequences

- Client data stays on client hardware for on-prem workloads.
- The Hub can serve tenants who want cloud deployment.
- Nodes contribute compute without operational complexity.
- A Coordinator without Odoo is a valid, supported configuration.

### Alternatives considered

- Single-tier (everything on the Hub) — rejected. Loses data sovereignty.
- Two-tier (Hub + Node, no Coordinator) — rejected. Loses local policy and local admin.
- Coordinator that requires Odoo — rejected. Contradicts the Node-first strategy and ADR-020.

---

## ADR-007 — Four inference tracks with session affinity and fail-loud failover

**Date:** 2026-09-18
**Status:** **Accepted**

### Context

Inference hardware spans from data-centre H200s to office PCs that may be switched off. A single inference strategy cannot serve all cases.

### Decision

Four tracks, selected in priority order:

1. **Dynamo** (data centre, tensor parallelism) — primary
2. **RPC cluster** (office PCs, pipeline parallelism) — office fallback
3. **Local llama.cpp** — single-machine fallback
4. **Remote API** — last resort, subject to Red/Yellow/Green mode

Once a conversation starts on a track, it stays there (session affinity). The KV cache is not portable.

On track failure, the supervisor evaluates the six-tier failover hierarchy:

1. Promote a warm spare (model cached, VRAM sufficient)
2. Fall back to Dynamo (if `allow_dynamo_fallback`)
3. Rebuild RPC with surviving workers (if `allow_rpc_partial_fallback`)
4. Route to marketplace (if `allow_marketplace_fallback`)
5. Route to external API (if `allow_external_api_fallback`)
6. **Fail loud** — raise `ClusterRecovering`, return HTTP 503 with `Retry-After: 30`

Tier 6 is terminal and cannot be disabled. The platform never silently downgrades to a smaller model.

### Consequences

- Conversations cannot be migrated between tracks. This is a hard constraint of the KV cache.
- A spoke power-off loses the in-flight turn, but the conversation transcript survives via the checkpointer.
- `ClusterRecovering` is not counted by the circuit breaker (see `invoke.py` and `supervisor.py`).

### Alternatives considered

- Round-robin across tracks — rejected. Breaks KV cache locality.
- Automatic failover mid-turn — rejected. The partial generation cannot be transferred.
- Silent downgrade to local llama.cpp — rejected. Produces visibly worse answers mid-conversation.

---

## ADR-008 — Health monitor in the LangGraph service, not Odoo cron

**Date:** 2026-09-18
**Status:** **Accepted**

### Decision

The monitor runs as an asyncio task inside the LangGraph service (`src/core/node_health.py`). Two signals:

- **Push heartbeat** — the Node POSTs every 10 seconds to `POST /nodes/heartbeat`.
- **Pull probe** — the monitor HTTP-GETs each Node's `/health` every 10 seconds.

Marks a node unhealthy after 3 consecutive failures (or a heartbeat older than 30 seconds). Restores it after 2 consecutive successes. Writes durable heartbeats to `nettrades_infra.nettrades_rpc_node`.

### Consequences

- Real-time detection (10s vs Odoo cron's 1-minute minimum).
- Health monitoring does not depend on Odoo being up.
- The monitor coordinates with the supervisor's recovery callbacks via `_on_rpc_node_failure`.

### Alternatives considered

- Odoo cron — rejected for latency and coupling reasons.
- A separate service — rejected as over-engineering.
- TCP probes of RPC workers — rejected after the 2026-10-28 incident (phantom connections).

---

## ADR-009 — WireGuard for all cross-network traffic

**Date:** 2026-08
**Status:** **Accepted**

### Decision

WireGuard, configured in three physically separate networks:

- **Admin VPN**: `10.10.10.0/24` (operator SSH access)
- **Internal RPC**: `10.100.0.0/24` (RPC master ↔ Node)
- **Control plane**: `10.200.0.0/24` (heartbeat, admin API)

Node private keys are generated on the Node and never leave. Registration is token-authenticated. Peer revocation on node failure is a single API call.

The Windows service implements the tunnel via the official `tunnel.dll` embeddable service (`WireGuardTunnel$NETTRADES`).

### Consequences

- Secure communication across untrusted networks.
- Peer management is scriptable from the Coordinator or the admin console.
- The `nettrades_wireguard` Odoo module is optional; the `wireguard-manager.sh` script is the source of truth on the Coordinator.

### Alternatives considered

- SSH tunnels — rejected. Not mesh.
- Tailscale / ZeroTier — rejected. External coordination server conflicts with the sovereign requirement.

---

## ADR-010 — Modules install in dependency order, one at a time

**Date:** 2026-09-17
**Revised:** 2026-11-05
**Status:** **Accepted — revised (2026-11-05)**

### Decision

`install-modules.sh` installs one module at a time in a hardcoded order. Each install has a 120-second timeout.

On failure, the script exits non-zero. The previous behaviour — log and continue, then exit 0 — made a broken install look like a success. That was the direct cause of the "14 modules failed but the script said OK" bug in October 2026.

The `--auto` flag suppresses the interactive prompt. It does not suppress failure propagation.

No third-party module is required for the platform to boot. If `llm_openai` or `queue_job` fails to install, the platform runs on env-var config for LLM and on a `src/core` job queue.

### Consequences

- Failures are isolated to one module.
- The exit code reflects reality.
- Adding a new module requires updating the order in the script.
- A missing third-party module degrades a feature, not the platform.

### Alternatives considered

- Continue on failure — rejected. It hid bugs.
- Batch install — rejected. It cannot isolate the failing module.

---

## ADR-011 — Odoo is a connector, not the platform core

**Date:** 2026-11-05
**Status:** **Accepted**

### Context

Odoo 20 introduced AI features that run through Odoo's IAP servers (`iap.odoo.com`) on a metered credit model, even for on-premise customers. The "bring your own key" escape hatch that Odoo 19 offered was removed. Odoo 20's AI features require IAP credits, and MCP support is tied to the Custom/Enterprise plan[reference:7][reference:8].

The platform's differentiators are not in the ERP layer. They are in:

- Sovereign inference (customer's own GPUs, no meter, no data egress).
- Fail-loud failover across heterogeneous hardware.
- Multi-ERP orchestration (Odoo, Salesforce, SAP in the same tenant).

None of those require Odoo to be the core.

### Decision

Odoo is the default business-document connector, not the platform core. The platform core is:

- `src/core` — supervisor, scheduler, health monitor, routing, connectors, secrets, admin API
- `nettrades_infra` — operational state
- `nettrades-ui` — chat, admin, backup/restore
- The inference fabric — Dynamo, RPC, local, remote

A tenant may run Odoo 16, Odoo 19, Odoo 20, Salesforce, or SAP. The supervisor's routing decisions do not change.

### Consequences

- The platform can be sold without requiring Odoo.
- Odoo's AI monetisation does not become NETTRADES' AI monetisation.
- The connector layer is the product surface for ERP integration.
- Odoo upgrades affect only the connector, not the platform.

### Alternatives considered

- Stay "inside Odoo" — rejected. The platform becomes a funnel for Odoo's paid tiers.
- Drop Odoo entirely — rejected. Odoo gives real business documents (partners, invoices, HR, projects) with security and audit. Demote it, do not delete it.

---

## ADR-012 — Version-aware Odoo connector with protocol detection

**Date:** 2026-11-05
**Status:** **Superseded by ADR-021**

ADR-012 placed version detection in `OdooConnector` inside the proxy. ADR-021 moves version negotiation into the Odoo MCP server. The `odoo-proxy` keeps the fast JSON-2 transport; it does not own protocol detection. Do not duplicate the detection logic in both places.

---

## ADR-013 — Admin console in `nettrades-ui` with step-up auth and audit

**Date:** 2026-11-05
**Status:** **Accepted (implementation partially complete)**

### Decision

The admin console is an `/admin` router in `nettrades-ui`, not a separate container. It:

- requires `session['user']` and membership of `nettrades_gpu_admin.group_gpu_administrator`
- reuses the Electron Launcher's Backup tab HTML/JS; `window.api.*` is replaced by `fetch('/admin/api/*')`
- requires step-up re-authentication for destructive actions: restore, module install, container removal. Container restart does not require it.
- writes exactly one row per action to `nettrades_infra.nettrades_admin_audit`
- uses secure session cookies (`HttpOnly`, `Secure`, `SameSite=Strict`)
- enforces CSRF protection on all state-changing endpoints
- is gated by `ADMIN_WEB_ENABLED` in `.env` (default `true` on Coordinators, `false` on Nodes)

### Consequences

- One authentication system, one audit trail, no duplicated auth.
- A compromised browser session cannot perform a destructive action without the second factor.
- The Electron Launcher and the web admin share the same backend.

### Alternatives considered

- Separate `web-launcher` container — rejected. Duplicated auth, wrong OAuth endpoints, missing CSRF.
- Reuse the Odoo web UI for admin — rejected. Odoo's UI is ERP-shaped.

---

## ADR-014 — Backup via restic, extended in place

**Date:** 2026-11-05
**Status:** **Accepted (implementation complete, destination not yet configured)**

### Decision

Extend the existing scripts; do not create a parallel `backup-offhost.sh`.

- `backup.sh --remote` uploads to `BACKUP_REPOSITORY` via restic after the local backup completes. If `BACKUP_REPOSITORY` is empty, `--remote` is a no-op with a warning.
- `restore.sh --from-remote [--snapshot=<id>]` downloads a snapshot from `BACKUP_REPOSITORY` into a temp directory, then runs the existing restore path.
- `BACKUP_REPOSITORY` is a generic restic URL. No vendor is baked in.
- `BACKUP_PASSWORD` is generated by `phase-env.sh` alongside the other secrets, displayed once with an explicit loss warning.
- `backup.sh` writes a Prometheus textfile metric `nettrades_backup_last_success_timestamp` on every successful local backup. The `BackupTooOld` alert fires if it goes stale by 24 hours.
- The UI (Electron Backup tab and web `/admin` backup view) exposes the destination type selector, credential fields, "Test Connection", and a snapshot list.

### Consequences

- One backup code path, one restore code path.
- The customer can point backups at their own storage, including a network folder.
- Backups are client-side encrypted.
- Losing `BACKUP_PASSWORD` means losing the remote backups.

### Alternatives considered

- New `backup-offhost.sh` script — rejected. Duplicates logic.
- `rsync` to a remote — rejected. No encryption, no deduplication.
- `s3 cp` — rejected. No encryption at rest beyond provider.
- Backblaze B2 hardcoded — rejected. Customer's storage is unknown.

---

## ADR-015 — Secrets in encrypted `nettrades_infra`, not `.env` or `ir.config_parameter`

**Date:** 2026-11-05
**Status:** **Superseded by ADR-022**

ADR-015 described AES-256-GCM encryption of secrets in `nettrades_infra`. ADR-022 replaces that with OpenBao (Coordinator) and OS keychain (Node). The `nettrades_secrets` tables are removed from `init-infra.sql` as part of ADR-022.

---

## ADR-016 — Source-Available (`SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0`) plus commercial license, with ethical override and mandatory CLA

**Date:** 2026-11-05
**Revised:** 2026-11-27
**Status:** **Accepted — revised (2026-11-27)**

### Decision

- **Master License (`LICENSE.txt`):** All original code is licensed under **NETTRADES Source-Available License 1.0**, strictly conditioned upon continuous compliance with `ETHICAL-STATEMENT.md` and prohibiting unauthorized AI model scraping/training.
- **Free Additional Use Grant:** Production use is permitted free of charge for:
  - Households, independent developers, and small businesses operating up to **1 Coordinator and 25 Nodes/Computers**.
  - Accredited schools, colleges, universities, registered charities, non-profit research institutes, and public/non-profit hospitals (including NHS bodies) at **unlimited scale**.
  - Independent developers building and packaging AI agents for the official NETTRADES Marketplace.
- **Commercial License (`COMMERCIAL-LICENSE.md`):** Large enterprises (> 25 Nodes/Computers) and commercial hosted/SaaS providers require a paid Commercial EULA from **NETTRADES LIMITED**.
- **Mandatory CLA:** Every contributor must sign `Contributor-License-Agreement.md` before any PR is merged.
- **Patent Strategy:** Patent applications have been filed by **NETTRADES LIMITED**. Users receive only a narrow, revocable conditional patent license.

### Consequences

- `ETHICAL-STATEMENT.md` legally overrides all deployments.
- Hospitals, universities, and SMEs can adopt NETTRADES without AGPL network-copyleft blockers.
- Cloud giants cannot resell NETTRADES as a competing managed service
- All IP ownership and CLA assignments are unified under **NETTRADES LIMITED**.

### Alternatives considered

- **GNU AGPL-3.0 (superseded):** Rejected. AGPL-3.0 prohibits ethical use restrictions (Sections 7 and 10).
- **MIT or Apache-2.0:** Rejected. Permits closed-source SaaS competition with no ethical enforcement.
- **Pure Closed-Source:** Rejected. Eliminates community testing and bottom-up adoption.

---

## ADR-017 — Stay on Odoo 19 through 2027; upgrade only after the dependency is removed

**Date:** 2026-11-05
**Status:** **Accepted**

### Context

Odoo 19 has standard support through September 2028. Odoo 20 shipped in September 2026; support runs through September 2029.

The custom-module migration surface for Odoo 20 is larger than usual:

- `_sql_constraints` → `models.Constraint` / `UniqueIndex`
- `ir.model.access` + `ir.rule` → `ir.access` (`security/ir.access.csv`)
- `fields.Binary` → `BinaryValue`
- OWL 2 → OWL 3
- `get_param` / `set_param` → typed accessors
- Python 3.12 base

Those are all module-level rewrites, and they land at once if the upgrade is done today. The `llm_openai` and `queue_job` modules do not have 20.0 branches.

### Decision

- Deploy on Odoo 19 and stabilise the baseline.
- Execute ADR-011, ADR-020, ADR-021, and ADR-022 before considering the upgrade.
- Upgrade to Odoo 20 only when:
  - `nettrades_core` is the only mandatory NETTRADES module.
  - `llm_openai` and `queue_job` are not on the boot path.
  - The version-aware connector (now in the Odoo MCP server, ADR-021) is in place.
  - Operational state lives in `nettrades_infra` (ADR-002).
- The upgrade is then a connector exercise plus a `models.Constraint` / `ir.access.csv` rewrite in one or two modules, not a 195-module port.

### Consequences

- The platform is stable and supported for two years while the dependency is removed.
- The Odoo 20 migration is uneventful rather than existential.
- The platform's own features (inference, failover, admin, backup) do not wait for Odoo 20.

### Alternatives considered

- Upgrade now — rejected. Move functionality out of Odoo first.
- Stay on Odoo 19 until 2028 — rejected. Leaves no buffer for the eventual migration.
- Drop Odoo entirely from day one — rejected. Odoo's business documents are genuinely useful, and 15M+ existing Odoo users are a market.

---

## ADR-018 — The hub does not detect hardware locally

**Date:** 2026-11-16
**Status:** **Accepted**

### Context

`src/core/hardware_detection.py` was written to detect hardware from inside the LangGraph container. Containers do not have `/sys/class/drm` access, do not have `nvidia-smi` bind-mounted, and do not have the vendor tooling. Every detection call returned zero GPUs.

### Decision

The hub has exactly two sources of hardware truth:

1. **Coordinator records** — `nettrades_rpc_node` rows for every registered Node.
2. **Hub manifest** — `deploy/docker/hub-manifest.json`, generated by `scripts/lib/detect.py` on the host during `phase-deploy.sh`, mounted read-only into `langgraph-server` at `/app/hub-manifest.json`.

`supervisor.py` reads only from the health monitor. It never calls a local detector.

### Consequences

- The hub can only route to hardware that is either registered as a Node or written into the manifest. Unregistered hardware is unreachable. This is the correct security posture.
- `hardware_detection.py` is gone.

### Alternatives considered

- Bind-mount `/sys/class/drm` and `/dev/nvidia*` into the LangGraph container — rejected. Gives the AI orchestration service privileged host access.
- Run detection in a sidecar — rejected as over-engineering.

---

## ADR-019 — Two detection implementations, one data shape

**Date:** 2026-11-16
**Status:** **Accepted (consolidation into a shared package is a future ADR)**

### Decision

Keep two implementations:

- `scripts/lib/detect.py` + `scripts/vendor/*` — installer-time. Runs on the host. Writes the hub manifest.
- `scripts/spoke-agent.py::detect_gpus()` — runtime. Runs on the Node. Assigns per-GPU `rpc_port`, computes `HSA_OVERRIDE_GFX_VERSION`, has the Windows WMI fallback and the Apple Metal path.

Extract a shared `packages/nettrades-hardware/` package that both import. Keep the **schema** in that package (`GPUInfo`, `CapabilityManifest`) so a future "add a fourth detector" is a wiring change, not a schema change.

### Consequences

- The two implementations must be kept in sync on schema changes. The `GPUInfo` dataclass is duplicated today.
- `spoke-agent.py::detect_gpus()` is authoritative for runtime behaviour.
- `scripts/lib/detect.py` is authoritative for the manifest schema.
- A round-trip test is needed.

### Alternatives considered

- One detector, one process — rejected. Would need privileged container access or a separate service.
- One detector, two entry points, no schema — rejected. The manifest is a wire format.

---

## ADR-020 — Platform entities live in the Coordinator, not Odoo

**Date:** 2026-11-16
**Status:** **Accepted (supersedes ADR-001 and ADR-005)**

### Decision

`node`, `cluster`, `session`, `person`, `agent_run`, and `secret_reference` are owned by the Coordinator database. Odoo is referenced through `external_refs` (a JSON column holding `{system: "odoo", model: "res.partner", id: 42}`). No `nettrades_*` Odoo model is the system of record for an operational entity.

### Exit criterion

Stop Odoo. Demo claims 2 (distributed RPC) and 4 (fail-loud failover) still pass.

---

## ADR-021 — Connectors: `odoo-proxy` for Odoo, MCP for SAP/Salesforce/n8n

**Date:** 2026-11-05
**Revised:** 2026-12-07
**Status:** **Accepted — revised (2026-12-07, supersedes ADR-004 and ADR-012)**

### Context

The earlier wording said "Connectors are MCP servers" and "AbstractConnector is retired." That was too absolute. Odoo 19 MCP benchmarks show `search_records` at **9.9 ms p50** and `read_record` at **9.0 ms p50** for simple calls[reference:9]. In a multi-turn agent that makes 15–20 tool calls per turn, the per-call protocol overhead accumulates. The `odoo-proxy` exists because a pooled JSON-2 client avoids that overhead.

At the same time, SAP, Salesforce, and n8n do not have an optimized proxy. MCP is the right standard for them.

### Decision

- **Odoo** uses `odoo-proxy` as the **low-latency transport** for high-frequency calls. The proxy remains the platform gateway (auth, mode, sessions, audit) and gains a `/json/2/{model}/{method}` endpoint for Odoo 19+.
- **SAP, Salesforce, and n8n** use **MCP servers**.
- The **Odoo MCP server** is available as an optional path for customers who want a single protocol. It contains the version negotiation that ADR-012 placed in the proxy.
- `AbstractConnector` and the `ConnectorRegistry` are retired. The proxy's `ConnectorRegistry` is replaced by MCP server manifests for non-Odoo systems; the Odoo path does not go through the registry.

### Exit criterion

An Odoo 19 and Odoo 20 MCP conformance suite passes. Upgrading Odoo requires only a container tag change on the Odoo connector; the proxy remains compatible.

### Alternatives considered

- MCP-only for all systems — rejected. Slower for high-frequency Odoo calls and would have required rewriting the proxy's fast path.
- `odoo-proxy`-only for all systems — rejected. Would require building and maintaining a proxy for every ERP.

---

## ADR-022 — Secrets: OS keychain on Node, OpenBao on Coordinator

**Date:** 2026-11-05
**Revised:** 2026-12-07
**Status:** **Accepted — revised (2026-12-07, supersedes ADR-015)**

### Decision

- **Node:** secrets in the OS keychain (Windows DPAPI, macOS Keychain, Linux Secret Service). State in SQLite.
- **Coordinator:** OpenBao (MPL-2.0), not HashiCorp Vault (BUSL-1.1, IBM-owned). Master key outside the data database. Envelope encryption with a `key_id` column for rotation.
- **`.env` on the Coordinator** holds bootstrap values only: `POSTGRES_PASSWORD`, `NETTRADES_SECRETS_KEY`, `LANGGRAPH_API_KEY`, `PROXY_API_KEY`.
- `_sync_to_env` is deleted. Plaintext secrets are never written back to `.env`.
- The Node's local API requires a token generated on first run and shown once in the UI (Jupyter/Ollama pattern).

**Threat-model note (2026-12-07):** The OpenBao unseal key and the recovery token both live in `secrets/unseal/` (0700, 0600) and are mounted only into the sidecar. This is strictly stronger than OpenBao 2.5.0 (where the unseal key alone could mint root), but an attacker who reads the directory gets both files. For a single-operator Coordinator this is acceptable. For enterprise, split the recovery token into a separate mount (`secrets/recovery/`) or use Shamir shares. Document the chosen model in the deployment runbook.

### Exit criterion

A database dump alone does not reveal secrets; the UI never sees a file path to a secret.

---

## ADR-023 — Modules are signed child processes

**Date:** 2026-11-16
**Status:** **Accepted**

### Decision

Optional capabilities (Odoo MCP, n8n bridge, Agent Studio) are separate signed binaries with a manifest (name, version, signature, port: 0, scopes, healthcheck). The Launcher supervises them. Each module has its own process, its own `127.0.0.1` port, and its own secrets namespace. No in-process plugins, no shared `.env`, no shared `docker.sock`.

**Signature verification (2026-12-07):** The Launcher pins the public key that signs the module manifest. Revocation is a `revoked_modules` list in the Launcher's signed config. A module whose signature is valid but whose binary is older than the manifest is rejected. These three rules are required for "signed" to mean anything.

### Exit criterion

A module can be installed, updated, and removed without restarting the Node or affecting other modules.

---

## ADR-024 — Replica routing first, pipeline splitting second

**Date:** 2026-11-16
**Status:** **Accepted**

### Decision

The default distributed mode is replica routing (many Nodes each serving a model, model-aware router balancing users). Pipeline/tensor splitting is an advanced mode with a planner that shows expected tokens/s before enabling. Dynamo/vLLM are `InferenceBackend` implementations, not defaults.

**Latency budget (2026-12-07):** Replica routing is effective when the Coordinator is within **50 ms RTT of every Node**. Beyond that, the router cannot make timely placement decisions and pipeline splitting (or a local Coordinator) is required. The "ten workstations, 100 users" exit criterion assumes a LAN or a well-connected WAN; it is not a claim about transcontinental routing.

### Exit criterion

Ten workstations serve 100 users through the Coordinator over WireGuard/WAN, with model-aware placement and failover.

---

## ADR-025 — Node-first mass-market strategy

**Date:** 2026-12-07
**Status:** **Accepted**

### Context

LM Studio reached millions of downloads in two years by making the desktop app free for work and by shipping an installer that "just works". Ollama did the same with a silent installer re-run for updates. The NETTRADES Node is currently a repo-cloned Electron shell that reads PROJECT_ROOT, COMPOSE_FILE, and .env — it assumes Docker, WSL, and a development checkout. That is not mass-market.

LM Studio have shown that the winning pattern is: **signed installer, auto-update, no Docker, no WSL, no repo clone, no terminal.** LM Studio "updates itself" and the onboarding is "download an EXE, install it like any other Windows app, and you're in"[reference:10][reference:11]. 

Ollama uses a one-line shell script on Linux and a signed installer on Windows/macOS[reference:12].

The current `launcher/main.js` still assumes the repo is cloned (it reads `PROJECT_ROOT`, `COMPOSE_FILE`, `.env`) and `nettrades-netsvc` is built around WSL2 port forwarding. **The Node is not yet installable like LM Studio.** This ADR names the gap and the required shape.

### Decision

The Node must ship as:

1. **A signed native installer** per platform: `.exe` (NSIS), `.dmg` (notarized), `.AppImage`/`.deb`. No repo clone, no terminal, no Docker, no WSL.

2. **A bundled** `llama-server` **binary** in `~/.nettrades/bin/`, spawned as a sidecar via `spawn(bin, argsArray)` — never a shell string. Poll `/health` until ready.

3. **SQLite (WAL) as the only Node database** (`~/.nettrades/node.db`), with `journal_mode = WAL`, `synchronous = NORMAL`, and a 5s busy timeout. No Postgres, no Odoo.

4. **OS keychain for all secrets** (DPAPI / Keychain / Secret Service). No `.env`.

5. **Auto-update via** `electron-updater` with a signed update manifest. On Windows, the updater re-runs the installer silently (Ollama pattern). On macOS, notarization is mandatory.

6. **First run is zero-prompt:** create `node.db`, generate a local admin token, launch the Launcher. The user downloads a model from the in-app catalog and starts chatting.



### Consequences

- The Node becomes a real mass-market product, not a dev artifact.
- `nettrades-netsvc`'s WSL2 port forwarding is not part of the Node. It remains a Windows convenience for Coordinator deployments that use WSL.
- Code signing is a hard dependency. Without a signed installer, `electron-updater` fails verification and the app cannot self-update


### Alternatives considered

- Keep the repo-clone + shell-script install — rejected. It is not mass-market.
- Ship only a Docker image — rejected. Docker is Coordinator-only.
- Rely on `winget`/`brew` alone — rejected. They are secondary channels; the primary is a direct signed installer.

---

## ADR-026 — Install and update mechanism

**Date:** 2026-12-07
**Status:** **Accepted**

### Decision

* **Installers:** `electron-builder` with NSIS (Windows), DMG (macOS), AppImage and deb (Linux). Signing: OV certificate on Windows (~$150–300/yr; builds SmartScreen reputation over weeks); Developer ID + notarization on macOS (`hardenedRuntime: true`, `notarize: true`). The build fails if signing is skipped (`forceCodeSigning: true`).

* **Auto-update:** `electron-updater` with a `publish` provider pointing at GitHub Releases (or S3). The update manifest is signed. On Windows, the updater downloads `OllamaSetup.exe`-style silent installer and re-runs it. On macOS, notarization is required.

* **Versioning:** semantic versioning; every release is a git tag (`vX.Y.Z`) and a signed GitHub Release.

* **Coordinator upgrade path:** `git fetch --tags && git checkout vX.Y.Z && docker compose pull && docker compose up -d --wait`. Migrations run via `apply-migrations.py` before services start. Rollback is `git checkout <previous tag> && docker compose up -d`.

* **No** `:latest` tags in production.


### Consequences

- The Node auto-updates without user action.
- The Coordinator upgrades are reversible and auditable.
- Code-signing certificates are a release dependency. An OV cert is sufficient for launch; an EV cert is a later upgrade if SmartScreen warnings become a problem.

### Alternatives considered

- Docker-image-only updates for the Node — rejected. The Node is not a Docker deployment.
- `:latest` everywhere — rejected. No rollback target.

---

## ADR-027 — The `odoo-proxy` is retained; MCP is the long-tail connector

**Date:** 2026-12-07
**Status:** **Accepted**

### Context

There is a temptation to "retire `odoo-proxy` in favour of MCP" because MCP is the standard. The benchmarks do not support that for Odoo. The proxy exists because Odoo MCP is measurably slower for high-frequency calls[reference:16], and because the proxy enforces the model whitelist (BUG-001) and the Red/Yellow/Green mode.

### Decision

`odoo-proxy` is **not** retired. It remains the fast Odoo transport and the platform gateway (auth, mode, sessions, audit). MCP is used for SAP, Salesforce, and n8n, and as an optional path for Odoo. Both coexist; the Coordinator chooses the connector per tenant.

### Consequences

- The proxy's code is preserved and extended (`/json/2/` endpoint).
- The MCP gateway is added alongside it, not on top of it.
- The connector layer has two implementations for Odoo (proxy and MCP) and one for the long tail.

---

## ADR-028 — Tenant identity: NETTRADES owns the ID, connectors translate

**Date:** 2026-12-08
**Status:** **Accepted**

### Context

The `/invoke` API requires `company_id` (since #37), but `company_id` is `res.company.id` — an Odoo primary key. That is the wrong identity for a platform that does not require Odoo (ADR-011) and serves multiple external systems (ADR-021). Three problems:

1. **It is Odoo-local.** Two Coordinators with different Odoo databases cannot generate distinct IDs — both will happily use `1` for their own `res.company`.
2. **It collides across databases.** A customer's Odoo instance and a Coordinator's internal Odoo instance both number `res.company` from 1. The IDs are not globally unique, so they cannot identify a NETTRADES tenant.
3. **It cannot serve the Hub.** The Hub has no Odoo, so it has no `res.company.id` to reference. The GPU marketplace and federation need an identifier the Hub can issue and store.

ADR-011 demoted Odoo to a connector. ADR-020 moved platform entities to the Coordinator database. ADR-021 kept `odoo-proxy` for Odoo and MCP for SAP/Salesforce/n8n. ADR-027 retained `odoo-proxy` rather than retiring it. None of those decisions named *how* tenant identity works once Odoo is no longer the core. This ADR does.

### Decision

Three layers of identity:

**Layer 1 — NETTRADES tenant ID (`tenant_id`).** Opaque, platform-generated (UUIDv7 or ULID), stable, globally unique, and the only tenant identifier in the API. The Node local mode has no tenant ID at all — a standalone Node serves one user and has nothing to scope. When a Node joins a Coordinator, the Coordinator issues a scoped enrollment credential bound to its `tenant_id`.

**Layer 2 — Connector registry (Coordinator-owned).** For each external system the tenant uses, the Coordinator stores a private mapping:

| Connector | Mapping | Example |
|---|---|---|
| Customer Odoo | `tenant_id → res_company_id` | `tnt_01J...` → `3` |
| Hub | `tenant_id → hub_account_id` | `tnt_01J...` → `hub_01J...` |
| SAP / Salesforce (via MCP) | `tenant_id → external_id` | `tnt_01J...` → `SAP_ORG_0042` |

The mapping lives only in the connector record. It is never returned in an API response, never written to a request log, and never sent to a Node.

**Layer 3 — External systems keep their own IDs.** Odoo keeps `res.company.id`. The Hub keeps `hub_account_id`. SAP and Salesforce keep their own org identifiers. None of those identifiers is ever used as a NETTRADES identifier.

**Rule:** an identifier that originates outside NETTRADES never crosses the Coordinator's API boundary. It lives in the connector record, and the Coordinator translates on the way in and on the way out.

### Consequences

- **Coordinator is single-tenant.** It creates one `tenant_id` at install and owns identity, policy, node/cluster state, and audit for that tenant in its own PostgreSQL. Multi-tenancy is a Hub concern, not a Coordinator concern.
- **Customer Odoo is an optional connector.** The Coordinator stores `tenant_id → res_company_id` privately. Core inference, node enrollment, and failover are unaffected whether the connector is present, absent, or unreachable.
- **Hub has its own identity namespace.** `hub_account_id` is issued by the Hub, independent of any Coordinator's `tenant_id`. The federation handshake exchanges both and stores the mapping on both sides. The choice of Hub backing architecture (event-driven microservices vs. other) is a separate future ADR.
- **Migration from `company_id`.** Five steps, each its own change:
  1. Add a `tenants` table to the Coordinator PostgreSQL; backfill the current single tenant with a generated `tenant_id`; store `res_company_id` in a new `connector_odoo` table.
  2. `/invoke` accepts both `tenant_id` and `company_id`; `company_id` is deprecated but accepted.
  3. Move every Odoo read in `supervisor.py`, `rpc_scheduler.py`, and `app.py` behind the connector.
  4. Remove `company_id` from the API once no caller sends it and no internal `state.get("company_id", 1)` default remains.
  5. Add the Odoo connector as an opt-in configuration: customers supply URL, database, and credentials; the Coordinator stores the mapping privately. Core inference works with the connector absent.

### Alternatives considered

- **Keep `company_id` as the API identifier.** Rejected. Odoo-local, collision-prone, cannot serve the Hub. Would also tie every Coordinated tenant to an Odoo instance they may not have.
- **Generate a UUID per Odoo database.** Rejected. Still ties identity to an Odoo instance; a customer who changes Odoo installations gets a new identity.
- **Use the customer's email domain as the tenant ID.** Rejected. Not opaque (domain renames, acquisitions, sister companies), not stable across corporate changes, and leaks information to API consumers.
- **Let the Hub issue the `tenant_id` for every Coordinator.** Rejected. Makes the Hub the identity authority for on-premise Coordinators, which conflicts with the data-sovereignty premise in ADR-006. A Coordinator must be able to operate with no Hub account.

### See also

Supersedes nothing. Complements ADR-006 (three-tier topology), ADR-011 (Odoo is a connector), ADR-020 (platform entities live in the Coordinator), ADR-021 (connector transport), and ADR-027 (`odoo-proxy` retained).

Related issues: #17 (decouple control plane from Odoo), #24 (move node/cluster state out of Odoo), #37 (fail-closed `company_id`, temporary).

## ADR-029 — Transaction control at the connector boundary

**Date:** 2026-12-09
**Status:** **Accepted**

### Context

Odoo runs PostgreSQL at `REPEATABLE READ`. When two transactions touch the same
row, one is rolled back with `SerializationFailure`. Odoo's HTTP layer retries
the whole request internally up to five times, but **an external caller does not
see that retry**. A NETTRADES workflow that calls Odoo through `odoo-proxy` and
then receives a timeout has no way to know whether the write committed, was
rolled back and retried, or is still in flight. The result is three failure
classes: lost writes, duplicate writes, and lock-timeout noise reported as a
hard failure.

The same problem applies to every external system the Coordinator touches —
the Hub marketplace, a payment provider, SAP or Salesforce via MCP. There is no
distributed ACID transaction across those boundaries, and there cannot be one.

### Decision

Four mechanisms, applied uniformly at the connector boundary:

1. **Idempotency keys on every business write.** The Coordinator generates a
   `NETTRADES-Idempotency-Key` per logical operation and stores it in
   `nettrades_infra.nettrades_idempotency_keys`. The connector passes it to the
   external system. Odoo records it on the target model with a `UNIQUE`
   constraint; a repeated call returns the existing record instead of creating a
   second one. The retry limit is **three**; after three failures the operation
   is marked `failed` and surfaced to the human.

2. **Transactional outbox for external side effects.** The business write and
   the outbox row are committed in the **same database transaction**. A worker
   delivers the outbox row with bounded exponential backoff and an idempotent
   consumer. No external call is made while a database transaction is open.

3. **Saga log for multi-system workflows.** A workflow that touches Odoo **and**
   a payment provider **and** the Hub is a Saga. Each step has a defined
   compensation. On failure, compensations run in reverse order. The saga state
   is stored in `nettrades_infra.nettrades_saga_log`; a `TIMEOUT` escalates to a
   human review queue and **does not auto-release or auto-refund**.

4. **Advisory locks for scheduled and singleton work.** The outbox worker and
   any reconciliation job acquire `pg_try_advisory_lock` keyed on the job
   identity. A second worker skips rather than waits. The lock is session-level
   and is released explicitly, or the session ends.

### Consequences

- `nettrades_idempotency_keys` and `nettrades_saga_log` (already in
  `init-infra.sql` as DDL) gain runtime writers and tests.
- `odoo-proxy` sets a per-call `lock_timeout` and distinguishes
  `SerializationFailure` (retry with the same idempotency key) from
  `LockTimeout` (return **503 with `Retry-After`**, not 500).
- The fail-loud posture in `supervisor.py` is preserved: a blocked operation is
  not a failed operation, and the caller is told to retry.
- Three new CI tests are required before any Class 3 change to the connector
  boundary can merge:
  - inject a serialization failure and assert **one logical effect**;
  - inject a lock timeout and assert **503 + `Retry-After`**;
  - run the same idempotency key twice and assert **one row**.

### Alternatives considered

- **Hold the Odoo transaction open while calling the external system.** Rejected:
  the research is explicit that this turns a 10-second external call into a
  table lock held for 10 seconds, and the second transaction is rolled back.
- **Rely on Odoo's internal retry.** Rejected: the retry is invisible to the
  external caller, so the caller cannot distinguish a rolled-back write from a
  committed one.
- **Use a distributed transaction (2PC).** Rejected: no external system in the
  connector set supports it, and the coordinator overhead is worse than the
  problem.

### See also

Complements ADR-002 (operational state in `nettrades_infra`), ADR-020 (platform
entities in the Coordinator), and ADR-028 (tenant identity). The DDL for
`nettrades_idempotency_keys` and `nettrades_saga_log` exists; this ADR records
the runtime contract.

Related issues: #17 (decouple control plane), #24 (move node/cluster state),
#56 (licensing headers), #60 (Raft leader race).


## ADR-030 — Go for the Node daemon; Python for the Coordinator control plane

**Date:** 2026-12-12
**Status:** Accepted

### Context

The Node must run as a native OS service on Windows (10/11), macOS, and Linux (Ubuntu, Jetson). It must supervise `llama-server`, collect heterogeneous GPU telemetry, manage WireGuard tunnels, and expose a localhost API for the Launcher. The current `nettrades-netsvc` contains WSL port forwarding that is no longer needed for a native Node. The Coordinator must run LangGraph, agent orchestration, and connectors—which are Python-only.

### Decision

The Go/Python boundary is fixed:

- **Go (`nettrades-netsvc/`) — Node daemon.**
  - Process supervision of `llama-server` (`os/exec`, context cancellation).
  - GPU/VRAM telemetry (NVML for NVIDIA, `rocm-smi` for AMD, sysfs for Intel, IOKit for Apple).
  - WireGuard management (kernel `wgctrl` on Linux, userspace `wireguard-go` on Windows/macOS).
  - Localhost HTTP API for the Launcher.
  - OS service registration (systemd, Windows Service, launchd).
  - **Delete WSL port forwarding.** The native Node has no WSL/NAT dynamic IP problem.

- **Python (`src/core/`) — Coordinator control plane.**
  - LangGraph supervisor, failover routing, connectors (`odoo-proxy`, MCP), OpenBao, checkpointing, admin API.
  - Runs in containers (Docker/Podman) on Linux/Windows/macOS/Edge.

- **Electron (`launcher/`) — GUI.**
  - Model catalog, first-run wizard, embedded chat.
  - Spawns the Go daemon, not Python. Talks over `127.0.0.1` HTTP with a keychain token.

### What Go must not do
- Agent orchestration (LangGraph is Python).
- Connector logic (odoo-proxy, MCP, SAP/Salesforce/n8n).
- Admin console (nettrades-ui is browser-facing).
- Fine-tuning (torch, unsloth, axolotl).

### What Python must not do
- Node process supervision (`subprocess.Popen` cannot cleanly manage `llama-server`; Go's `os/exec` can).
- WireGuard tunnel management.
- Node's local API or GPU telemetry.

### Consequences
- The Node installer bundles the Go daemon and `llama-server`. No Docker, no WSL.
- The Coordinator continues to ship in containers with Python.
- `AGENT-DECISION-CLASSES.md` adds `nettrades-netsvc/**` to Class 3. A change to the Go daemon has the same blast radius as a Coordinator change.
- Build targets: `linux/amd64`, `linux/arm64` (Jetson), `darwin/arm64`, `windows/amd64`. Signed via `goreleaser`.