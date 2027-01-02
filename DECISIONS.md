# Architectural Decisions

This file records how NETTRADES is built and why. Each entry is an ADR
(Architecture Decision Record), adapted from Michael Nygard's format.

## How to read this file

- **Start with the index below.** It gives every decision's status and its
  current rule in one line, and says which later decision changed it.
- **Each ADR opens with "The rule in one line".** Read that first; the
  sections after it (Context, Decision, Consequences, Alternatives, Exit
  criterion) explain it.
- **A "Change proposed" note** under a rule is a change from a later review
  that the maintainer hasn't accepted yet. Until it is accepted, the ADR's
  own text holds. A **"Change accepted"** note has been accepted and
  overrides the text below it.
- **Status:**
  - **Accepted:** the decision holds. Change it only with a new ADR.
  - **Accepted — revised:** the text was updated; this version is
    authoritative.
  - **Proposed:** written and reviewed, waiting for the maintainer.
  - **Superseded by ADR-XXX:** history only; follow the newer ADR.
- **Implementation** says what was built on that date, and names the issues
  with the rest. The issues say what is open today. A decision holds whether
  or not it is built.
- **For agents:** an ADR outranks an issue or a code comment. If a task
  contradicts an ADR, stop and ask (see `AGENTS.md`).
- **Names:** HUB, Coordinator and NODE (ADR-031). File names such as
  `hub-manifest.json` and `spoke-agent.py` keep their old names until they
  are renamed in their own pull requests.

**The current product in six decisions:** ADR-006 (tiers), ADR-025 (the
NODE), ADR-031 (names), ADR-034 (identity), ADR-040 (federation) and ADR-041
(upgrades), with ADR-043 to ADR-048.

## Index

| ADR | Decision | Status | The rule in one line | Changed by |
|---|---|---|---|---|
| [ADR-001](#adr-001) | Business entities live in Odoo ORM; operational state lives in `nettrades_infra` | Superseded | Replaced by ADR-020. | ADR-020 |
| [ADR-002](#adr-002) | `nettrades_infra` is the operational system of record | Accepted | Operational state (NODEs, clusters, heartbeats, idempotency keys) lives in the `nettrades_infra` PostgreSQL database, never in Odoo. | — |
| [ADR-003](#adr-003) | LangGraph checkpoints are independent of the ERP | Accepted | Conversation checkpoints live in their own `checkpoints` database, so losing a NODE loses at most the turn in progress. | change accepted |
| [ADR-004](#adr-004) | The Enterprise Gateway is the single path to any business system | Superseded | Replaced by ADR-021. | ADR-021 |
| [ADR-005](#adr-005) | NETTRADES owns business entities; Odoo is a connector | Superseded | Replaced by ADR-020. | ADR-020 |
| [ADR-006](#adr-006) | HUB / Coordinator / NODE physical topology | Accepted | Three tiers: the HUB (no tenant business data), the Coordinator (one per network: governance and control) and the NODE (one per computer, works on its own). | — |
| [ADR-007](#adr-007) | Four inference tracks with session affinity and fail-loud failover | Accepted | Inference fails over between tracks, never silently to a different model, and the last step is to fail loudly. | ADR-045 |
| [ADR-008](#adr-008) | Health monitor in the LangGraph service, not Odoo cron | Accepted | The Coordinator's health monitor marks a NODE unhealthy after 3 failed checks or 30 s without a heartbeat, and healthy again after 2 good ones. | change accepted |
| [ADR-009](#adr-009) | WireGuard for all cross-network traffic | Accepted | Traffic between networks goes over WireGuard. | change accepted |
| [ADR-010](#adr-010) | Modules install in dependency order, one at a time | Accepted | Odoo modules install one at a time, in order; one failure fails the install. | ADR-043 |
| [ADR-011](#adr-011) | Odoo is a connector, not the platform core | Accepted | Odoo is a connector, not the platform core. | ADR-043 |
| [ADR-012](#adr-012) | Version-aware Odoo connector with protocol detection | Superseded | Replaced by ADR-021. | ADR-021 |
| [ADR-013](#adr-013) | Admin console in `nettrades-ui` with step-up auth and audit | Accepted | The admin console is part of `nettrades-ui`; destructive actions need step-up sign-in and are audited. | change accepted |
| [ADR-014](#adr-014) | Backup via restic, extended in place | Accepted | Backups use restic, to any restic repository, through `backup.sh` and `restore.sh`. | — |
| [ADR-015](#adr-015) | Secrets in encrypted `nettrades_infra`, not `.env` or `ir.config_parameter` | Superseded | Replaced by ADR-022. | ADR-022 |
| [ADR-016](#adr-016) | Source-Available (`SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0`) plus commercial license, with ethical override and mandatory CLA | Accepted | Source-available licence plus a commercial licence, conditioned on the ethical statement, with a CLA for contributors. `LICENSE.txt` is authoritative. | — |
| [ADR-017](#adr-017) | Stay on Odoo 19 through 2027; upgrade only after the dependency is removed | Superseded | Stay on Odoo 19 until the platform no longer depends on Odoo. | ADR-043 (superseded) |
| [ADR-018](#adr-018) | The Coordinator does not detect hardware locally | Accepted | The Coordinator learns hardware only from enrolled NODEs and the installer's manifest; it never detects hardware from inside a container. | — |
| [ADR-019](#adr-019) | Two detection implementations, one data shape | Accepted | Hardware detectors share one data shape. | ADR-047 |
| [ADR-020](#adr-020) | Platform entities live in the Coordinator, not Odoo | Accepted | Platform entities (NODE, cluster, session, person, agent run, secret reference) belong to the Coordinator database; Odoo is only referenced. | — |
| [ADR-021](#adr-021) | Connectors: `odoo-proxy` for Odoo, MCP for SAP/Salesforce | Accepted | Odoo through `odoo-proxy`, the fast path; SAP and Salesforce through MCP. | ADR-043 |
| [ADR-022](#adr-022) | Secrets: OS keychain on NODE, OpenBao on Coordinator | Accepted | Secrets: the OS keychain on the NODE, OpenBao on the Coordinator; `.env` holds bootstrap values only. | ADR-044 |
| [ADR-023](#adr-023) | Modules are signed child processes | Accepted | Optional capabilities are signed modules, each in its own process. | ADR-047 |
| [ADR-024](#adr-024) | Replica routing first, pipeline splitting second | Accepted | Distributed inference sends whole requests to NODE replicas first; splitting one model across computers is an advanced mode. | ADR-045 |
| [ADR-025](#adr-025) | NODE-first mass-market strategy | Accepted | The NODE is a signed desktop application: native installer, bundled engine, SQLite, no Docker, and it works without a Coordinator. It stays that easy. | change accepted |
| [ADR-026](#adr-026) | Install and update mechanism | Accepted | Signed installers and signed automatic updates for the NODE and Launcher. | ADR-041 (Coordinator upgrades) |
| [ADR-027](#adr-027) | The `odoo-proxy` is retained; MCP is the long-tail connector | Accepted | `odoo-proxy` stays as the fast Odoo path; MCP serves the long tail. | ADR-043 |
| [ADR-028](#adr-028) | Tenant identity: NETTRADES owns the ID, connectors translate | Accepted | NETTRADES issues the tenant ID and connectors map it to each system's IDs; one Coordinator is one tenant. | — |
| [ADR-029](#adr-029) | Transaction control at the connector boundary | Accepted | Writes to business systems use idempotency keys, a transactional outbox, sagas with compensation, and advisory locks. | — |
| [ADR-030](#adr-030) | Go for the NODE daemon; Python for the Coordinator control plane | Accepted | Go for the NODE daemon (processes, GPUs, WireGuard); Python for the Coordinator control plane. | ADR-047, change accepted |
| [ADR-031](#adr-031) | Names: HUB, Coordinator, NODE | Accepted | The names are HUB, Coordinator (one per network) and NODE. | change accepted |
| [ADR-032](#adr-032) | The platform contract: versioned public APIs, SDKs and a deprecation policy | Accepted | Public interfaces are versioned, with SDKs and a deprecation policy; everything else is internal. | ADR-044 |
| [ADR-033](#adr-033) | NODE engines, LM Studio parity, and where the NODE goes further | Accepted | The NODE picks an engine per machine, matches LM Studio, and goes further on security and management. | change accepted |
| [ADR-034](#adr-034) | Enterprise identity: Keycloak, brokered SSO, SCIM, roles and OAuth on the Coordinator | Accepted | Keycloak on the Coordinator, with the customer's identity provider brokered behind it; SCIM, roles and OAuth; NODEs enrol and sign their requests. | ADR-048, changes accepted |
| [ADR-035](#adr-035) | Release integrity, vulnerability handling and the Cyber Resilience Act | Accepted | Everything shipped is signed with keys that can't be exported; vulnerabilities are handled to the Cyber Resilience Act's timelines. | change accepted |
| [ADR-036](#adr-036) | Coordinator operations: install tiers, high availability, recovery and air-gap | Accepted | Coordinator install tiers (single host, high availability, Kubernetes), with tested recovery and air-gapped installs. | change accepted |
| [ADR-037](#adr-037) | The HUB and its marketplaces | Accepted | The HUB is a separate service with the marketplaces; it never holds money, and work reaches it only within its data class. | change accepted |
| [ADR-038](#adr-038) | Compliance, audit and data governance | Accepted | One audit log, data governance and AI governance on the Coordinator; product telemetry is opt-in. | — |
| [ADR-039](#adr-039) | Focus: the core path, the expert loop, and what is parked | Accepted | Work on the core path and the expert loop first; the loop runs on the organisation's own computing in every operational mode; other features are parked. | revised 2026-12-18 |
| [ADR-040](#adr-040) | Federation: one Coordinator per network, peering within an organisation, the HUB as optional broker | Accepted | Coordinators stay autonomous and federate within an organisation, by direct peering or through a broker: the organisation's own, or the HUB if it chooses. | change accepted |
| [ADR-041](#adr-041) | Upgrades are automatic and need no data migration work: NODE, Coordinator and HUB | Accepted | Updates are automatic on every tier, under the organisation's control, and can be undone; nobody does data migration work. | change accepted |
| [ADR-042](#adr-042) | Agent Studio: assistants and skills | Accepted | People build assistants from instructions, a model, tools, knowledge and skills without code; each is versioned, tested before release, scoped to a workspace, and runs as its own agent principal under the autonomy kernel. | — |
| [ADR-043](#adr-043) | Odoo exit: the platform's core leaves Odoo; Odoo is reached through the Connector Gateway | Accepted | The platform's core leaves Odoo; Odoo is one connected business system, reached through the Connector Gateway. | decisions 8–11 amended 2026-12-23 |
| [ADR-044](#adr-044) | Application access: keys, workspaces and MCP | Accepted | A NETTRADES key (scoped, hashed, revocable `ntk_`) replaces a Claude or ChatGPT key: the same OpenAI and Anthropic API shapes, served by the organisation's own GPUs and CPUs; workspaces divide a tenant; MCP both ways. | change accepted |
| [ADR-045](#adr-045) | Inference providers, model identity and placement | Accepted | Everything that serves inference is a registered provider. The operational mode (100% Sovereign AI, Hybrid Mode, Cloud), set only by the administrator, is a hard sovereignty limit; within it, the administrator's preferences for cost, quality and speed choose the provider. | — |
| [ADR-046](#adr-046) | NODE host safety and idle capacity | Accepted | A NODE keeps safety limits always on, and lends more capacity when nobody uses the computer, without recording anyone's activity. | — |
| [ADR-047](#adr-047) | One NODE daemon for every NODE role | Accepted | One Go NODE daemon runs every NODE role; `spoke-agent.py` is retired. | — |
| [ADR-048](#adr-048) | NODE fleet: discovery, enrolment at scale, shared computers and the model cache | Accepted | NODEs find their Coordinator, appear in the dashboard, enrol by code or fleet token, share one model store, and download models from the Coordinator's cache. | — |
| [ADR-049](#adr-049) | The autonomy kernel: agent identity, policy, approvals, budgets, events and the kill switch | Accepted | Every agent action is taken by an agent principal, allowed by a versioned Cedar policy before it runs, held for approval above its limits, paid from a budget, recorded with its reasons, and stoppable by a kill switch. | — |
| [ADR-050](#adr-050) | The NODE's agent runtime: one tool loop in the Go daemon | Accepted | On a NODE, the agent loop (plan, call a tool, observe, repeat) runs in the signed Go daemon, with the same tool contract and the same approval rules as the Coordinator; the Launcher only shows the conversation and asks the person. | — |
| [ADR-051](#adr-051) | The agent marketplace | Accepted | An agent is shared or sold as a signed package of text and scripts, runs only on the buyer's own NETTRADES, and gets no more than the buyer's administrator approved. | Builds on ADR-037, 042, 049 |
| [ADR-052](#adr-052) | What the platform must always be | Accepted | Secure and private first; then data-safe, honest when it fails, easy to use, scalable, and easy to deploy, update and maintain. Every change is measured against this. | — |
| [ADR-053](#adr-053) | Growing without installing again, and where own code lives | Accepted | An installation grows from one computer to many sites by adding, never by installing again; an organisation's own code runs beside the platform, never in it. | Builds on ADR-023, 032, 036, 040, 041, 044 |

## Glossary

| Term | Meaning |
|---|---|
| **HUB** | nettrades.ai or a data centre running the accounts and marketplaces, and an optional broker between Coordinators. Holds no tenant business data (ADR-006, ADR-037). |
| **Coordinator** | The control plane for one network: identity, keys, policy, routing, audit. Formerly "hub" or "Sub Hub" (ADR-031). |
| **NODE** | One computer running the NODE daemon. It works on its own, or enrolled with one Coordinator. Formerly "spoke" (ADR-031). |
| **GPU worker** | A NODE role that lends its GPUs to a model split across computers (`rpc-server`, ADR-024, ADR-047). |
| **Network** | A routing and trust domain within 50 ms; not a subnet or VLAN. One Coordinator per network (ADR-031). |
| **Tenant** | The customer that owns a Coordinator's data. One Coordinator is one tenant (ADR-028). |
| **Organisation** | A group of Coordinators of one customer that federate (ADR-040). |
| **Workspace** | A group inside a tenant, such as a department, with its own members, models, quotas and data (ADR-044). |
| **Provider** | Anything that serves inference: NODE replicas, a GPU-worker cluster, a data-centre engine, a federated peer, the marketplace or an external API (ADR-045). |
| **Model identity** | Family and version, weights checksum and quantisation class. Two identities are the same model only if declared equivalent (ADR-045). |
| **Assistant** | A reusable definition built in Agent Studio: instructions, a model, tools, knowledge and skills, versioned and scoped to a workspace (ADR-042). |
| **Agent principal** | The identity an assistant or automation acts as: its own roles, limits, budget and owner, never a person's credentials (ADR-049). |
| **Engagement** | A piece of work an organisation offers to a person, inside the organisation or, through the HUB, outside it. Formerly the Odoo `nettrades.project` record; not the same as a project in a workspace (ADR-043 decision 10). |
| **Data class** | How far data may travel, from the NODE to the marketplace (ADR-037, ADR-038). |
| **Allowed jurisdictions** | Where an organisation's data may be processed outside its own computing, set in its policy: countries, or groups such as the EU/EEA. A hard limit for federation peers, the marketplace and external APIs; preferences never widen it (ADR-040, ADR-037, ADR-045). |
| **Required standard** | A standard a marketplace site must be certified to for a request, such as an ISO standard, a national sovereign-cloud standard or a security standard. Chosen for confidential work from a catalogue NETTRADES keeps, within the organisation's policy; NETTRADES verifies each site's certifications (ADR-037). |
| **Operational mode** | 🔴 100% Sovereign AI (all requests to local GPUs; external APIs disabled), 🟡 Hybrid Mode (local first; GPU marketplace when local capacity is exceeded) or 🟢 Cloud (local GPUs, then the GPU marketplace, then external APIs). A hard limit set only by the administrator; nothing else can loosen it. New installations start in 100% Sovereign AI, and so does a Coordinator that can't read its mode. An enrolled NODE follows its Coordinator's mode; settings on the computer can only be stricter (ADR-045). Older text calls the three buttons Red, Yellow and Green. |
| **Own computing** | Everything the organisation runs itself: its NODEs and GPU workers, its data-centre engines and its connected Coordinators. A request stays within it when it goes to a loopback or private address, a Coordinator service, or a server the administrator registers or lists as its own. Everything else, including the nettrades.ai HUB, is outside (ADR-045). |
| **Connector** | An adapter to one external business system, hosted by the Connector Gateway (ADR-029, ADR-043). |

---

## Strategic context — why the platform is being decoupled from Odoo

The platform started as an Odoo-centric sovereign AI stack. That was the wrong long-term shape, for three reasons:

1. **Odoo's release cadence is incompatible with a mass-market product.** Odoo ships a major version every year. Every major version breaks custom modules. If NETTRADES' core lived in Odoo, every customer would need an Odoo migration every year. With millions of NODE installs, that migration burden is unmanageable.

2. **Odoo 20 moved AI behind IAP credits and the Custom/Enterprise plan.** On-premise customers no longer get "bring your own key" through Settings; external AI goes through MCP, and the commercial framing is IAP-first. Building the platform "inside Odoo" would make Odoo's AI monetisation NETTRADES' AI monetisation.

3. **The product differentiators are not in the ERP layer.** Sovereign inference on the customer's own GPUs, fail-loud failover across heterogeneous hardware, and multi-ERP orchestration (Odoo, Salesforce, SAP in the same tenant) do not require Odoo to be the core.

**The product strategy is therefore: NODE first, Coordinator second, Odoo third.**
- **NODE** is a standalone desktop application that installs like LM Studio: signed installer, auto-update, no Docker, no WSL, no repo clone, SQLite + OS keychain, bundled inference binary.
- **Coordinator** is the governance/control plane for a team or network. It can run on the same computer as a NODE. It needs PostgreSQL and its identity service (ADR-034), not Odoo. A single user runs a NODE on its own (ADR-025).
- **Odoo** is an optional connector. `odoo-proxy` remains the low-latency transport for Odoo; MCP is the standard connector for SAP and Salesforce.

Everything below is consistent with that strategy. ADRs that are not have been marked superseded.

---

<a id="adr-001"></a>
## ADR-001 — Business entities live in Odoo ORM; operational state lives in `nettrades_infra`

**Date:** 2026-08
**Revised:** 2026-09-17, 2026-11-05
**Status:** **Superseded by ADR-020**

> **The rule in one line:** Replaced by ADR-020.

This ADR described the Odoo-centric split. ADR-020 replaces it: platform entities (node, cluster, session, person, agent_run, secret_reference) live in the Coordinator database, and Odoo is referenced through `external_refs`. Do not implement ADR-001.

---

<a id="adr-002"></a>
## ADR-002 — `nettrades_infra` is the operational system of record

**Date:** 2026-09-17
**Revised:** 2026-11-05, 2026-12-07
**Status:** **Accepted — revised (2026-12-07)**

> **The rule in one line:** Operational state (NODEs, clusters, heartbeats, idempotency keys) lives in the `nettrades_infra` PostgreSQL database, never in Odoo.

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

**Revision note (2026-12-07):** `nettrades_secrets` and `nettrades_secrets_audit` are **removed from this table list**. Secrets now live in OpenBao on the Coordinator and in the OS keychain on the NODE (ADR-022). If envelope-encrypted secret references are needed in `nettrades_infra`, they get a new table (`nettrades_secret_reference`) with a `key_id` column, and that change requires its own ADR.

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

<a id="adr-003"></a>
## ADR-003 — LangGraph checkpoints are independent of the ERP

**Date:** 2026-09-17
**Status:** **Accepted**

> **The rule in one line:** Conversation checkpoints live in their own `checkpoints` database, so losing a NODE loses at most the turn in progress.
>
> **Change accepted (2026-12-26, #622):** The checkpoints of agents have no time limit of their own. The organisation's rules for conversations with agents count for them, and until an administrator chooses a rule nothing is deleted. What a person's question leaves is removed when it is answered, because the conversation has the text.

### Context

LangGraph persists agent execution state (message history, graph decisions, tool results) to support resumption after failures.

### Decision

Checkpoints live in their own PostgreSQL database (`checkpoints`), managed by `AsyncPostgresSaver`. Tables: `checkpoints`, `checkpoint_writes`, `checkpoint_blobs`. The checkpointer is instantiated against `checkpoints`, not `odoo`.

### Consequences

- A NODE failure loses only the in-flight generation. The full conversation transcript survives.
- Checkpoints have their own retention policy (default 90 days).
- Tenants are isolated by `thread_id` namespacing (e.g. `f"{tenant_id}:{user_thread_id}"`).
- An ERP swap does not require migrating checkpoint data.

### Alternatives considered

- Store checkpoints in Odoo tables — rejected. Checkpoints are the agent's own memory, not business entities.
- Store checkpoints in memory — rejected. A process restart loses all conversation state.

---

<a id="adr-004"></a>
## ADR-004 — The Enterprise Gateway is the single path to any business system

**Date:** 2026-09-17
**Status:** **Superseded by ADR-021**

> **The rule in one line:** Replaced by ADR-021.

ADR-004 described a `ConnectorRegistry` that resolves connector classes per tenant. ADR-021 replaces that with MCP server manifests and a platform gateway. The gateway's role (auth, mode, sessions, audit) survives; the `ConnectorRegistry` does not. Do not implement ADR-004's registry.

---

<a id="adr-005"></a>
## ADR-005 — NETTRADES owns business entities; Odoo is a connector

**Date:** 2026-09-17
**Status:** **Superseded by ADR-020**

> **The rule in one line:** Replaced by ADR-020.

ADR-005 introduced `nettrades_core` as the source of truth. ADR-020 names the Coordinator database as the owner of platform entities and keeps Odoo as an external reference. The intent is the same; the vocabulary and the ownership boundary are now in ADR-020. Do not create a parallel `nettrades_core` database.

---

<a id="adr-006"></a>
## ADR-006 — HUB / Coordinator / NODE physical topology

**Date:** 2026-08
**Revised:** 2026-12-07
**Status:** **Accepted — revised (2026-12-07)**

> **The rule in one line:** Three tiers: the HUB (no tenant business data), the Coordinator (one per network: governance and control) and the NODE (one per computer, works on its own).

### Context

The platform serves multiple tenants across multiple physical sites. Centralising everything loses data sovereignty; distributing everything loses manageability.

### Decision

Three-tier topology, mapped to the current vocabulary:

- **Hub** (`nettrades.ai`): cross-tenant federation, marketplace, central management. Holds no tenant business data.
- **Coordinator** (one per network; an organisation may run several, which can federate, ADR-040): governance (identity, keys, budgets, audit, tenancy) + control (node registry, model-aware routing, failover policy). Runs on any NODE. **Odoo is an optional connector, not a defining component.**
- **NODE** (per computer): the standalone desktop agent. SQLite + OS keychain. Bundled inference binary. No Docker, no WSL, no repo clone. ~200 MB RAM when idle.

### Consequences

- Client data stays on client hardware for on-prem workloads.
- The Hub can serve tenants who want cloud deployment.
- NODEs contribute compute without operational complexity.
- A Coordinator without Odoo is a valid, supported configuration.

### Alternatives considered

- Single-tier (everything on the Hub) — rejected. Loses data sovereignty.
- Two-tier (Hub + NODE, no Coordinator) — rejected. Loses local policy and local admin.
- Coordinator that requires Odoo — rejected. Contradicts the NODE-first strategy and ADR-020.

---

<a id="adr-007"></a>
## ADR-007 — Four inference tracks with session affinity and fail-loud failover

**Date:** 2026-09-18
**Status:** **Accepted**

> **The rule in one line:** Inference fails over between tracks, never silently to a different model, and the last step is to fail loudly.
>
> **Change accepted (2026-12-18, with ADR-045):** Revised by ADR-045: providers, model identity and placement by policy. Affinity is per turn. The failover tiers below become the default policy; tier 6 stays terminal. The operational mode limits the tiers: tier 4 (the marketplace) needs Hybrid Mode or Cloud, and tier 5 (a remote API) needs Cloud; a cluster's fallback settings can only narrow this (ADR-045 decision 8).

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
- A NODE power-off loses the in-flight turn, but the conversation transcript survives via the checkpointer.
- `ClusterRecovering` is not counted by the circuit breaker (see `invoke.py` and `supervisor.py`).

### Alternatives considered

- Round-robin across tracks — rejected. Breaks KV cache locality.
- Automatic failover mid-turn — rejected. The partial generation cannot be transferred.
- Silent downgrade to local llama.cpp — rejected. Produces visibly worse answers mid-conversation.

---

<a id="adr-008"></a>
## ADR-008 — Health monitor in the LangGraph service, not Odoo cron

**Date:** 2026-09-18
**Status:** **Accepted**

> **The rule in one line:** The Coordinator's health monitor marks a NODE unhealthy after 3 failed checks or 30 s without a heartbeat, and healthy again after 2 good ones.
>
> **Change accepted (2026-12-18):** NODEs are judged by their signed heartbeats (ADR-034 decision 9). The pull probe applies only to services the Coordinator runs itself, because the NODE API is loopback-only (ADR-022, ADR-033).

### Decision

The monitor runs as an asyncio task inside the LangGraph service (`src/core/node_health.py`). Two signals:

- **Push heartbeat** — the NODE POSTs every 10 seconds to `POST /nodes/heartbeat`.
- **Pull probe** — the monitor HTTP-GETs each NODE's `/health` every 10 seconds.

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

<a id="adr-009"></a>
## ADR-009 — WireGuard for all cross-network traffic

**Date:** 2026-08
**Status:** **Accepted**

> **The rule in one line:** Traffic between networks goes over WireGuard.
>
> **Change accepted (2026-12-18):** Address ranges are configurable, with a /16 or an IPv6 ULA prefix by default (a /24 holds 253 peers, too few for a large site). On a local network, GPU workers may run without WireGuard, behind a firewall rule that admits only the Coordinator; WireGuard is required whenever the Coordinator is reached over the internet. A NODE's tunnel routes only its Coordinator's overlay network and uses only a DNS server on that network, unless the person at the computer chooses a full tunnel in the Launcher. A configuration received from a Coordinator can't turn a full tunnel on.

### Decision

WireGuard, configured in three physically separate networks:

- **Admin VPN**: `10.10.10.0/24` (operator SSH access)
- **Internal RPC**: `10.100.0.0/24` (RPC master ↔ NODE)
- **Control plane**: `10.200.0.0/24` (heartbeat, admin API)

NODE private keys are generated on the NODE and never leave. Registration is token-authenticated. Peer revocation on node failure is a single API call.

The Windows service implements the tunnel via the official `tunnel.dll` embeddable service (`WireGuardTunnel$NETTRADES`).

### Consequences

- Secure communication across untrusted networks.
- Peer management is scriptable from the Coordinator or the admin console.
- The `nettrades_wireguard` Odoo module is optional; the `wireguard-manager.sh` script is the source of truth on the Coordinator.

### Alternatives considered

- SSH tunnels — rejected. Not mesh.
- Tailscale / ZeroTier — rejected. External coordination server conflicts with the sovereign requirement.

---

<a id="adr-010"></a>
## ADR-010 — Modules install in dependency order, one at a time

**Date:** 2026-09-17
**Revised:** 2026-11-05
**Status:** **Accepted — revised (2026-11-05)**

> **The rule in one line:** Odoo modules install one at a time, in order; one failure fails the install.
>
> **Change accepted (2026-12-18, with ADR-043):** With ADR-043 the Odoo modules leave the repository, and this ADR applies only to the archive.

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

<a id="adr-011"></a>
## ADR-011 — Odoo is a connector, not the platform core

**Date:** 2026-11-05
**Status:** **Accepted**

> **The rule in one line:** Odoo is a connector, not the platform core.
>
> **Change accepted (2026-12-18, with ADR-043):** ADR-043 completes this decision: the core is rebuilt in the platform, and Odoo is reached through the Connector Gateway.

### Context

Odoo 20 introduced AI features that run through Odoo's IAP servers (`iap.odoo.com`) on a metered credit model, even for on-premise customers. The "bring your own key" escape hatch that Odoo 19 offered was removed. Odoo 20's AI features require IAP credits, and MCP support is tied to the Custom/Enterprise plan.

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

<a id="adr-012"></a>
## ADR-012 — Version-aware Odoo connector with protocol detection

**Date:** 2026-11-05
**Status:** **Superseded by ADR-021**

> **The rule in one line:** Replaced by ADR-021.

ADR-012 placed version detection in `OdooConnector` inside the proxy. ADR-021 moves version negotiation into the Odoo MCP server. The `odoo-proxy` keeps the fast JSON-2 transport; it does not own protocol detection. Do not duplicate the detection logic in both places.

---

<a id="adr-013"></a>
## ADR-013 — Admin console in `nettrades-ui` with step-up auth and audit

**Date:** 2026-11-05
**Status:** **Accepted (implementation partially complete)**

> **The rule in one line:** The admin console is part of `nettrades-ui`; destructive actions need step-up sign-in and are audited.
>
> **Change accepted (2026-12-18):** Administrator rights come from ADR-034's roles, not an Odoo group.

### Decision

The admin console is an `/admin` router in `nettrades-ui`, not a separate container. It:

- requires `session['user']` and membership of `nettrades_gpu_admin.group_gpu_administrator`
- reuses the Electron Launcher's Backup tab HTML/JS; `window.api.*` is replaced by `fetch('/admin/api/*')`
- requires step-up re-authentication for destructive actions: restore, module install, container removal. Container restart does not require it.
- writes exactly one row per action to `nettrades_infra.nettrades_admin_audit`
- uses secure session cookies (`HttpOnly`, `Secure`, `SameSite=Strict`)
- enforces CSRF protection on all state-changing endpoints
- is gated by `ADMIN_WEB_ENABLED` in `.env` (default `true` on Coordinators, `false` on NODEs)

### Consequences

- One authentication system, one audit trail, no duplicated auth.
- A compromised browser session cannot perform a destructive action without the second factor.
- The Electron Launcher and the web admin share the same backend.

### Alternatives considered

- Separate `web-launcher` container — rejected. Duplicated auth, wrong OAuth endpoints, missing CSRF.
- Reuse the Odoo web UI for admin — rejected. Odoo's UI is ERP-shaped.

---

<a id="adr-014"></a>
## ADR-014 — Backup via restic, extended in place

**Date:** 2026-11-05
**Status:** **Accepted (implementation complete, destination not yet configured)**

> **The rule in one line:** Backups use restic, to any restic repository, through `backup.sh` and `restore.sh`.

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

<a id="adr-015"></a>
## ADR-015 — Secrets in encrypted `nettrades_infra`, not `.env` or `ir.config_parameter`

**Date:** 2026-11-05
**Status:** **Superseded by ADR-022**

> **The rule in one line:** Replaced by ADR-022.

ADR-015 described AES-256-GCM encryption of secrets in `nettrades_infra`. ADR-022 replaces that with OpenBao (Coordinator) and OS keychain (NODE). The `nettrades_secrets` tables are removed from `init-infra.sql` as part of ADR-022.

---

<a id="adr-016"></a>
## ADR-016 — Source-Available (`SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0`) plus commercial license, with ethical override and mandatory CLA

**Date:** 2026-11-05
**Revised:** 2026-12-26
**Status:** **Accepted — revised (2026-12-26)**

> **The rule in one line:** Source-available licence plus a commercial licence, conditioned on the ethical statement, with a CLA for contributors. `LICENSE.txt` is authoritative.

### Decision

- **Master License (`LICENSE.txt`):** All original code is licensed under **NETTRADES Source-Available License 1.0**, strictly conditioned upon continuous compliance with `ETHICAL-STATEMENT.md` and prohibiting unauthorized AI model scraping/training.
- **Free Additional Use Grant:** Production use is permitted free of charge for:
  - Households, independent developers, and small businesses operating up to **1 Coordinator and 25 Nodes/Computers**, with less than $1M (£800k) annual revenue and less than $2M (£1.6M) external funding. They may build and host their own end-user apps, agents and websites with it, but not resell GPU or inference capacity.
  - Accredited schools, colleges, universities, registered charities, non-profit research institutes, and public/non-profit hospitals (including NHS bodies) at **unlimited scale**.
  - Independent developers building and packaging AI agents for the official NETTRADES Marketplace.
- **Commercial License (`COMMERCIAL-LICENSE.md`):** Everybody above a limit of the free grant requires a paid licence from **NETTRADES LIMITED**. It has two tiers:
  - **Growth, $199/month:** a flat fee for **1 Coordinator and up to 100 Nodes/Computers**, for organisations above a limit of the free grant (26 or more Nodes/Computers, annual revenue of $1M or more, or external funding of $2M or more) that have less than **$25M (£20M) annual revenue** and less than **$25M (£20M) external funding**. A **second Coordinator** is included when it only keeps a public website apart from confidential work, isn't connected to the first and shares no data, keys or jobs with it. ADR-053 advises this, and the safer set-up shouldn't need the Enterprise tier. The free grant stays at one Coordinator. The limit of 100 Nodes/Computers is for both together. Coordinators that are connected to each other (ADR-040), and more than these two, are Enterprise.
  - **Enterprise:** a Commercial EULA with its own terms, for **101 or more Nodes/Computers**, for **more Coordinators than Growth includes**, from **$25M annual revenue or $25M external funding**, and at any size for **hosted solutions** that offer NETTRADES to others, such as public AI websites, SaaS and hosting providers. Coordinators of one organisation that federate (ADR-040) are several Coordinators.
  - **Counting:** revenue is the gross revenue of the last completed financial year, funding is all external equity funding so far; both include affiliates, and the organisation declares them itself once a year. An organisation that exceeds a limit on Nodes/Computers, revenue or funding has 90 days to move to the next tier.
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

<a id="adr-017"></a>
## ADR-017 — Stay on Odoo 19 through 2027; upgrade only after the dependency is removed

**Date:** 2026-11-05
**Status:** **Superseded by ADR-043**

> **The rule in one line:** Stay on Odoo 19 until the platform no longer depends on Odoo.
>
> **Change accepted (2026-12-18, with ADR-043):** Superseded by ADR-043: NETTRADES depends on no Odoo version, and the connector supports the versions customers run.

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

<a id="adr-018"></a>
## ADR-018 — The Coordinator does not detect hardware locally

**Date:** 2026-11-16
**Status:** **Accepted**

> **The rule in one line:** The Coordinator learns hardware only from enrolled NODEs and the installer's manifest; it never detects hardware from inside a container.

### Context

`src/core/hardware_detection.py` was written to detect hardware from inside the LangGraph container. Containers do not have `/sys/class/drm` access, do not have `nvidia-smi` bind-mounted, and do not have the vendor tooling. Every detection call returned zero GPUs.

### Decision

The Coordinator has exactly two sources of hardware truth:

1. **Coordinator records** — `nettrades_rpc_node` rows for every registered NODE.
2. **Coordinator manifest** — `deploy/docker/hub-manifest.json`, generated by `scripts/lib/detect.py` on the host during `phase-deploy.sh`, mounted read-only into `langgraph-server` at `/app/hub-manifest.json`.

`supervisor.py` reads only from the health monitor. It never calls a local detector.

### Consequences

- The Coordinator can only route to hardware that is either registered as a NODE or written into the manifest. Unregistered hardware is unreachable. This is the correct security posture.
- `hardware_detection.py` is gone.

### Alternatives considered

- Bind-mount `/sys/class/drm` and `/dev/nvidia*` into the LangGraph container — rejected. Gives the AI orchestration service privileged host access.
- Run detection in a sidecar — rejected as over-engineering.

---

<a id="adr-019"></a>
## ADR-019 — Two detection implementations, one data shape

**Date:** 2026-11-16
**Status:** **Accepted (consolidation into a shared package is a future ADR)**

> **The rule in one line:** Hardware detectors share one data shape.
>
> **Change accepted (2026-12-18, with ADR-047):** Amended by ADR-047: the NODE daemon's detector (`internal/gpu`) is the runtime source of truth; `spoke-agent.py` is retired, and `scripts/lib/detect.py` stays for installer-time manifests with the shared schema.

### Decision

Keep two implementations:

- `scripts/lib/detect.py` + `scripts/vendor/*` — installer-time. Runs on the host. Writes the Coordinator manifest (`hub-manifest.json`).
- `scripts/spoke-agent.py::detect_gpus()` — runtime. Runs on the NODE. Assigns per-GPU `rpc_port`, computes `HSA_OVERRIDE_GFX_VERSION`, has the Windows WMI fallback and the Apple Metal path.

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

<a id="adr-020"></a>
## ADR-020 — Platform entities live in the Coordinator, not Odoo

**Date:** 2026-11-16
**Status:** **Accepted (supersedes ADR-001 and ADR-005)**

> **The rule in one line:** Platform entities (NODE, cluster, session, person, agent run, secret reference) belong to the Coordinator database; Odoo is only referenced.

### Decision

`node`, `cluster`, `session`, `person`, `agent_run`, and `secret_reference` are owned by the Coordinator database. Odoo is referenced through `external_refs` (a JSON column holding `{system: "odoo", model: "res.partner", id: 42}`). No `nettrades_*` Odoo model is the system of record for an operational entity.

### Exit criterion

Stop Odoo. Demo claims 2 (distributed RPC) and 4 (fail-loud failover) still pass.

---

<a id="adr-021"></a>
## ADR-021 — Connectors: `odoo-proxy` for Odoo, MCP for SAP/Salesforce

**Date:** 2026-11-05
**Revised:** 2026-12-07
**Status:** **Accepted — revised (2026-12-07, supersedes ADR-004 and ADR-012)**

> **The rule in one line:** Odoo through `odoo-proxy`, the fast path; SAP and Salesforce through MCP.
>
> **Change accepted (2026-12-18, with ADR-043):** Amended by ADR-043: `odoo-proxy` becomes the `connector-gateway` in `nettrades-connectors/`; the Odoo adapter keeps the fast direct path, and MCP serves the long tail.

### Context

The earlier wording said "Connectors are MCP servers" and "AbstractConnector is retired." That was too absolute. Odoo 19 MCP benchmarks show `search_records` at **9.9 ms p50** and `read_record` at **9.0 ms p50** for simple calls. In a multi-turn agent that makes 15–20 tool calls per turn, the per-call protocol overhead accumulates. The `odoo-proxy` exists because a pooled JSON-2 client avoids that overhead.

At the same time, SAP and Salesforce do not have an optimized proxy. MCP is the right standard for them.

### Decision

- **Odoo** uses `odoo-proxy` as the **low-latency transport** for high-frequency calls. The proxy remains the platform gateway (auth, mode, sessions, audit) and gains a `/json/2/{model}/{method}` endpoint for Odoo 19+.
- **SAP and Salesforce** use **MCP servers**.
- The **Odoo MCP server** is available as an optional path for customers who want a single protocol. It contains the version negotiation that ADR-012 placed in the proxy.
- `AbstractConnector` and the `ConnectorRegistry` are retired. The proxy's `ConnectorRegistry` is replaced by MCP server manifests for non-Odoo systems; the Odoo path does not go through the registry.

### Exit criterion

An Odoo 19 and Odoo 20 MCP conformance suite passes. Upgrading Odoo requires only a container tag change on the Odoo connector; the proxy remains compatible.

### Alternatives considered

- MCP-only for all systems — rejected. Slower for high-frequency Odoo calls and would have required rewriting the proxy's fast path.
- `odoo-proxy`-only for all systems — rejected. Would require building and maintaining a proxy for every ERP.

---

<a id="adr-022"></a>
## ADR-022 — Secrets: OS keychain on NODE, OpenBao on Coordinator

**Date:** 2026-11-05
**Revised:** 2026-12-07
**Status:** **Accepted — revised (2026-12-07, supersedes ADR-015)**

> **The rule in one line:** Secrets: the OS keychain on the NODE, OpenBao on the Coordinator; `.env` holds bootstrap values only.
>
> **Change accepted (2026-12-18, with ADR-044):** `LANGGRAPH_API_KEY` and `PROXY_API_KEY` are replaced by service identities and application keys (ADR-044). `.env` keeps only the database password and the OpenBao bootstrap.

### Decision

- **NODE:** secrets in the OS keychain (Windows DPAPI, macOS Keychain, Linux Secret Service). State in SQLite.
- **Coordinator:** OpenBao (MPL-2.0), not HashiCorp Vault (BUSL-1.1, IBM-owned). Master key outside the data database. Envelope encryption with a `key_id` column for rotation.
- **`.env` on the Coordinator** holds bootstrap values only: `POSTGRES_PASSWORD`, `NETTRADES_SECRETS_KEY`, `LANGGRAPH_API_KEY`, `PROXY_API_KEY`.
- `_sync_to_env` is deleted. Plaintext secrets are never written back to `.env`.
- The NODE's local API requires a token generated on first run and shown once in the UI (Jupyter/Ollama pattern).

**Threat-model note (2026-12-07):** The OpenBao unseal key and the recovery token both live in `secrets/unseal/` (0700, 0600) and are mounted only into the sidecar. This is strictly stronger than OpenBao 2.5.0 (where the unseal key alone could mint root), but an attacker who reads the directory gets both files. For a single-operator Coordinator this is acceptable. For enterprise, split the recovery token into a separate mount (`secrets/recovery/`) or use Shamir shares. Document the chosen model in the deployment runbook.

### Exit criterion

A database dump alone does not reveal secrets; the UI never sees a file path to a secret.

---

<a id="adr-023"></a>
## ADR-023 — Modules are signed child processes

**Date:** 2026-11-16
**Status:** **Accepted**

> **The rule in one line:** Optional capabilities are signed modules, each in its own process.
>
> **Change accepted (2026-12-18, with ADR-047):** Amended by ADR-047: the NODE daemon supervises modules; the Launcher shows and configures them.
>
> **Change accepted (2027-01-02, #977):** Agent Studio isn't a module with a program of its own. It is part of the Coordinator (ADR-042).

### Decision

Optional capabilities (Odoo MCP, for example) are separate signed binaries with a manifest (name, version, signature, port: 0, scopes, healthcheck). The Launcher supervises them. Each module has its own process, its own `127.0.0.1` port, and its own secrets namespace. No in-process plugins, no shared `.env`, no shared `docker.sock`.

**Signature verification (2026-12-07):** The Launcher pins the public key that signs the module manifest. Revocation is a `revoked_modules` list in the Launcher's signed config. A module whose signature is valid but whose binary is older than the manifest is rejected. These three rules are required for "signed" to mean anything.

### Exit criterion

A module can be installed, updated, and removed without restarting the NODE or affecting other modules.

---

<a id="adr-024"></a>
## ADR-024 — Replica routing first, pipeline splitting second

**Date:** 2026-11-16
**Status:** **Accepted**

> **The rule in one line:** Distributed inference sends whole requests to NODE replicas first; splitting one model across computers is an advanced mode.
>
> **Change accepted (2026-12-18, with ADR-045):** Revised by ADR-045: data-centre engines such as NVIDIA Dynamo are registered providers behind an authenticating gateway.

### Decision

The default distributed mode is replica routing (many NODEs each serving a model, model-aware router balancing users). Pipeline/tensor splitting is an advanced mode with a planner that shows expected tokens/s before enabling. Dynamo/vLLM are `InferenceBackend` implementations, not defaults.

**Latency budget (2026-12-07):** Replica routing is effective when the Coordinator is within **50 ms RTT of every NODE**. Beyond that, the router cannot make timely placement decisions and pipeline splitting (or a local Coordinator) is required. The "ten workstations, 100 users" exit criterion assumes a LAN or a well-connected WAN; it is not a claim about transcontinental routing.

### Exit criterion

Ten workstations serve 100 users through the Coordinator over WireGuard/WAN, with model-aware placement and failover.

---

<a id="adr-025"></a>
## ADR-025 — NODE-first mass-market strategy

**Date:** 2026-12-07
**Status:** **Accepted**

> **The rule in one line:** The NODE is a signed desktop application: native installer, bundled engine, SQLite, no Docker, and it works without a Coordinator. It stays that easy.
>
> **Change accepted (2026-12-26):** (a) **The NODE stays as easy to install as LM Studio, whatever is added to the platform.** To install a NODE and chat with a local model, nobody needs Docker, WSL, Python, a terminal, a copy of the repository, an account or a Coordinator. The Launcher runs on the NODE under the same rule. A feature that needs one of these belongs to the Coordinator, or is offered as an addition that a person chooses later. (b) **The Coordinator is an addition.** People start with a NODE and install a Coordinator when they need more, such as shared rules, sign-in or agents that work for a team. The NODE then joins it and keeps its models, settings and chats. Docker, and WSL on Windows, are needed only on the computer that becomes the Coordinator. (c) **Tests guard this** by starting the NODE and the Launcher on a computer where no other program is found (issue #665). When one fails, the new code changes, not the test. (d) The context below describes early December 2026. The NODE no longer needs a copy of the repository; the first signed release is still to come (#639).

### Context

LM Studio reached millions of downloads in two years by making the desktop app free for work and by shipping an installer that "just works". Ollama did the same with a silent installer re-run for updates. The NETTRADES NODE is currently a repo-cloned Electron shell that reads PROJECT_ROOT, COMPOSE_FILE, and .env — it assumes Docker, WSL, and a development checkout. That is not mass-market.

LM Studio have shown that the winning pattern is: **signed installer, auto-update, no Docker, no WSL, no repo clone, no terminal.** LM Studio "updates itself" and the onboarding is "download an EXE, install it like any other Windows app, and you're in".

Ollama uses a one-line shell script on Linux and a signed installer on Windows/macOS.

The current `launcher/main.js` still assumes the repo is cloned (it reads `PROJECT_ROOT`, `COMPOSE_FILE`, `.env`) and `nettrades-netsvc` is built around WSL2 port forwarding. **The NODE is not yet installable like LM Studio.** This ADR names the gap and the required shape.

### Decision

The NODE must ship as:

1. **A signed native installer** per platform: `.exe` (NSIS), `.dmg` (notarized), `.AppImage`/`.deb`. No repo clone, no terminal, no Docker, no WSL.

2. **A bundled** `llama-server` **binary** in `~/.nettrades/bin/`, spawned as a sidecar via `spawn(bin, argsArray)` — never a shell string. Poll `/health` until ready.

3. **SQLite (WAL) as the only NODE database** (`~/.nettrades/node.db`), with `journal_mode = WAL`, `synchronous = NORMAL`, and a 5s busy timeout. No Postgres, no Odoo.

4. **OS keychain for all secrets** (DPAPI / Keychain / Secret Service). No `.env`.

5. **Auto-update via** `electron-updater` with a signed update manifest. On Windows, the updater re-runs the installer silently (Ollama pattern). On macOS, notarization is mandatory.

6. **First run is zero-prompt:** create `node.db`, generate a local admin token, launch the Launcher. The user downloads a model from the in-app catalog and starts chatting.



### Consequences

- The NODE becomes a real mass-market product, not a dev artifact.
- `nettrades-netsvc`'s WSL2 port forwarding is not part of the NODE. It remains a Windows convenience for Coordinator deployments that use WSL.
- Code signing is a hard dependency. Without a signed installer, `electron-updater` fails verification and the app cannot self-update


### Alternatives considered

- Keep the repo-clone + shell-script install — rejected. It is not mass-market.
- Ship only a Docker image — rejected. Docker is Coordinator-only.
- Rely on `winget`/`brew` alone — rejected. They are secondary channels; the primary is a direct signed installer.

---

<a id="adr-026"></a>
## ADR-026 — Install and update mechanism

**Date:** 2026-12-07
**Status:** **Accepted**

> **The rule in one line:** Signed installers and signed automatic updates for the NODE and Launcher.

### Decision

* **Installers:** `electron-builder` with NSIS (Windows), DMG (macOS), AppImage and deb (Linux). Signing: OV certificate on Windows (~$150–300/yr; builds SmartScreen reputation over weeks); Developer ID + notarization on macOS (`hardenedRuntime: true`, `notarize: true`). The build fails if signing is skipped (`forceCodeSigning: true`).

* **Auto-update:** `electron-updater` with a `publish` provider pointing at GitHub Releases (or S3). The update manifest is signed. On Windows, the updater downloads `OllamaSetup.exe`-style silent installer and re-runs it. On macOS, notarization is required.

* **Versioning:** semantic versioning; every release is a git tag (`vX.Y.Z`) and a signed GitHub Release.

* **Coordinator upgrade path** (superseded by ADR-041: digest-pinned images applied by the Coordinator updater, no `git checkout`): `git fetch --tags && git checkout vX.Y.Z && docker compose pull && docker compose up -d --wait`. Migrations run via `apply-migrations.py` before services start. Rollback is `git checkout <previous tag> && docker compose up -d`.

* **No** `:latest` tags in production.


### Consequences

- The NODE auto-updates without user action.
- The Coordinator upgrades are reversible and auditable.
- Code-signing certificates are a release dependency. An OV cert is sufficient for launch; an EV cert is a later upgrade if SmartScreen warnings become a problem.

### Alternatives considered

- Docker-image-only updates for the NODE — rejected. The NODE is not a Docker deployment.
- `:latest` everywhere — rejected. No rollback target.

---

<a id="adr-027"></a>
## ADR-027 — The `odoo-proxy` is retained; MCP is the long-tail connector

**Date:** 2026-12-07
**Status:** **Accepted**

> **The rule in one line:** `odoo-proxy` stays as the fast Odoo path; MCP serves the long tail.
>
> **Change accepted (2026-12-18, with ADR-043):** Amended by ADR-043, as for ADR-021. The operational mode is no longer kept in the proxy: the Coordinator stores it and applies it (ADR-045 decision 8).

### Context

There is a temptation to "retire `odoo-proxy` in favour of MCP" because MCP is the standard. The benchmarks do not support that for Odoo. The proxy exists because Odoo MCP is measurably slower for high-frequency calls, and because the proxy enforces the model whitelist (BUG-001) and the Red/Yellow/Green mode.

### Decision

`odoo-proxy` is **not** retired. It remains the fast Odoo transport and the platform gateway (auth, mode, sessions, audit). MCP is used for SAP and Salesforce, and as an optional path for Odoo. Both coexist; the Coordinator chooses the connector per tenant.

### Consequences

- The proxy's code is preserved and extended (`/json/2/` endpoint).
- The MCP gateway is added alongside it, not on top of it.
- The connector layer has two implementations for Odoo (proxy and MCP) and one for the long tail.

---

<a id="adr-028"></a>
## ADR-028 — Tenant identity: NETTRADES owns the ID, connectors translate

**Date:** 2026-12-08
**Status:** **Accepted**

> **The rule in one line:** NETTRADES issues the tenant ID and connectors map it to each system's IDs; one Coordinator is one tenant.

### Context

The `/invoke` API requires `company_id` (since #37), but `company_id` is `res.company.id` — an Odoo primary key. That is the wrong identity for a platform that does not require Odoo (ADR-011) and serves multiple external systems (ADR-021). Three problems:

1. **It is Odoo-local.** Two Coordinators with different Odoo databases cannot generate distinct IDs — both will happily use `1` for their own `res.company`.
2. **It collides across databases.** A customer's Odoo instance and a Coordinator's internal Odoo instance both number `res.company` from 1. The IDs are not globally unique, so they cannot identify a NETTRADES tenant.
3. **It cannot serve the Hub.** The Hub has no Odoo, so it has no `res.company.id` to reference. The GPU marketplace and federation need an identifier the Hub can issue and store.

ADR-011 demoted Odoo to a connector. ADR-020 moved platform entities to the Coordinator database. ADR-021 kept `odoo-proxy` for Odoo and MCP for SAP/Salesforce. ADR-027 retained `odoo-proxy` rather than retiring it. None of those decisions named *how* tenant identity works once Odoo is no longer the core. This ADR does.

### Decision

Three layers of identity:

**Layer 1 — NETTRADES tenant ID (`tenant_id`).** Opaque, platform-generated (UUIDv7 or ULID), stable, globally unique, and the only tenant identifier in the API. The NODE local mode has no tenant ID at all — a standalone NODE serves one user and has nothing to scope. When a NODE joins a Coordinator, the Coordinator issues a scoped enrollment credential bound to its `tenant_id`. Several Coordinators of one organisation are grouped by an `organisation_id` (ADR-040); each keeps its own `tenant_id`, and the Hub still does not issue `tenant_id`.

**Layer 2 — Connector registry (Coordinator-owned).** For each external system the tenant uses, the Coordinator stores a private mapping:

| Connector | Mapping | Example |
|---|---|---|
| Customer Odoo | `tenant_id → res_company_id` | `tnt_01J...` → `3` |
| Hub | `tenant_id → hub_account_id` | `tnt_01J...` → `hub_01J...` |
| SAP / Salesforce (via MCP) | `tenant_id → external_id` | `tnt_01J...` → `SAP_ORG_0042` |

The mapping lives only in the connector record. It is never returned in an API response, never written to a request log, and never sent to a NODE.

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

<a id="adr-029"></a>
## ADR-029 — Transaction control at the connector boundary

**Date:** 2026-12-09
**Status:** **Accepted**

> **The rule in one line:** Writes to business systems use idempotency keys, a transactional outbox, sagas with compensation, and advisory locks.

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


<a id="adr-030"></a>
## ADR-030 — Go for the NODE daemon; Python for the Coordinator control plane

**Date:** 2026-12-12
**Status:** **Accepted**

> **The rule in one line:** Go for the NODE daemon (processes, GPUs, WireGuard); Python for the Coordinator control plane.
>
> **Change accepted (2026-12-18, with ADR-047):** Amended by ADR-047: the GPU worker becomes a role of the Go daemon, as this ADR's own rules require.
>
> **Change accepted (2026-12-26):** The folder `nettrades-netsvc/` is renamed `nettrades-node/` and holds the NODE's code only. The Coordinator's updater (ADR-041), a Go program that runs on the host and shares no code with the NODE, gets its own folder, `nettrades-updater/`. The rest of the Coordinator stays Python. Where the text below says `nettrades-netsvc/`, read `nettrades-node/`.

### Context

The NODE must run as a native OS service on Windows (10/11), macOS, and Linux (Ubuntu, Jetson). It must supervise `llama-server`, collect heterogeneous GPU telemetry, manage WireGuard tunnels, and expose a localhost API for the Launcher. The current `nettrades-netsvc` contains WSL port forwarding that is no longer needed for a native NODE. The Coordinator must run LangGraph, agent orchestration, and connectors—which are Python-only.

### Decision

The Go/Python boundary is fixed:

- **Go (`nettrades-netsvc/`) — NODE daemon.**
  - Process supervision of `llama-server` (`os/exec`, context cancellation).
  - GPU/VRAM telemetry (NVML for NVIDIA, `rocm-smi` for AMD, sysfs for Intel, IOKit for Apple).
  - WireGuard management (kernel `wgctrl` on Linux, userspace `wireguard-go` on Windows/macOS).
  - Localhost HTTP API for the Launcher.
  - OS service registration (systemd, Windows Service, launchd).
  - **Delete WSL port forwarding.** The native NODE has no WSL/NAT dynamic IP problem.

- **Python (`src/core/`) — Coordinator control plane.**
  - LangGraph supervisor, failover routing, connectors (`odoo-proxy`, MCP), OpenBao, checkpointing, admin API.
  - Runs in containers (Docker/Podman) on Linux/Windows/macOS/Edge.

- **Electron (`launcher/`) — GUI.**
  - Model catalog, first-run wizard, embedded chat.
  - Spawns the Go daemon, not Python. Talks over `127.0.0.1` HTTP with a keychain token.

### What Go must not do
- Agent orchestration (LangGraph is Python).
- Connector logic (odoo-proxy, MCP, SAP/Salesforce).
- Admin console (nettrades-ui is browser-facing).
- Fine-tuning (torch, unsloth, axolotl).

### What Python must not do
- NODE process supervision (`subprocess.Popen` cannot cleanly manage `llama-server`; Go's `os/exec` can).
- WireGuard tunnel management.
- NODE's local API or GPU telemetry.

### Consequences
- The NODE installer bundles the Go daemon and `llama-server`. No Docker, no WSL.
- The Coordinator continues to ship in containers with Python.
- `AGENT-DECISION-CLASSES.md` adds `nettrades-netsvc/**` to Class 3. A change to the Go daemon has the same blast radius as a Coordinator change.
- Build targets: `linux/amd64`, `linux/arm64` (Jetson), `darwin/arm64`, `windows/amd64`. Signed via `goreleaser`.

---

<a id="adr-031"></a>
## ADR-031 — Names: HUB, Coordinator, NODE

**Date:** 2026-12-16
**Status:** **Accepted**

> **The rule in one line:** The names are HUB, Coordinator (one per network) and NODE.
>
> **Change accepted (2026-12-18):** A **network** is a routing and trust domain within 50 ms, not a subnet or VLAN. A single site is normally one network: one Coordinator (the high-availability tier, ADR-036), with departments as workspaces (ADR-044). A separate, federated Coordinator (ADR-040) is for another site beyond 50 ms, a separate legal entity, or a security domain that must hold its own keys and administration.
>
> **Change accepted (2026-12-26):** **For its own people, an organisation runs one Coordinator on a network. The installer helps to keep it so (issue #666).** Before it changes anything, it looks for a Coordinator that is already there. If it finds one, it stops and offers to join this computer to it as a NODE. A second Coordinator needs a chosen reason: a public website (ADR-053), another site or legal entity, a separate security domain, a move to a new server, a test, or that the one found belongs to somebody else. It is a question and not a ban, because what is found on a network is only a hint: a Coordinator on another part of the network isn't seen, an answer can't be trusted before its key is checked (ADR-048), and a move needs both for a time. What is certain is enforced: a NODE belongs to exactly one Coordinator (ADR-040). An installation that is running is never stopped because another one appears.

### Context

The three tiers were first called Hub, Sub Hub and spoke. ADR-006 (revised
2026-12-07) already maps them to "Hub / Coordinator / Node", but its title
still says "Hub / Sub-hub / Spoke". The marketing on nettrades.com uses HUB,
Coordinator and NODE.

The old names are still widespread. On `main` (2026-12-16), `git grep -i
"sub.hub\|spoke"`:
- matches **about 794 times in 97 files**;
- includes six scripts named after them: `install-spoke.sh`,
  `manage-spoke.sh`, `deploy-amd-spoke.sh`, `configure-hub-for-spokes.sh`,
  `recover-hub.sh` and `spoke-agent.py`;
- includes user-visible Launcher text ("Sub Hub (this machine)", "Spokes",
  "Install a spoke…").

In the Launcher, "hub" sometimes means the HUB and sometimes the Coordinator.
The `save-hub-config` IPC handler, for example, stores the Coordinator's
LangGraph, Dynamo and Odoo URLs.

### Decision

- **HUB**: nettrades.ai, a data centre, or the main website. It runs
  accounts and the marketplaces, and can act as an optional broker between
  Coordinators (ADR-040). It holds no tenant business data (ADR-006).
- **Coordinator**: **one per network**. It coordinates the NODEs it can
  reach: identity, policy, routing, audit, connectors and agents. Formerly
  "Sub Hub".
  - A *network* here is a routing and trust domain: the LAN or site, plus any
    NODEs joined to it over WireGuard (ADR-009), within ADR-024's latency
    budget (≤ 50 ms RTT).
  - A small company has one Coordinator. A multinational, or an organisation
    with separate departments, sites or countries, runs one per network.
  - A Coordinator can't see NODEs on another network. Coordinators of the same
    organisation cooperate only through federation (ADR-040).
- **NODE**: one per computer. The desktop application, its daemon and its
  inference engine. Formerly "spoke".

All new prose, UI text, docs, issues, commit messages and API documentation
use these names. "Sub Hub" and "spoke" are not used in new text. ADR-006's
heading becomes "HUB / Coordinator / NODE physical topology"; its content is
unchanged.

Code identifiers, script names and service names are renamed in **dedicated
restructuring changes, one per component**. They are never renamed as part of
an unrelated fix. The order:

1. Launcher and `nettrades-ui` text. No compatibility impact.
2. Scripts. Each old name stays as a thin wrapper that prints a notice and
   calls the new script, for one release.
3. Code identifiers. In the Launcher, "hub" settings that mean the
   Coordinator are renamed `coordinator`.
4. The daemon's source folder, binary and service (`nettrades-netsvc` →
   `nettrades-node`, already planned in `node-architecture.md`). Installers
   migrate the old service.

### Consequences

- Docs and UI match the marketing, and the meaning of "hub" in code stops
  being ambiguous.
- Existing installs, runbooks and systemd units keep working for one release.
- The rename touches many files. Doing it per component keeps each change
  reviewable and reversible.

### Alternatives considered

- **Rename everything in one change.** Rejected: it touches installers,
  services and every component at once, and can't be reviewed or rolled back.
- **Keep the old names in code permanently.** Rejected: contributors and AI
  agents read code first, and mixed vocabulary has already produced misleading
  names (a "hub URL" that is the Coordinator's).

Also, ADR-006 says a Coordinator is "one per client company or network". This
ADR settles it as **one per network**. ADR-006's wording should be amended to
match.

### Exit criterion

No user-visible text in the Launcher, `nettrades-ui` or `docs/` says "Sub Hub"
or "spoke". Outside `archive/` and changelogs, `git grep -i "sub.hub\|spoke"`
returns only the compatibility wrappers.

---

<a id="adr-032"></a>
## ADR-032 — The platform contract: versioned public APIs, SDKs and a deprecation policy

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: the inference API with NETTRADES keys (#179), and API pages made from the code. To come: the Coordinator as an MCP server (#31), a public contract with schema snapshots, SDKs and the deprecation policy.

> **The rule in one line:** Public interfaces are versioned, with SDKs and a deprecation policy; everything else is internal.
>
> **Change accepted (2026-12-18):** (a) Text fix: the decision lists five public interfaces (the Review API was added), not four. (b) The Inference API also serves the **OpenAI Responses** (`/v1/responses`) and **Anthropic Messages** (`/v1/messages`) shapes, so tools built for ChatGPT or Claude work unchanged; the pinned llama.cpp already serves both. They are served by the organisation's own models, and the administrator can switch each one off (ADR-044 decision 5). (c) Application access to the interfaces is ADR-044.

### Context

The goal is for NETTRADES to become the AI engine of companies, the way a game
engine is the engine of a games studio. Game engines are adopted because
others can build on them safely. They offer:
- stable, documented, versioned interfaces;
- SDKs and an extension model;
- a promise that an upgrade won't break what was built.

Today NETTRADES has only internal interfaces: `/invoke`, `/threads`,
`/assistants`, the NODE daemon API and the `odoo-proxy` routes. Each is shaped
by its current callers, with no compatibility promise and no SDK.

The competition already exposes developer surfaces:
- **LM Studio** offers:
  - an OpenAI-compatible server, including `/v1/responses` since 0.3.29;
  - an Anthropic-compatible endpoint;
  - a stateful REST API that can use local MCP servers;
  - the `lms` CLI;
  - JavaScript and Python SDKs.
- **Ollama** offers an OpenAI-compatible API and cloud models.

These are the developer expectations NETTRADES has to meet.

Relevant standards:
- **HTTP deprecation:** RFC 9745 (`Deprecation` header, Standards Track,
  March 2025) and RFC 8594 (`Sunset` header, Informational).
- **MCP 2026-07-28:** made the protocol stateless and introduced a lifecycle
  policy with a **minimum twelve-month deprecation window**. Its authorization
  uses OAuth with Client ID Metadata Documents and issuer validation
  (RFC 9207).
- **Odoo 20** ships its own MCP server at `/mcp`, with OAuth or MCP-scoped API
  keys. ADR-017 keeps NETTRADES on Odoo 19 through 2027, so that server
  becomes usable only after the Odoo upgrade.

### Decision

NETTRADES publishes four public interfaces. Everything else is internal and
may change without notice.

1. **Inference API.** OpenAI-compatible: `/v1/chat/completions`,
   `/v1/responses` (Open Responses shape), `/v1/completions`,
   `/v1/embeddings` and `/v1/models`. It is served the same way by the NODE
   (local mode) and the Coordinator (governed mode). NETTRADES extensions go
   in a `nettrades` object in the request or response, never as a changed
   meaning of a standard field. Where the engine lacks an endpoint, the
   NETTRADES layer translates. For example, `/v1/responses` is built on
   chat completions if `llama-server` has no native support. An
   Anthropic-compatible endpoint is a later, optional addition.
2. **Agents API.** Assistants, threads, runs, tools, human approvals and run
   events (streamed), for building autonomous workflows on the Coordinator.
3. **MCP server.** NETTRADES tools, knowledge retrieval and inference exposed
   over MCP, following the current MCP specification (2026-07-28 at the time
   of writing), with OAuth authorization issued by the Coordinator's identity
   service (ADR-034). See issue #31.
4. **Module API.** The manifest, lifecycle, scopes and signing of modules
   (ADR-023), so third parties can extend a NODE or Coordinator without
   forking it.
5. **Review API.** The expert loop (ADR-039) as a public interface:
   - rate an answer;
   - request an expert review of an answer, or ask a human;
   - submit a review (approve, correct or answer);
   - list an organisation's reviewed items, and export them for its own
     use.

   Applications built on NETTRADES can then feed the same loop.

Rules for public interfaces:

- **Versioned.** A major version in the URL (`/v1/`). OpenAPI and MCP schemas
  are published with every release under semantic versioning.
- **Deprecation policy.** A public route, field or tool is removed only after
  it has been deprecated for **at least twelve months and two minor
  releases**. Twelve months matches MCP's own policy and what enterprise
  buyers expect. During that time, HTTP responses carry `Deprecation`
  (RFC 9745), `Sunset` (RFC 8594) and a `Link: <…>; rel="deprecation"` to
  the migration guide. The SDKs log a warning.
- **Contract tests in CI.** Each public interface has a schema snapshot. A PR
  that changes it fails unless it also updates the snapshot and the
  changelog. A breaking change to a public interface is Agent Workflow 3.
- **SDKs and CLI:**
  - Official Python and TypeScript SDKs, generated from the OpenAPI schema
    and hand-finished, with versions that follow the API.
  - A `nettrades` CLI: `status`, `models`, `chat`, `enrol`, `doctor`,
    `support-bundle`.
- **Docs portal.** Reference docs generated from the schemas, plus guides,
  published per version.

### Consequences

- Integrators, partners and customers can build on NETTRADES without reading
  its source. That's the precondition for an ecosystem.
- Internal refactors (Odoo decoupling, the ADR-031 renames, the move to the
  native NODE) no longer break users, because users depend only on the
  contract.
- Changing a public interface becomes slow and deliberate. That's the
  intended cost.
- ADR-021 and ADR-027's optional "Odoo MCP" path should use Odoo's built-in
  MCP server once NETTRADES moves to Odoo 20 or later (ADR-017), instead of a
  NETTRADES-built adapter. `odoo-proxy` remains the default.

### Alternatives considered

- **A NETTRADES-specific inference API instead of OpenAI-compatible.**
  Rejected: SDKs, agent frameworks and tools already speak the OpenAI shape.
  A custom API would cost adoption for no benefit.
- **No compatibility promise until 1.0.** Rejected: early adopters are exactly
  the people who build on it.
- **A six-month deprecation window.** Rejected: shorter than MCP's own policy
  and than most enterprise expectations.

### Open questions for the maintainer

- Should the Agents API follow the LangGraph Platform API shape (easier for
  LangGraph users) or a NETTRADES shape (independent of the orchestrator)?
  Proposed: a NETTRADES shape, with a LangGraph-compatible adapter.

### Exit criterion

A developer who has never seen the source builds a working agent that uses
inference, a tool and a human approval, using only the SDK and the docs
portal. The CI contract tests block an unannounced change to any of the four
interfaces.

### References

- RFC 9745, *The Deprecation HTTP Response Header Field*: https://www.rfc-editor.org/rfc/rfc9745.html
- RFC 8594, *The Sunset HTTP Header Field*: https://rfc-editor.org/rfc/rfc8594
- MCP 2026-07-28 changelog: https://modelcontextprotocol.io/specification/2026-07-28/changelog
- MCP 2026-07-28 announcement: https://blog.modelcontextprotocol.io/posts/2026-07-28/
- LM Studio `/v1/responses`: https://www.lmstudio.ai/blog/lmstudio-v0.3.29 and Open Responses: https://lmstudio.ai/blog/openresponses
- LM Studio 0.4.0 (llmster, stateful REST API with MCP): https://lmstudio.ai/blog/0.4.0
- llama.cpp `/v1/responses` feature request: https://github.com/ggml-org/llama.cpp/issues/19138 (verify current status)
- Odoo 20 MCP server and IAP-based AI (secondary sources): https://www.dynapps.es/en/blog/odoo-20-ai-whats-new, https://kameos.be/en/blog/kameos-insights-1/odoo-20-mcp-claude-chatgpt-data-24

---

<a id="adr-033"></a>
## ADR-033 — NODE engines, LM Studio parity, and where the NODE goes further

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: llama.cpp as the engine, model search with a fit check and a pinned checksum (#308), the first-start welcome (#302), Simple and Advanced views (#300), application keys (#178) and the OpenAI and Anthropic request formats (#184). To come: other engines, and the rest of the list in #296.

> **The rule in one line:** The NODE picks an engine per machine, matches LM Studio, and goes further on security and management.
>
> **Change accepted (2026-12-18):** Two more points where the NODE goes further. (a) The Launcher's own page runs no inline code: a Content Security Policy allows only the Launcher's own script files, and each button calls a named action from a fixed list. (b) An enrolled NODE follows its Coordinator's operational mode and policy, and settings on the computer can only make them stricter (ADR-045 decision 8).

### Context

ADR-025 commits the NODE to an LM Studio-class install. The maintainer's goal
(2026-12-16) is wider: the NODE should do everything LM Studio does, plus
what the platform needs, and be more secure and enterprise grade.

**The market has moved, as of December 2026:**

- **LM Studio:**
  - runs llama.cpp and MLX engines;
  - has a headless server (`llmster`, 0.4.0);
  - serves on the local network when enabled (bound to a non-loopback
    address; authentication is recommended, not required);
  - offers OpenAI- and Anthropic-compatible APIs, SDKs, the `lms` CLI and
    MCP host support;
  - has "LM Link" to share a GPU with other machines over encrypted tunnels;
  - is free for work;
  - sells an Enterprise tier with SSO (SAML/OIDC), model gating and admin
    controls.
- **Ollama:**
  - added an MLX engine on Apple Silicon;
  - added cloud-hosted models;
  - keeps several models loaded (`OLLAMA_MAX_LOADED_MODELS`).
- **NVIDIA PAIR** (Personal AI Router, announced 3 September 2026, open
  source):
  - routes requests across idle PCs on a home network to Ollama or LM Studio;
  - does not split a model across GPUs.

So "pooling local GPUs" and "SSO" alone no longer set NETTRADES apart. What
does is the combination:
- a **self-hosted** governance and control plane (the Coordinator);
- fail-loud routing that never substitutes a smaller model;
- VRAM refusal;
- audit;
- autonomous-enterprise connectors with transaction safety (ADR-029);
- source-available code (ADR-016).

**The NODE today** (`main`, 2026-12-16):

- **Engines:** one pinned llama.cpp engine per platform
  (`launcher/node-runtime.lock.json`, tag `b13047`):
  - Vulkan on x64 Linux and Windows;
  - Metal on Apple Silicon;
  - a CPU-only source build on Linux arm64.
- **Daemon routes** (`nettrades-netsvc`): `/health`, `/v1/gpus`, `/v1/models`,
  model download, `/v1/chat/completions`, `/v1/shutdown` and WireGuard. There
  is **no embeddings route**.
- **One model at a time:** a single `llama-server` serves one model; a
  different model swaps the process.
- **Chat:** not streamed to the UI.
- **Not yet built:** VRAM admission (#28, #102), the SQLite store (#9) and
  signed Windows/macOS installers (#10).

**CUDA versus Vulkan on NVIDIA:** the evidence is mixed. Community benchmarks
show CUDA ahead on prompt processing, often by a wide margin. Token
generation is close, and Vulkan is sometimes faster on older cards (one
report on a GTX 1080 Ti). The honest conclusion: CUDA should be the default
on recent NVIDIA GPUs, and the choice should be measured, not assumed.

### Decision

1. **Several engines, chosen per machine:**

   | Hardware | Default engine | Fallback |
   |---|---|---|
   | NVIDIA, Turing (RTX 20) or newer, x64 Windows/Linux | llama.cpp CUDA | Vulkan |
   | NVIDIA older than Turing | Vulkan, or CUDA if faster in the first-run benchmark | CPU |
   | AMD, Intel and other GPUs | llama.cpp Vulkan (ROCm optional later) | CPU |
   | Apple Silicon | llama.cpp Metal, plus MLX as a second engine | CPU |
   | NVIDIA Jetson (arm64) | llama.cpp CUDA | CPU |
   | No usable GPU | llama.cpp CPU | — |

   - Engines are versioned separately and pinned in `node-runtime.lock.json`.
     They are SHA-256 checked and signed (ADR-035).
   - Engines that don't match the machine are **downloaded on first run, not
     shipped in every installer**.
   - On first run the NODE runs a short benchmark on each candidate engine
     (`llama-bench`, same model and flags) and keeps the faster one. The
     result is shown in the UI and can be overridden.
   - An engine can be updated without updating the Launcher.
2. **Parity scope.** By NODE 1.0 (roadmap M1) unless the roadmap says
   otherwise:
   - **Models:**
     - search and download from Hugging Face, with VRAM fit shown before
       download;
     - refusal of models that won't fit (VRAM admission, #28 / #102);
     - several models loaded at once, with idle unload.
   - **Chat:**
     - streamed;
     - presets, system prompts and conversation history in the SQLite store
       (ADR-025);
     - documents in chat (local retrieval);
     - vision models.
   - **The ADR-032 inference API locally:** chat completions, responses,
     embeddings, tool calling and structured (JSON schema) output.
   - **Background service:** headless, already shipped.
   - **CLI and SDKs:** roadmap M4.
3. **Further than LM Studio, by design:**
   - **Every local API call needs a token** (already shipped). Serving on the
     LAN is **opt-in**, per interface, with per-client keys and TLS. It's
     never an unauthenticated bind.
   - **VRAM admission refuses** a model that will not fit, instead of only
     estimating.
   - **Fail-loud routing:** never a silently smaller model (ADR-007).
   - **Join a self-hosted Coordinator** for governed mode, pooled GPUs, audit
     and policy, with no NETTRADES cloud in the path.
   - **WireGuard** for traffic between networks (ADR-009), on all three OSes
     (#101).
   - **Signed engines, signed modules and signed updates** (ADR-035).

### Consequences

- NVIDIA and Apple users get the performance they'd get from the leading local
  runners, which removes a reason not to switch.
- Downloading engines on first run keeps the installer small. It needs a
  signed engine index and an offline path (the air-gapped bundle, ADR-036).
- More engines means a larger test matrix. CI smoke tests start each engine
  and run one completion on each supported runner.

### Alternatives considered

- **Vulkan everywhere.** Rejected: simpler, but slower prompt processing on
  the most common enterprise GPUs.
- **Running Ollama or LM Studio under the NODE.** Rejected: we wouldn't
  control the security model, licensing or release cadence of our own core.
- **Competing on GPU pooling alone.** Rejected: PAIR and LM Link have reached
  the home and small-office market.

### Exit criterion

The test machines are a fresh Windows 11 PC with an NVIDIA GPU, a fresh Apple
Silicon Mac and a fresh Ubuntu 24.04 machine. On each one, a user does all of
this within five minutes, with no terminal:
1. installs the NODE;
2. finds a model on Hugging Face;
3. sees whether it fits;
4. downloads it;
5. gets a streamed answer.

The parity checklist in the roadmap is fully ticked.

### References

- LM Studio 0.4.0 (llmster, headless): https://lmstudio.ai/blog/0.4.0
- LM Studio, serve on local network: https://lmstudio.ai/docs/developer/core/server/serve-on-network
- LM Studio Enterprise (SSO, model gating, admin controls): https://lmstudio.ai/enterprise
- LM Studio free for work (July 2025, secondary): https://antoniocortes.com/en/2025/07/09/lm-studio-removes-barriers-now-free-for-work-too/
- LM Studio LM Link and MLX features (secondary; verify): https://insiderllm.com/guides/lm-studio-tips-and-tricks/
- Ollama MLX and cloud models: https://registry.ollama.ai/blog, https://docs.ollama.com/cloud
- NVIDIA PAIR (secondary; verify against NVIDIA's announcement): https://www.techtimes.com/articles/326588/20260904/nvidias-free-pair-software-turns-home-networks-multi-gpu-ai-inference-clusters.htm
- llama.cpp CUDA performance discussion: https://github.com/ggml-org/llama.cpp/discussions/15013
- Vulkan vs CUDA on a GTX 1080 Ti: https://forum.level1techs.com/t/llama-cpp-on-a-gtx-1080-ti-vulkan-decoded-faster-than-cuda-on-every-model-tested-and-cuda-ran-near-cpu-speed/262067

---

<a id="adr-034"></a>
## ADR-034 — Enterprise identity: Keycloak, brokered SSO, SCIM, roles and OAuth on the Coordinator

**Date:** 2026-12-16
**Revised:** 2026-12-16 (identity service chosen: Keycloak, with the customer's identity provider brokered behind it)
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: Keycloak with its realm and clients, token checks that work offline, roles and Row-Level Security in NETTRADES' own tables (#29, #261), enrolment of computers with their own keys (#162), and people, roles, workspaces and service accounts on the screen (#272, #378). To come: signing in with the organisation's own accounts, and SCIM (#638); the Launcher's own sign-in (#377); a second sign-in before more steps (#571); identity across Coordinators (with ADR-040).

> **The rule in one line:** Keycloak on the Coordinator, with the customer's identity provider brokered behind it; SCIM, roles and OAuth; NODEs enrol and sign their requests.
>
> **Change accepted (2026-12-18):** (a) Offline: with a brokered provider, new sign-ins need the provider to be reachable; running work and existing sessions continue until their refresh tokens expire. Organisations that must sign in offline use LDAP federation or local accounts. (b) SAML brokering comes with the first identity release, not later. (c) Workspace roles are added by ADR-044; enrolment at scale by ADR-048.
>
> **Change accepted (2026-12-30), about joining and departments:**
> - **(d) Joining by the organisation's own sign-in.** An administrator can let everybody join whom one connected identity provider lets in, or only one of its groups. This is off at first, and only possible with a provider fixed to one organisation (decision 2). An administrator approves each new person, unless they turn that off. Whoever joins this way is a member, and recognised by the provider's permanent ID, never by the e-mail address. This adds to "only invited or synchronised users" in decision 2.
> - **(e) Leavers.** With synchronisation, access ends as soon as the provider says so. Without it, everybody who signed in through a provider has to pass its sign-in again after 24 hours at most, in the browser and in the Launcher. Their own API keys pause when that was more than 7 days ago, and work again after the next sign-in; a program that has to run without a person uses a service account. An administrator can choose other times.
> - **(f) A way back in.** A provider can be turned on only after a local owner has signed in without it, and no setting of a provider can remove the last one.
> - **(g) Groups for departments.** A group opens workspaces, assistants and applications to its people. It adds to what they may use, and never gives one of the fixed roles of decision 7. A group of the provider can fill a group here by a rule that an administrator sets; the rule and the rights stay in NETTRADES' own tables.
> - **(h) Customers of a public website** (ADR-053) have a Keycloak of their own with its own issuer. No service of the organisation accepts a token of that issuer.

### Context

Phase 3 (issue #29) plans `nettrades_users`, `nettrades_tenants` and
row-level security, so the Coordinator stops borrowing Odoo's `res.users`.
None of this exists yet:
- `deploy/docker/init-infra.sql` has no user or tenant tables;
- the admin console signs users in by relaying their Odoo password to
  `/web/session/authenticate`, and decides who is an administrator with
  `is_admin = uid <= 2` (`deploy/docker/nettrades-ui/app/admin.py`);
- the Launcher reads `ODOO_ADMIN_PASSWORD` from `.env`, falls back to
  `admin`, and sends it to the Coordinator (`launcher/main.js`);
- nothing in the repository implements OIDC, SAML or SCIM.

Enterprise buyers ask about identity first. The two most common vendor
security questionnaires (VSA and Shared Assessments SIG) are reported to ask:
- whether a vendor supports SAML 2.0 SSO and SCIM provisioning;
- how quickly a deprovisioned user loses access.

That report comes from vendor sources, so verify it against the current
questionnaires. LM Studio's Enterprise tier already lists SSO with Okta,
Google Workspace and other SAML/OIDC providers, so SSO is table stakes.

Most organisations already have an identity provider, usually Microsoft
Entra ID or Google Workspace. Users expect to sign in with it.

The MCP server (ADR-032) needs an OAuth 2.1 authorization server. MCP
2026-07-28 requires:
- Protected Resource Metadata (RFC 9728) naming the authorization server;
- PKCE, resource indicators (RFC 8707) and issuer validation (RFC 9207).

It prefers Client ID Metadata Documents (CIMD) for client registration, and
deprecates Dynamic Client Registration (RFC 7591), which stays for backward
compatibility.

**The customer's identity provider cannot be that authorization server on its
own:**
- Entra ID publishes no RFC 7591 registration endpoint. Its CIMD support is a
  public preview, not recommended for production.
- Google has neither.
- Claude, ChatGPT and VS Code therefore cannot register themselves with a
  customer's Entra or Google. Something in the middle has to issue the
  tokens.

### Decision

**1. Identity service: Keycloak.**
- The Coordinator runs one Keycloak (Apache-2.0, CNCF) as its identity
  service, from the official container image, which carries its own Java
  runtime. Nothing is installed on the host, and a NODE never runs Keycloak.
- **Coordinator:** one realm, single tenant (ADR-028). One Coordinator per
  network (ADR-040).
- **HUB:** a Keycloak cluster, one realm, with an Organization per customer
  company. Each Organization can link its own identity provider; users are
  routed to it by email domain.
- **Configuration only.** No Keycloak extensions (SPIs), custom providers or
  authorization services. Login-page styling is allowed. The updater applies
  all configuration through Keycloak's Admin API, from one adapter module.
- Keycloak keeps its data in its own database and role on the Coordinator's
  PostgreSQL, without superuser rights. Its backups contain password hashes
  and signing keys, and are encrypted (ADR-014).

**2. Customer identity providers sit behind Keycloak ("brokering"). This is
the default and, at first, the only supported mode.**
- Supported:
  - OpenID Connect: Entra ID, Google Workspace, Okta, Ping, Auth0 or any
    OIDC provider;
  - on-premises Active Directory or LDAP, through Keycloak's LDAP
    federation;
  - local accounts for organisations without an identity provider;
  - SAML 2.0 later, for organisations that require it.
- An organisation may use several at once. The Coordinator administrator
  connects them in the setup wizard or the settings screen.
- **Required controls:**
  - **Pin the tenant.** Entra uses the tenant-specific issuer
    (`login.microsoftonline.com/<tenant-id>/v2.0`), never `/common` or
    `/organizations`, and the `tid` claim is checked. Google Workspace checks
    the `hd` claim.
  - **Identify users by the provider's permanent ID** (`oid` with `tid`, or
    `sub`), never by email. Email is never trusted for linking; this blocks
    the "nOAuth" takeover.
  - **Only invited or synchronised users get an account.** A first login
    through the provider never creates an account for a stranger.
  - **Link an existing local account only after email verification** of
    that account ("verify existing account by email"), never automatically.
  - **SAML, when added:** IdP-initiated login stays off, and signed
    assertions are required.
- **Direct mode** (the customer's provider replacing Keycloak) is not
  supported at first. It may be added later for organisations whose policy
  requires it, Okta first, with:
  - an automatic capability check of the provider's metadata;
  - a validation profile per provider;
  - a break-glass account;
  - a daily health check.

**3. Local accounts.**
- For small organisations and for break-glass access:
  - passwords hashed with Argon2id (Keycloak's default since version 25), at
    or above OWASP's minimums;
  - a password policy; brute-force protection on;
  - TOTP; passkeys, with password and TOTP kept as fallback while Keycloak
    marks passkeys as preview.
- **Break-glass:** every Coordinator keeps at least one local administrator
  that does not depend on the customer's identity provider. Its credentials
  are in OpenBao, and every use is audited.
- Odoo password hashes are not imported.

**4. Keycloak is the OAuth 2.1 authorization server for the Coordinator's
APIs and its MCP server.**
- The MCP server publishes Protected Resource Metadata naming Keycloak.
- **Client registration:**
  - CIMD on;
  - Dynamic Client Registration off, and Keycloak's native
    `/clients-registrations/default` endpoint disabled;
  - CIMD documents are fetched only from a list of trusted domains, through
    an outbound proxy that blocks private and loopback addresses (Keycloak's
    CIMD fetching has had SSRF issues);
  - redirect URIs must match the client's published document exactly;
  - a consent screen always names the client's domain;
  - clients that cannot use CIMD are pre-registered by an administrator.
- **Audience:** every token names exactly one resource. Keycloak's
  `resource-indicators` feature is used when it is supported; until then, an
  audience mapper per client scope. Each service rejects tokens whose audience
  is not its own.
- **Phase 2:** Enterprise-Managed Authorization (ID-JAG; RFC 7523 JWT grant).
  - The customer's administrator approves AI clients once in their own
    identity provider.
  - It is turned on for a provider when that provider and Keycloak both
    support it as stable. Okta supports it today; Keycloak accepts it
    experimentally since 26.7.

**5. Tokens and sessions.**
- Services validate Keycloak tokens offline against cached signing keys.
  Chats, API calls and NODE traffic never call Keycloak per request.
- Access tokens live at most 5 minutes. Refresh tokens rotate.
- **No token passthrough:** a service never forwards a user's token to
  another system. The Connector Gateway uses its own credentials for each
  connector and checks the user's permissions in NETTRADES' tables.
- **The Launcher signs users in as a native app (RFC 8252):**
  - in the system browser, never an embedded window;
  - with a loopback redirect and PKCE;
  - as a public client with no secret;
  - with tokens in the OS keychain (ADR-022).

  It never reads Coordinator `.env` files and never holds a shared
  administrator credential.
- **A Keycloak restart or upgrade** delays new sign-ins and token refreshes.
  Clients that cannot refresh within the access-token lifetime sign in
  again. Running work is not affected.

**6. Provisioning and deprovisioning.**
- Users enter by invitation, or by synchronisation from the customer's
  system:
  - **Microsoft Graph delta connector first.** Users and groups, with read
    permissions only (`User.Read.All`, `GroupMember.Read.All`), certificate
    authentication, and a periodic full reconcile, because delta does not
    report every membership change.
  - **SCIM 2.0** (RFC 7643, RFC 7644) later, for Okta and others. It must be
    tested against Entra and Okta, which deactivate with `PATCH active=false`
    and shape PATCH requests differently.
  - **Odoo user import** through the Odoo connector (ADR-021, ADR-027). It imports
    names, emails and groups, and sends single-use, expiring invitations.
    Passwords are never imported. Odoo groups never grant a NETTRADES
    administrator role without approval by a NETTRADES administrator.
- **Deprovisioning** (from Graph, SCIM or an administrator) immediately ends
  the user's Keycloak sessions and refresh tokens, revokes their API keys and
  MCP tokens, and takes full effect within one access-token lifetime.

**7. Authorisation stays in NETTRADES' own tables.**
- Roles are fixed and documented at first: owner, admin, operator, developer,
  reviewer (ADR-039), member, auditor. Each maps to scopes on the public APIs
  (ADR-032), and every route declares its scope. Custom roles come later.
- Users are keyed by NETTRADES' own `user_id`. A mapping table
  (`issuer`, `subject`) → `user_id` links them to identities. Keycloak's IDs
  are never used as keys.
- Only standard claims are used (`sub`, `email`, `name`, `groups`, `tid`).
- The `uid <= 2` rule and the Odoo password relay are removed.

**8. Step-up authentication** is required for secrets, key rotation, user
management and NODE enrolment, as ADR-013 already requires for the admin
console.

**9. NODE and machine identities do not use Keycloak.**
- **NODE enrolment:**
  - An admin or operator issues a short-lived, single-use enrolment token,
    bound to the `tenant_id` (ADR-028).
  - The NODE generates a key pair. The private key stays in the OS keychain
    (ADR-022), or the TPM or Secure Enclave where available.
  - The Coordinator records the public key and assigns the `node_id`. Every
    NODE request is signed with that key, or sent over mutually
    authenticated TLS. The Coordinator takes the `node_id` from the
    credential, never from the request body.
  - The Coordinator decides the addresses it routes to (for example RPC
    workers). A NODE cannot choose them.
  - Each NODE credential can be revoked on its own. No credential is shared
    between NODEs.
- **Services:**
  - Coordinator-to-HUB traffic uses Keycloak service accounts authenticated
    with signed keys (`private_key_jwt`), not shared secrets.
  - API keys for scripts and CI are platform-issued, hashed at rest, scoped
    and revocable.

**10. Odoo is a relying party, never an identity provider.** Odoo signs in
through the Coordinator's Keycloak with Odoo's `auth_oauth` or OCA
`auth_oidc`:
- as a confidential client with PKCE;
- matching users on `sub`;
- keeping one local Odoo administrator for emergencies.

**11. Hardening and upgrades** (ADR-035, ADR-041):
- The Keycloak image is pinned by version and digest. Security releases are
  applied within days through the updater; feature upgrades follow the
  normal staged rollout.
- Keycloak's database is snapshotted before every minor or major upgrade,
  because Keycloak cannot roll back its schema. A failed upgrade restores the
  snapshot.
- The admin console runs on its own hostname that is not exposed. The
  `master` realm is for administration only.
- The bootstrap administrator is generated at install, stored in OpenBao, and
  replaced by a permanent administrator; the temporary one is then deleted.
- The container has a memory limit (Keycloak sizes its heap from it).

**12. Exit plan: Keycloak must stay replaceable.**
- Rules 1 ("configuration only, one adapter module"), 7 ("own `user_id`,
  mapping table, standard claims, authorisation in our tables") and 5
  ("offline validation of standard tokens") are what keep it replaceable.
- Users sign in at a fixed address that NETTRADES controls
  (`id.<coordinator-domain>`). Passkeys and links therefore survive a change
  of identity product.
- Replacing Keycloak means:
  - writing a new adapter;
  - exporting and importing users, identity-provider settings and client
    registrations;
  - running both in parallel during the changeover.

  Users sign in once more; local-account users may need to reset a password
  or re-enrol a passkey.

**13. Audit:** every identity event is written to the audit log (ADR-038):
login, failure, role change, provisioning, token issue, key creation,
break-glass use, and change of identity-provider settings.

**14. Across Coordinators** (ADR-040): users stay in their home Coordinator.
No user database is replicated. When a request is forwarded to a peer
Coordinator:
1. the home Coordinator issues a short-lived signed assertion of the user and
   their scopes, following the OAuth identity-chaining pattern (token
   exchange, RFC 8693, then a JWT grant, RFC 7523);
2. the peer exchanges the assertion for its own short-lived token and applies
   its own policy.

Deprovisioning at home takes effect across the federation at the next token
expiry, at most 5 minutes.

### Consequences

- The Coordinator can pass the identity section of an enterprise security
  review, and can answer "how fast does a removed user lose access" with a
  number.
- Users sign in with their own Microsoft, Google or Okta account, with their
  own MFA, passkeys and conditional-access rules. NETTRADES never sees their
  passwords.
- AI clients can sign in for every customer, whatever identity provider the
  customer uses.
- Odoo's user table stops being an identity source, completing ADR-020 for
  `person`.
- **Cost:**
  - Keycloak needs memory: about 0.6 GB idle in third-party tests, sized at
    1,250 MB with caches. The container limit is 1–2 GB. It also starts more
    slowly than the other services (reported 30–60 seconds).
  - This raises the Coordinator's minimum memory (ADR-036). A single user
    runs only a NODE (ADR-025) and is not affected.
- Keycloak's security releases are frequent: 26.7.1 alone fixed 12 CVEs.
  Patching within days is an operational commitment.
- CIMD in Keycloak is experimental. Its configuration is reviewed at every
  Keycloak upgrade.
- Identity is security-critical. Every change is Agent Workflow 3, with tests
  for each flow, including deprovisioning, token revocation, tenant pinning
  and audience checks.

### Alternatives considered

- **Built-in accounts, with the Coordinator as its own OAuth server** (Authlib
  or django-oauth-toolkit). Rejected:
  - NETTRADES would own the password store, the OAuth server, CIMD,
    resource indicators, consent and token lifecycle;
  - Authlib has no built-in CIMD, Protected Resource Metadata or resource
    indicators;
  - self-built SAML has a poor record (GitLab CVE-2024-45409; pysaml2
    signature wrapping through 7.5.5).
- **The customer's identity provider as the only authorization server
  ("direct mode").** Rejected as the default, because Entra and Google cannot
  register AI clients. Possible later as an advanced option (Decision 2).
- **Dex.** Rejected: no CIMD or Dynamic Client Registration; its SAML
  connector is marked unmaintained; local users are for testing only.
- **authentik** (Python). Not chosen now:
  - no CIMD (request open), and client registration needs a bearer token;
  - several 2026 authentication bypasses, one rated 9.8;
  - in one test, slower logins and more memory than Keycloak.

  It is the main candidate if Keycloak has to be replaced.
- **Zitadel.** Not chosen: AGPL; CIMD not merged; an October 2026 cluster of
  authentication bypasses. It is the lightest in memory.
- **Ory Hydra and Kratos.** Not chosen: CIMD is only in the paid Enterprise
  edition; organisations, SAML and SCIM need the Ory Enterprise License.
- **Odoo as identity provider.** Rejected:
  - Odoo Community cannot be one without a paid third-party module (OPL-1),
    bought again for every Odoo version;
  - that would reproduce the upgrade burden this platform is leaving behind
    (ADR-020, ADR-011).
- **A hosted identity service run by NETTRADES.** Rejected: a Coordinator
  must work with no NETTRADES cloud (ADR-028).

### Exit criterion

A Coordinator is connected to Entra ID, to Google Workspace, and to local
accounts.
- Users sign in through Keycloak with each of them. A user from another Entra
  tenant is refused (tested).
- A user removed in Entra loses access within one access-token lifetime after
  the next sync, including API keys and MCP tokens (tested).
- An MCP client (Claude Code or VS Code) authorizes through Keycloak with
  CIMD. A token for another audience is refused (tested).
- The Launcher signs in through the system browser. No administrator
  credential exists on the NODE.
- Every role is enforced on every public route (tested).
- The audit log records each event.
- A Keycloak upgrade runs through the updater with a snapshot, and a forced
  failure restores it.

### References

- RFC 7643 (SCIM core schema) and RFC 7644 (SCIM protocol): https://www.rfc-editor.org/rfc/rfc7644
- RFC 8252 (OAuth 2.0 for native apps): https://www.rfc-editor.org/rfc/rfc8252
- RFC 9728 (OAuth 2.0 Protected Resource Metadata): https://datatracker.ietf.org/doc/html/rfc9728
- MCP 2026-07-28 authorization: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/index
- MCP security best practices (token passthrough): https://modelcontextprotocol.io/docs/latest/tutorials/security/security_best_practices
- MCP Enterprise-Managed Authorization: https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization
- Keycloak as MCP authorization server: https://www.keycloak.org/securing-apps/mcp-authz-server
- Keycloak identity assertion JWT grant: https://www.keycloak.org/securing-apps/identity-assertion-jwt-authorization-grant
- Keycloak in containers (memory): https://www.keycloak.org/server/containers
- Keycloak bootstrap admin: https://www.keycloak.org/server/bootstrap-admin-recovery
- Keycloak SSRF issues in CIMD: https://github.com/keycloak/keycloak/issues/50529, https://github.com/keycloak/keycloak/issues/53812
- Entra without Dynamic Client Registration: https://techcommunity.microsoft.com/blog/azuredevcommunityblog/building-mcp-servers-with-entra-id-and-pre-authorized-clients/4508453
- Entra: migrate off email claims (nOAuth): https://learn.microsoft.com/en-us/entra/identity-platform/migrate-off-email-claim-authorization
- Microsoft Graph delta query: https://learn.microsoft.com/en-us/graph/delta-query-overview
- Identity provider comparison (third-party test; verify): https://computingforgeeks.com/keycloak-vs-authentik-vs-zitadel-vs-authelia/
- LM Studio Enterprise SSO: https://lmstudio.ai/enterprise
- Security-questionnaire identity items (vendor source; verify): https://ssojet.com/blog/sso-scim-security-questionnaire-answers

---

<a id="adr-035"></a>
## ADR-035 — Release integrity, vulnerability handling and the Cyber Resilience Act

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: every image has a version and a digest (#549), workflow actions are pinned (#194), updates install only with a valid signature (#193, #551), and vulnerabilities are reported as `SECURITY.md` says. To come with the first release (#639): SBOMs, build provenance, signed installers for Windows and macOS, and support periods.

> **The rule in one line:** Everything shipped is signed with keys that can't be exported; vulnerabilities are handled to the Cyber Resilience Act's timelines.
>
> **Change accepted (2026-12-18):** Each release publishes its publisher certificate and the hash of every executable, including the bundled engines, so IT can allow NETTRADES in application control (for example AppLocker or WDAC) and in endpoint protection by publisher rather than file by file.

### Context

ADR-026 requires signed installers and forbids `:latest` in production. The
repository (2026-12-16) doesn't yet meet that:

- **Mutable image tags:** `deploy/docker/docker-compose.yaml` uses **8
  `:latest` images** (including `prometheus`, `grafana`, `alertmanager`,
  `node-exporter`, `unsloth/unsloth` and `postgres-exporter`), and **no image
  is pinned by digest**.
- **No supply-chain evidence:** `release.yml` signs Windows and macOS
  installers with a `.pfx`/`.p12` held in repository secrets (`CSC_LINK`), but
  produces no SBOM, no build provenance and no image signatures.
- **No reporting channel:** `SECURITY.md` asks for reports but names no
  channel or response time. GitHub private vulnerability reporting is
  **enabled** on the repository but isn't mentioned.
- **Updates off:** Dependabot security updates are **disabled**.
- **Backlog:** dozens of open Dependabot alerts (#69) and a lint backlog
  (#42, #67).

**Regulation now applies.** The EU Cyber Resilience Act (Regulation (EU)
2024/2847):
- **Since 11 September 2026:** manufacturers of products with digital elements
  sold in the EU must report actively exploited vulnerabilities and severe
  incidents through ENISA's Single Reporting Platform: an early warning within
  **24 hours** and a notification within **72 hours**. Fines are up to €15 m or
  2.5 % of worldwide turnover.
- **From 11 December 2027:** the essential requirements apply, including
  documented vulnerability handling, a defined support period and a
  machine-readable SBOM.

NETTRADES ships installable software to EU users, so the reporting duty
applies **now**. The dates come from law-firm and vendor summaries; check
them against the Regulation and the Commission's guidance.

**What tooling exists:**
- GitHub artifact attestations (Sigstore) give SLSA v1.0 Build Level 2 on
  GitHub-hosted runners, and Level 3 when signing is isolated in a reusable
  workflow. They are free for public repositories, which this one is.
- Microsoft's cloud code-signing service (Azure Artifact Signing, GA January
  2026) issues public-trust certificates to organisations in the UK, EU, US
  and other listed countries, with no key file to manage. Microsoft states
  that OV and Artifact Signing are equivalent for SmartScreen reputation, and
  that EV no longer buys SmartScreen trust.
- electron-builder 27 verifies Windows updates against the signing publisher
  name and **fails closed** when it's missing (security review item V1).

### Decision

1. **Everything shipped is signed, with no exportable keys:**
   - **Windows:** Azure Artifact Signing (cloud, no key file), or an OV
     certificate on a hardware token or cloud HSM. The `.pfx` in repository
     secrets is retired. `win.verifyUpdateCodeSignature` stays on, with
     `publisherName` set; it lists both names during certificate rotation.
   - **macOS:** Developer ID, plus notarisation (ADR-026).
   - **Linux:** detached signatures for the `.deb` and AppImage, plus
     attestations.
   - **Engines and modules:** signed by the release pipeline (ADR-023,
     ADR-033).
   - **Container images:** signed (Sigstore/cosign or GitHub attestations).
2. **Pinned by digest.** Every image in the Coordinator stack is referenced by
   digest, with the tag kept only as a comment. A CI check fails on `:latest`
   or on any unpinned image.
3. **SBOMs.** CycloneDX SBOMs for the NODE bundle, the Launcher, each
   container image and each SDK, attached to every release and to its
   attestation.
4. **Build provenance.** Release artefacts are built only in CI, from a tag,
   with SLSA provenance (GitHub artifact attestations; Level 3 via a reusable
   signing workflow). Nothing released is built on a developer machine.
5. **Vulnerability handling:**
   - **Intake:** GitHub private vulnerability reporting plus a monitored
     security email. Both are named in `SECURITY.md`, with acknowledgement
     within 3 working days.
   - **Fix targets**, from report or alert: critical 7 days, high 30 days,
     medium 90 days. An exception needs a documented reason and an expiry.
     These apply to shipped components. Build-only tooling is tracked, but
     can wait for the next upstream release.
   - **CRA reporting:** a written runbook covers the 24-hour and 72-hour
     reporting duty, with a named owner and a deputy.
   - **Advisories:** published as GitHub security advisories with CVEs
     (GitHub is a CNA).
   - **Dependabot security updates** are enabled.
6. **Support periods.** Each NODE and Coordinator release line has a published
   support period (ADR-026 versioning); security fixes are provided for it.
7. **Independent testing.** An external penetration test before the first
   enterprise Coordinator release (roadmap M3), then yearly.

### Consequences

- Customers can verify what they run, which is part of what "sovereign"
  should mean.
- The CRA reporting duty is met in practice, not just on paper.
- Release engineering takes real effort: signing identities, attestations, a
  digest-update bot for images, and a support-period commitment.

### Alternatives considered

- **Signing installers only.** Rejected: images and engines can carry a
  compromise just as well.
- **Keeping the `.pfx` in repository secrets.** Rejected: an exportable key
  can be copied without trace.
- **An EV certificate for SmartScreen.** Rejected: Microsoft says EV no longer
  provides SmartScreen trust.

### Exit criterion

For any release, a customer can:
- verify the signature of every artefact;
- read its SBOM and provenance.

In addition:
- No image is referenced by a mutable tag.
- `SECURITY.md` names the reporting channels and response times.
- The open-alert dashboard shows no shipped critical or high finding older
  than its target.
- The CRA reporting runbook has been tested once in a dry run.

### References

- EU CRA reporting obligations (European Commission): https://digital-strategy.ec.europa.eu/en/policies/cra-reporting
- EU CRA dates (secondary): https://cms.law/en/esp/legal-updates/ready-respond-report-the-cyber-resilience-act-s-reporting-regime-is-here, https://www.skadden.com/insights/publications/2026/09/get-ready-reporting-faqs-and-checklist
- GitHub artifact attestations and SLSA levels: https://docs.github.com/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds, https://github.blog/enterprise-software/devsecops/enhance-build-security-and-reach-slsa-level-3-with-github-artifact-attestations/
- Azure Artifact Signing GA: https://techcommunity.microsoft.com/blog/microsoft-security-blog/simplifying-code-signing-for-windows-apps-artifact-signing-ga/4482789
- Azure Artifact Signing eligibility: https://learn.microsoft.com/azure/artifact-signing/quickstart
- Windows code-signing options and SmartScreen: https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options
- electron-builder Windows signing: https://www.electron.build/docs/features/code-signing/code-signing-win
- electron-builder update verification: https://www.electron.build/docs/features/security
- GitHub private vulnerability reporting: https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configuring-private-vulnerability-reporting-for-a-repository

---

<a id="adr-036"></a>
## ADR-036 — Coordinator operations: install tiers, high availability, recovery and air-gap

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: the single-server setups, backups with a check and a restore, the recovery kit (#235), `doctor.sh`, and the updater with a way back (#551). To come: more than one server and Kubernetes (#591), a file store that several servers share (#554), the offline bundle and new major versions of PostgreSQL (#11), and more dashboards (#610).

> **The rule in one line:** Coordinator install tiers (single host, high availability, Kubernetes), with tested recovery and air-gapped installs.
>
> **Change accepted (2026-12-18):** A **small** profile for offices: no monitoring stack by default (a status page instead), Valkey only on the high-availability tier, speech and training services off; a published memory budget per profile; and the NODE host-safety limits (ADR-046) applied to the Coordinator's containers.

> **Change accepted (2026-12-26, with ADR-053):** For the high-availability tier, Patroni and `pg_auto_failover` are both tried with a test that kills servers, before one is chosen. `pg_auto_failover` had its last release in April 2025 and can't fail over while its monitor is down; Patroni is released regularly and is the usual choice without Kubernetes. The tier needs **three** computers, of which the third can be small, because two alone can't tell a failed partner from a broken line. The database's log is saved all the time for the 15-minute target, behind NETTRADES' own backup commands, so the tool can change. The trial counts how many confirmed transactions are missing afterwards, not only the time: a limit on how far a replica may be behind doesn't protect them, so the tier confirms a transaction only when a second server has it. A server never takes over when it can't be told how far it is behind, or when the numbers contradict each other.

> **Change accepted (2026-12-26, issues #669 and #670):** **The Coordinator can move, and it survives the loss of its computer.** (a) It moves to a better computer in one guided step, with its people, settings, data and keys, and no NODE joins again. The old one stays stopped and unchanged until the new one works. (b) Encrypted copies are kept on other computers. The administrator decides where: a data centre, chosen computers, or NODEs that stay on. With the rule "only the places I name", nothing is copied anywhere else, by any way of making a backup. Settings, accounts and keys can have stricter places than documents and conversations. (c) The places can't read the copies. The key is in a recovery kit that a person keeps outside the platform. Without the kit nobody can restore the copies. (d) A person decides that another computer becomes the Coordinator. Nothing is promoted by itself, except on the high-availability tier, where three computers decide by majority. (e) After a move or a recovery the former installation is no longer in force, and NODEs ignore it if it appears again. After a loss or theft, all keys are made new. (f) Settings are copied within minutes of a change. The 24 hours of the table below stay the target for documents and conversations.

### Context

The Coordinator is one Docker Compose stack on one host. On `main` it defines
22 services, including Traefik, PostgreSQL 16 (pgvector), Valkey, Odoo,
`langgraph-server`, `nettrades-ui`, `odoo-proxy`, Dynamo, llama.cpp, the
monitoring stack and OpenBao 2.7.3 with an unseal sidecar.

`scripts/backup.sh`, `scripts/restore.sh` and `scripts/verify-deployment.sh`
exist. Open issues cover:
- upgrade with rollback (#11);
- `status` and `doctor` commands (#12);
- scheduled backups (#13);
- the install root (#14);
- the upgrade mechanism (#15).

An organisation that makes NETTRADES its AI engine needs it to survive a host
failure and to be restorable within a known time. Sovereign, government and
regulated customers often require installs with no internet access, notably in
the Gulf, where Saudi Arabia's PDPL and cloud regulations impose strict
residency requirements.

**Building blocks:**

- **PostgreSQL:**
  - `pg_auto_failover` (a monitor plus a primary and a secondary) is the
    simplest high-availability option outside Kubernetes;
  - Patroni with etcd is the most widely used, but harder to operate well;
  - CloudNativePG is Kubernetes-only.
- **OpenBao:** has supported integrated Raft storage for high availability
  since 2.5. The current release line is 2.7.x.
- **Valkey:** supports replicas and Sentinel failover.

### Decision

Three supported install tiers, from one codebase:

| Tier | For | Shape |
|---|---|---|
| **Single host** | a team, a pilot | today's Compose stack on one host |
| **High availability** | production | 2 or more stateless API/worker hosts behind a load balancer; PostgreSQL with `pg_auto_failover` (monitor + primary + secondary); Valkey with a replica and Sentinel; OpenBao Raft on 3 nodes |
| **Kubernetes** | large organisations | Helm chart, PostgreSQL via CloudNativePG; built when a customer needs it |

Operational commitments for every tier:

- **Upgrades** follow ADR-026: versioned images by digest (ADR-035),
  migrations before start-up, one command, and a **tested rollback** (#11,
  #15).
- **Backups:**
  - scheduled and encrypted (restic, ADR-014);
  - **restore-tested automatically every week** into a scratch environment,
    with the result reported in `status`.
  - Targets:

    | Tier | RPO | RTO |
    |---|---|---|
    | Single host | 24 h | 4 h |
    | High availability | 15 min | 30 min |
- **Operator commands:** `status`, `doctor`, `backup`, `restore`, `upgrade`,
  and `support-bundle` (redacted logs and configuration for support) (#12).
- **Air-gapped install:** a signed offline bundle installs and upgrades with
  no internet access. It contains images by digest, NODE engines, the models
  the customer chose, SBOMs and attestations.
- **Observability:** Prometheus metrics, alert rules and Grafana dashboards
  ship with the stack. Alert routing (Alertmanager receivers) is configured
  during install, not left empty.
- **Data residency:** every external endpoint the Coordinator can call (HUB,
  federation peers (ADR-040), model downloads, opt-in external APIs) is listed
  in one place and can be turned off. With all of them off, the Coordinator makes no outbound
  connections.

### Consequences

- The HA tier depends on the stateless-worker design planned for `src/core/`
  (Phase 1 and Phase 3) and on connection pooling (#30).
- Compose stays the reference deployment. The Kubernetes tier waits until a
  customer needs it.
- Restore testing costs compute every week. It's the only evidence that
  backups work.

### Alternatives considered

- **Patroni for the HA tier.** Not rejected; it's the alternative if
  `pg_auto_failover` proves insufficient. Its etcd dependency adds a third
  clustered system to operate.
- **HA only via Kubernetes.** Rejected: many on-premise customers don't run
  Kubernetes.

### Open questions for the maintainer

- The RPO and RTO targets above are proposals.
- Install root (#14) and upgrade mechanism (#15). This ADR assumes
  `/opt/nettrades` and versioned images by digest.

### Exit criterion

- On the HA tier, killing any single host during a load test fails only the
  requests in flight on that host.
- The weekly restore test passes within the RTO.
- An air-gapped virtual machine installs and upgrades from the offline bundle
  alone.
- With external endpoints turned off, no outbound connection is observed.

### References

- PostgreSQL HA options compared: https://www.akamai.com/cloud/guides/comparison-of-high-availability-postgresql-solutions/
- Patroni (Percona): https://www.percona.com/blog/patroni-the-key-postgresql-component-for-enterprise-high-availability/
- OpenBao 2.7 release notes: https://openbao.org/community/release-notes/2-7-0/
- OpenBao 2.5 (Raft): https://openbao.org/docs/release-notes/2-5-0/
- Saudi cloud data residency (Morgan Lewis): https://www.morganlewis.com/ja/blogs/sourcingatmorganlewis/2026/03/saudi-arabia-cloud-compliance-part-1-data-residency-and-contractual-expectations
- GCC regulatory divergence (Stephenson Harwood): https://www.stephensonharwood.com/insights/one-region-multiple-regimes-regulatory-divergence-in-gcc/

---

<a id="adr-037"></a>
## ADR-037 — The HUB and its marketplaces

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: the data classes, which limit where a request may go (#250), and the NODE's check whether a computer can be sold (#210). To come: the HUB itself (#630) and its marketplaces: capacity (#201, #203, #212, #292), experts (#291) and agents (#430).

> **The rule in one line:** The HUB is a separate service with the marketplaces; it never holds money, and work reaches it only within its data class.
>
> **Change accepted (2026-12-18):** (a) Two listing types: **reserved** (a fixed amount for a fixed period, with a service level, never reclaimed) and **interruptible** (cheaper, reclaimed when the seller's own demand returns; the buyer's next request goes elsewhere, and a request in progress finishes or fails loudly). (b) A data-processing agreement is part of every listing, because the seller processes the buyer's data. (c) Placement never buys from the same organisation's own listing (ADR-045). (d) Buying from the marketplace needs Hybrid Mode or Cloud (ADR-045 decision 8). Selling spare capacity is a separate choice of the administrator, off by default and possible in any mode, because none of the organisation's own data leaves. (e) Selling is limited to what the sandbox can protect: security and data privacy come before selling, and where they can't be guaranteed, nothing is sold. Buyers' work always runs in a gVisor sandbox, with no weaker fallback. gVisor runs on Linux, and runs GPU work only on NVIDIA GPUs whose driver version it supports, so only Linux computers with NVIDIA GPUs on a tested list, or with no GPU, can be sold. Windows and macOS computers, other GPUs, computers people use, and computers whose state can't be verified by measured boot are never sold. A computer serves the seller or buyers, never both at once: before it is sold, the seller's work on it stops and the seller's data is cleared from it, and before it goes back to the seller's own work, it is cleaned and its state is verified. Within those limits, it can be sold at any time the administrator chooses, in a fixed window or whenever capacity is spare, and the seller's own work always comes first. Requests to catalogue models are sold first. Batch and fine-tuning work comes later, only in containers that NETTRADES builds and signs; buyers bring model weights and data, and their own container images and code are never run. Sold work has no route to the seller's internal network. Design and build: #201. (f) Data residency applies to the marketplace too. Each listing records where its machines are (country and site) and the seller's jurisdiction, and NETTRADES verifies the location before the listing can take jurisdiction-restricted work. A request carries the buyer's allowed jurisdictions (ADR-040 decision 7), and the HUB places it only on listings inside them; otherwise it waits or fails loudly. The buyer's Coordinator checks each placement against its allowed jurisdictions before it sends any content. Relays, logs and metering for a request stay inside the same boundary or carry no readable content. The buyer's administrator sets the allowed jurisdictions per organisation, workspace and data class, and the marketplace isn't used until they are set. Design and build: #203. (g) For confidential work, the site's certification counts too. NETTRADES keeps a catalogue of standards, such as ISO standards, national sovereign-cloud standards and security standards. Each listing records its site's certifications, with the issuer, scope and expiry, and NETTRADES verifies them before the listing can take work that requires them; an expired, withdrawn or unverified certification takes none. The buyer's administrator sets the accepted regions and standards per organisation, workspace and data class. For `trusted-provider` and `confidential-provider` work, the person asking for the work chooses a region and a standard from what that policy allows, and can only narrow it; for `shareable` work they choose nothing and the policy applies. The HUB places the work only on listings that match both, otherwise it waits or fails loudly, and the buyer's Coordinator checks the placement before it sends any content. Design and build: #212. Open question for the maintainer: whether ADR-016's free grant to education covers selling capacity commercially.

### Context

The HUB (ADR-006, ADR-031) holds the cross-tenant services: federation,
accounts, and two marketplaces, one for GPU capacity and one for human experts
("Ask Someone").

The marketplace logic currently lives in Odoo modules:
- `nettrades_gpu_admin`: credits, pricing, token economics, sharing schedules;
- `nettrades_ask_someone`: expert sessions, agreements and an `escrow.hold`
  model;
- the `gpu_marketplace_agent` and `ask_someone_agent` in `src/core/agents/`.

Several `nettrades_gpu_admin` views are marked "do not enable" in
`COMPONENT-MAP.md`. ADR-020 and ADR-028 say the HUB has no Odoo and its own
identity namespace.

**The sovereignty problem.** Running an organisation's data on someone else's
GPU is not sovereign unless the organisation chose it knowingly.
- Consumer GPUs offer no isolation from their owner.
- NVIDIA's confidential computing (Hopper and Blackwell data-centre GPUs,
  attested through NVIDIA's attestation service, with an overhead NVIDIA puts
  at about 2–5 %) is offered by several cloud providers. It can protect a
  workload from the provider. It doesn't exist on consumer GPUs.

**The money problem.**
- **A licensed provider can carry the licensing burden.** Stripe states that
  platforms using Stripe Connect don't receive funds owed to sellers, so they
  avoid needing a payment licence; Stripe itself holds money-transmitter and
  e-money licences.
- **The platform can still be caught.** Stripe also warns that a platform that
  collects and distributes funds itself may be a money transmitter in some
  jurisdictions.

Escrow-style holds therefore need legal advice in each target jurisdiction.

### Decision

1. **The HUB is a separate service and deployment**, not Odoo and not part of
   the Coordinator. It has its own repository or top-level directory, its own
   database and its own release cycle. It talks to Coordinators only through a
   versioned federation API, with ADR-032's rules.
2. **Data classification decides where work may run.** Each workload is tagged
   by the tenant's policy:

   | Class | May run on |
   |---|---|
   | `network` (default) | NODEs of this Coordinator's network only |
   | `organisation` | NODEs of any federated Coordinator of the same organisation, within the residency rules of ADR-040. Never sent to the HUB as content |
   | `confidential-provider` | marketplace capacity from verified data-centre providers with **attested confidential-computing GPUs**, under a data-processing agreement |
   | `trusted-provider` | marketplace capacity from verified data-centre providers under a data-processing agreement |
   | `shareable` | any marketplace capacity, including consumer GPUs |

   `network` and `organisation` together are the **sovereign** classes. The
   Coordinator enforces the tag before any request leaves its network. The
   HUB never receives the content of sovereign work. When it relays traffic
   between Coordinators (ADR-040), it forwards only end-to-end encrypted
   packets it can't decrypt. Fail-loud routing
   (ADR-007) applies: a request never moves to a less trusted class without
   the tenant's policy allowing it.
3. **NETTRADES never holds customer funds.** Payments, holds, payouts, tax
   collection and seller identity checks go through a licensed marketplace
   payments provider. NETTRADES stores references and states, never money.
   Before launch in each country, legal advice confirms the flow doesn't make
   NETTRADES a money transmitter there.
4. **Provider trust tiers:**
   - verified data centre with confidential computing;
   - verified data centre;
   - verified individual;
   - unverified.

   Reputation, measured throughput and uptime are recorded per provider.
5. **Expert marketplace** (stage D of the expert loop, ADR-039):
   - experts are identity-verified, with conflict-of-interest checks and
     per-field reputation;
   - each engagement has a contract covering scope, confidentiality,
     liability, pay, and a licence to use the expert's answer for training
     the asking organisation's models;
   - the expert sees only content whose data class allows it, or that the
     requesting user explicitly shares for that question. Each share is
     audited (ADR-038), and sovereign-class content never leaves;
   - the expert's answer returns to the asking organisation's Coordinator
     and enters its loop like an internal review;
   - engagement terms follow the labour law of the expert's country.
     Misclassification and unpaid time are known legal risks in
     expert-data work.
6. **The Odoo marketplace modules are frozen as prototypes.** They get no new
   features. Their logic is ported, split by where it belongs:
   - **to the HUB** (roadmap M6): payments, escrow, pricing, token economics
     and the expert and GPU directories;
   - **to the Coordinator** (roadmap M3 and M4, ADR-039): review,
     reputation, datasets and training. These hold an organisation's own
     data, so they stay with it.

### Consequences

- The marketplace can't undermine the sovereignty promise by default.
- Regulatory exposure for money is pushed to a licensed provider by design.
- The HUB is a large new build. It starts after the NODE and the enterprise
  Coordinator milestones.

### Alternatives considered

- **Building the marketplaces in Odoo.** Rejected: contradicts ADR-020 and
  ADR-028, and ties the HUB to Odoo's release cycle.
- **Allowing any workload on any GPU.** Rejected: it breaks the core promise.
- **NETTRADES-held escrow.** Rejected: it needs licences in most
  jurisdictions.

### Open questions for the maintainer

- Which payments provider, and which countries first.
- Whether `confidential-provider` should be offered at launch, or once a
  partner with confidential-computing GPUs is signed.

### Exit criterion

- A tenant marks a workload `shareable`. It runs on a marketplace GPU, and the
  provider is paid through the payments provider.
- A `network` or `organisation` workload from the same tenant is provably
  never sent to the HUB as content (tested, and visible in the audit log).
- Sharing between Coordinators of the **same** organisation is federation
  (ADR-040), not the marketplace. It involves no payments.

### References

- NVIDIA confidential computing on Blackwell and Hopper: https://docs.nvidia.com/nvidia-secure-ai-with-blackwell-and-hopper-gpus-whitepaper.pdf
- NVIDIA confidential computing deployment partners: https://blogs.nvidia.com/blog/confidential-computing-model-builders-infra/
- NVIDIA attestation and performance (vendor): https://developer.nvidia.com/blog/hardware-rooted-ai-security-that-wont-slow-you-down/
- Stripe on PSD2 and marketplaces: https://stripe.com/en-cz/guides/how-psd2-impacts-marketplaces-and-platforms
- Stripe Connect licences: https://stripe.com/us/connect/features
- Stripe on embedded marketplace payments (money-transmitter caution): https://stripe.com/resources/more/embedded-payments-for-online-marketplaces

---

<a id="adr-038"></a>
## ADR-038 — Compliance, audit and data governance

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: one audit view of every administrator's change (#275), how long event records are kept (#277), and fairness checks of the models (#276). To come: a record that shows when it was changed, and that can be handed over (#621); the record of what leaves the installation (#623); the rules for conversations (#622).

> **The rule in one line:** One audit log, data governance and AI governance on the Coordinator; product telemetry is opt-in.

### Context

"Sovereign AI for autonomous enterprises" is a compliance promise as much as a
technical one.

**What exists** (`init-infra.sql`): `nettrades_secrets_audit`,
`nettrades_admin_audit` and `nettrades_egress_audit`. None is tamper-evident.
There's no audit export, no retention policy, and no product telemetry (the
only "telemetry" in the code is GPU telemetry).

**The regulatory picture, December 2026** (from secondary sources; verify
against the official texts):

- **EU AI Act:** Regulation (EU) 2026/1744 (the "Digital Omnibus", in force 27
  July 2026) moved the high-risk obligations, including deployers' duties
  under Article 26, from 2 August 2026 to **2 December 2027** (Annex III
  systems) and **2 August 2028** (Annex I systems). The text of Article 26 is
  unchanged. It covers:
  - use according to instructions;
  - human oversight;
  - monitoring;
  - keeping logs;
  - informing workers;
  - suspending use and informing the provider when a risk is found.

  NETTRADES customers who build high-risk uses on the platform are deployers,
  and the platform must make these duties easy to meet.
- **UK:** no comprehensive AI bill. The Data (Use and Access) Act 2025 has
  reformed UK GDPR, including its automated-decision-making provisions, which
  are now in force.
- **Gulf:**
  - Saudi Arabia enforces its PDPL actively, with strict data-residency rules
    for cloud workloads and government data;
  - the UAE requires confidential government data and its keys to stay in the
    country.
- **Certification:** SOC 2 is usually expected first by North American buyers.
  ISO/IEC 27001 is expected by UK, EU and international buyers, who often won't
  accept SOC 2 instead.

**Audit-log design practice:**
- hash-chain each row to the previous one;
- serialise writes per chain;
- anchor periodic signed checkpoints outside the database (for example
  write-once object storage);
- run a verification job.

A hash chain alone doesn't stop someone who controls the database from
rewriting the whole log, so the external checkpoints matter.

### Decision

1. **Audit log:**
   - **What it records:** identity (ADR-034), administration, policy, secret
     access, NODE enrolment, agent runs, tool calls that change external
     systems, expert reviews, training-dataset builds, training jobs, model
     promotions and rollbacks (ADR-039), and **every request forwarded to
     another Coordinator** (with
     the peer, both jurisdictions, the data class and the policy rule that
     allowed it). These forwarding records are the organisation's evidence
     for cross-border transfer compliance (ADR-040).
   - **Tamper evidence:**
     - hash-chained per tenant, with writes serialised by an advisory lock;
     - a signed checkpoint of the chain head written hourly to write-once
       storage outside the database;
     - a verification job that recomputes the chain daily and alerts on any
       break.
   - **Export** to SIEM tools via syslog and OpenTelemetry logs, plus a pull
     API. Exported records carry the chain hash, so the export can be checked
     against the source.
   - **Retention:** configurable, default 12 months. That's longer than the
     minimum log retention commonly cited for AI Act deployers.
   - **Writes never block inference:** they're asynchronous with a bounded
     queue, and fail loudly if the queue overflows.
2. **Data governance on the Coordinator:**
   - data classification (ADR-037);
   - retention and deletion per data type;
   - per-subject export and erasure of personal data. Erasure also removes
     the subject's items from future training datasets (ADR-039);
   - training data: consent and objection flags per item, and a redaction
     step before an item enters a dataset;
   - the data-residency switches in ADR-036.
3. **AI governance:**
   - **Every agent run records** the model and version, the prompt-template
     version, the tools called, the data sources retrieved and any human
     approvals, so a decision can be explained afterwards.
   - **Human approval:** high-impact tools require an approval step,
     configurable per tool.
   - **Model lineage:** every fine-tuned model version records its base
     model and licence, its training dataset, its evaluation results, the
     training compute used, and who promoted it (ADR-039). This answers the
     AI Act question of whether a modification made the organisation a
     model provider.
   - **AI Act mapping:** a published document maps these features to Article
     26 deployer duties (ready before 2 December 2027) and to UK GDPR's
     automated-decision-making rules.
4. **Certification path:**
   - NETTRADES (the company and the HUB service) pursues **ISO/IEC 27001
     first**, because the company is UK-based and its first markets are the
     UK, EU and Gulf;
   - then **SOC 2 Type II** when North American enterprise sales begin.
   - The on-premise products ship the evidence customers need for their own
     audits.
5. **Product telemetry is opt-in.** It's anonymous, documented field by field,
   and never includes prompts, outputs, file names, document contents or model
   inputs. The NODE and the Coordinator work fully with it off, and it's off
   by default in air-gapped installs.

### Consequences

- Compliance becomes a feature customers can demonstrate, not a document.
- Tamper-evident audit adds storage, a verification job and external
  checkpoint storage.
- The AI Act mapping has a fixed deadline (2 December 2027 for Annex III
  deployers), which the roadmap reflects.

### Alternatives considered

- **Plain append-only tables.** Rejected: anyone with database access could
  alter history undetected.
- **SOC 2 first.** Not rejected. It's the right first choice if North America
  becomes the first enterprise market.

### Exit criterion

- From an export alone, an auditor can reconstruct who did what, with which
  model, data and approval, for any agent action in the last year.
- Altering any past audit row is detected by the next verification run.
- The published telemetry schema matches what is actually sent (tested).

### References

- EU AI Act Digital Omnibus deferral (DLA Piper): https://knowledge.dlapiper.com/dlapiperknowledge/globalemploymentlatestdevelopments/2026/The-Digital-AI-Omnibus-Proposed-deferral-of-high-risk-AI-obligations-under-the-AI-Act
- Article 26 deployer obligations after the Omnibus (secondary): https://dotwork.com/post/eu-ai-act-deployer-obligations
- UK AI regulation status (Osborne Clarke): https://www.osborneclarke.com/insights/regulatory-outlook-may-2026-artificial-intelligence
- UK AI regulation status (Lewis Silkin): https://www.lewissilkin.com/insights/2026/09/14/ai-judgment-day-on-the-horizon-while-uk-lawmakers-play-catch-up
- Saudi PDPL proposed amendments (Akin Gump): https://www.akingump.com/en/insights/alerts/saudi-data-and-ai-authority-proposes-amendments-to-implementing-regulations-of-the-pdpl-10-key-proposed-changes
- SOC 2 vs ISO 27001 by market (Vanta): https://www.vanta.com/downloads/iso-27001-vs-soc-2-which-standard-is-right-for-my-startup
- Hash-chained audit logs (design notes, secondary): https://appmaster.io/blog/tamper-evident-audit-trails-postgresql, https://dev.to/mmdverse/why-your-audit-log-needs-a-hash-chain-3loo

---

<a id="adr-039"></a>
## ADR-039 — Focus: the core path, the expert loop, and what is parked

**Date:** 2026-12-16 (revised 2026-12-16 and 2026-12-18)
**Status:** **Accepted — revised (2026-12-18)**
**Implementation (2026-12-26):** Built: stage A: an expert of the organisation is asked, the answer is reviewed, and colleagues find it later (#238); and the gate that a new model must pass (#521). To come: training on the organisation's own computers (#239), and experts on the HUB (#291).

> **The rule in one line:** Work on the core path and the expert loop first; the loop runs on the organisation's own computing in every operational mode; other features are parked.

> **Change accepted (2026-12-26, #640):**
> - **Medical and legal questions.** When the check before such a question can't be made, the question isn't answered. The person is told so, and to try again or ask somebody qualified.
> - **Learning from conversations** is off until the organisation turns it on **and** the person agrees. Either can take it back. A rating of an answer isn't an agreement to use its text.

> **Revision note.** The first version parked self-improvement, data
> collection and fine-tuning until M4, and put "Ask Someone" with the other
> marketplaces in M6. That misread the product. The loop **AI answer →
> expert review → better model** is what sets NETTRADES apart, so it is now
> core and delivered in stages. The recruitment, freelance and
> lead-generation agents are kept for rework, not archived.

> **Revision note (2026-12-18).** Made explicit that an organisation trains
> its own models on its own data in **every operational mode, including
> 100% Sovereign AI**. The loop needs no HUB, no external provider and no
> opt-in: less experienced staff ask more experienced colleagues, and the
> colleagues' answers improve the organisation's own model. Added, after a
> review of the research (References):
> - approved answers are used through retrieval at once, before any
>   fine-tuning;
> - a trained model is served only to people allowed to see all of its
>   training data;
> - a privacy check in the evaluation gate;
> - rules for the organisation's own experts and for special-category data;
> - how training jobs are scheduled.
>
> The use of an organisation's data for NETTRADES' own models is
> unchanged: Cloud only, with a separate opt-in (ADR-045 decision 10).

### Context

**What NETTRADES is.** A sovereign alternative to Claude and ChatGPT,
running on the organisation's own hardware, with Autonomous Enterprise
Platform features (agents, connectors, governance).

**What sets it apart: the expert loop.**
1. A user can ask for an expert to review an AI answer, or hand the
   question to a human.
2. Experts' corrections and answers become training data.
3. The organisation's model improves from them.

**Inside the organisation first.** The most common case needs nothing from
outside. A member of staff asks the AI; when the answer isn't good enough,
they ask a more experienced colleague from the same screen. The colleague's
answer helps them at once, is there for others who are allowed to see it,
and becomes training data for the organisation's own model. Over time the
model answers more of these questions itself, and the colleagues' time goes
to the harder ones. All of it runs on the organisation's own computing, so
it works in 100% Sovereign AI.

Closed assistants don't learn from an organisation's own experts on its own
hardware. Frontier labs do buy exactly this kind of expert human data, for
post-training and evaluation, from marketplaces such as Mercor, Surge AI and
Scale AI's Outlier. NETTRADES gives each organisation the same loop for its
own model, privately.

**What exists.** Working prototypes, all inside Odoo:

| Module | What it holds |
|---|---|
| `nettrades_ask_someone` | Expert sessions, expert agreements, Stripe escrow |
| `nettrades_good_answer` | Voting, per-field reputation, qualified professionals, `ft.*` datasets and training jobs |
| `nettrades_self_improving` | Loop orchestration, triggers, training pipeline |
| `nettrades_data_collection` | Episodes, feedback, annotations, edge cases |

There are also matching agents in `src/core/agents/`, and the
`self-improving` service, which uses `unsloth/unsloth:latest`.

**Problems with the prototypes:**
- They live in Odoo, contrary to ADR-020 and ADR-037, and they inherit
  Odoo's upgrade burden (ADR-017, ADR-041).
- There's no evaluation gate before a trained model is used.
- There's no consent or deletion model for training data.
- The training image is unpinned.

**The rest of the repository** spans the NODE, the Coordinator, 13 Odoo
modules, the sub-agents in `src/core/agents/` (robotics, vision,
recruitment, freelance, lead generation, GPU management, GPU marketplace,
Ask Someone, Good Answer), ROS 2 and IoT tools, and fairness tooling.

**Adoption still depends on one path being excellent:** install → first
answer → join a Coordinator → connect a business system → automate a
workflow.

### Decision

**1. Core** (worked on now, in roadmap order):
- the NODE and the Coordinator;
- the public contract (ADR-032);
- identity and security;
- the connector layer (`odoo-proxy` and MCP), with ADR-029's transaction
  rules;
- the agent building blocks the contract exposes: tools, approvals, runs
  and retrieval;
- operations and release integrity;
- **the expert loop**, in the four stages below.

**2. The expert loop.** Built on the Coordinator, in its own database with
automatic migrations (ADR-041), not in Odoo. The Odoo modules are frozen as
reference prototypes, and their data model is ported.

| Stage | What | Where | Milestone |
|---|---|---|---|
| **A. Review** | Any answer can be rated. "Ask an expert" routes a question, or an AI answer, to colleagues in the organisation with the `reviewer` role (ADR-034) for its field, by availability, with a time limit and escalation to the next reviewer. They approve, correct or answer it, and the person who asked sees the result in the same conversation. Approved answers enter the organisation's knowledge base at once and are used through retrieval, within their access scope. Per-field reputation, as in Good Answer. | Coordinator | M3 |
| **B. Learn** | Reviewed items become training data: expert answers become supervised examples, and corrected AI answers become preference pairs (the AI's answer versus the expert's). The organisation's model is fine-tuned as LoRA adapters on its own computing, using a training image pinned by digest. Fine-tuning starts once there are enough reviewed items, a threshold the administrator sets: a few hundred to a few thousand good examples are enough to change how a model answers. Fine-tuning teaches the organisation's way of answering; retrieval carries the facts, because models learn new facts poorly from fine-tuning. | Coordinator + NODEs | M4 |
| **C. Prove, then promote** | A new adapter goes live only if it passes an evaluation gate (point 3). It rolls out in stages, and rolling back to the previous adapter is one action. | Coordinator | M4 |
| **D. Outside experts** | The paid expert marketplace (Ask Someone) on the HUB (ADR-037). Its rules are point 5. | HUB | M6 |

**Rules for every stage:**
- **The record kept for each item:**
  - the conversation reference;
  - the model and version;
  - the prompt;
  - the AI answer;
  - the expert's verdict, and their correction or answer;
  - the reviewer;
  - the data class (ADR-037);
  - consent flags.

  It's written to the audit log (ADR-038).
- **Models never change silently** (ADR-007). A fine-tuned model is a new,
  named version (for example `acme-assistant@v3`). Users and routing select
  versions explicitly; promotion and rollback are audited.
- **Sovereign by default.** An organisation's loop data trains only that
  organisation's models, on its own Coordinator. Within an organisation it
  may cross Coordinators only as federation allows (ADR-040).
- **Every operational mode.** Stages A to C run entirely on the
  organisation's own computing (ADR-045 decision 8): its NODEs, GPU
  workers and data-centre servers, and its other Coordinators when the
  administrator has connected them.
  - They work in 100% Sovereign AI, and with no internet connection: the
    base models and the training image (pinned by digest) come from the
    Coordinator's model cache (ADR-048).
  - They need no HUB, no external provider and no opt-in.
  - In Hybrid Mode and Cloud, a training job may use marketplace capacity
    only if the administrator allows it for training, and only for the data
    classes the marketplace tier allows (ADR-037). Sovereign-class data
    trains only on the organisation's own computing.
  - Using an organisation's data for NETTRADES' own models is a different
    matter: Cloud only, with a separate opt-in that is off by default,
    limited to the classes the administrator selects, de-identified and
    audited (ADR-045 decision 10).
- **Access follows the training data.** A fine-tuned model can repeat what
  it learned, so a trained model is served only to people allowed to see
  all the items it was trained on.
  - Each adapter records the access scope of its training items: the
    workspace (ADR-044), the groups and the data classes.
  - The Coordinator checks that scope before a request reaches the adapter,
    outside the model, as a deterministic check. A refusal the model learned
    is not a control.
  - Items with narrower access train separate adapters, or are left out.
  - Retrieval follows the same rule: a user retrieves only answers they may
    see.
- **The organisation's own experts.**
  - The review screen tells reviewers that their answers train the
    organisation's model, and shows them their contributions.
  - Their identity is kept in the audit log and replaced by a pseudonym in
    datasets.
  - Reputation routes questions and credits answers. Using it to appraise
    staff is the organisation's decision, under its own policy and
    employment law, and is off by default.
- **Special-category data** (GDPR Article 9, for example health or
  biometric data) needs a condition from Article 9 as well as a legal
  basis.
  - Items flagged as containing it are left out of datasets by default.
  - The administrator can include them, for a data class, only by recording
    that condition.
  - They are redacted first, like all personal data.
- **Training is background work.** Training jobs checkpoint regularly and
  resume, run in the `training` priority class (ADR-045), and prefer
  dedicated machines, data-centre GPUs and quiet hours (ADR-046).
- **Pooling across organisations** (to improve a NETTRADES base model) is
  opt-in, contractual and de-identified. It never includes sovereign-class
  data (`network`, `organisation`) without explicit consent for that use.

**3. The evaluation gate** (stage C). A fine-tune can quietly lose general
ability while it learns the new task. So a candidate adapter is promoted
only if:
- **provenance:** it was trained on the recorded base model (checksum), and
  the base model's licence allows the intended use (point 4);
- **improvement:** it beats the current version on the organisation's
  held-out expert set;
- **no regression:** it holds a fixed general suite (retention) within a
  set tolerance;
- **realistic:** both measures are taken at the precision actually deployed
  (quantization changes the result);
- **private:** it doesn't reproduce its training data. Extraction probes,
  with canary strings planted in the dataset and with the personal data the
  source items contained before redaction, find no verbatim copies.
  Fine-tuning can memorise personal data; LoRA does so less than full
  fine-tuning, but not never, so the LoRA rank is kept to what the task
  needs.

Failing any check blocks promotion and records why.

**4. Data rights and law.** NETTRADES can't decide what's lawful for a
customer. It provides the controls and the evidence:
- **GDPR.** Training on conversations that contain personal data needs a
  legal basis. EDPB Opinion 28/2024 accepts legitimate interest, subject to
  the necessity and balancing tests and the right to object. It also says a
  model trained on personal data isn't automatically anonymous. The platform
  therefore provides:
  - per-item consent and an objection flag;
  - a redaction step before data enters a dataset;
  - deletion that propagates (a deleted item is excluded from the next
    dataset, and adapters are retrained on a schedule);
  - an audit trail.
- **EU AI Act.** Under the Commission's July 2025 guidelines, fine-tuning a
  general-purpose model makes the organisation its "provider" only when the
  fine-tune uses more than a third of the original model's training compute.
  LoRA fine-tunes are normally far below that, so the organisation usually
  stays a deployer. Every training job records its compute so this can be
  shown.
- **Base-model licences.** A fine-tune inherits its base model's licence.
  For example, Llama requires derivative names to start with "Llama", and
  Qwen's licence varies by checkpoint. Each adapter records its base model
  and licence, and the platform blocks a use the licence forbids, such as
  distribution outside the organisation.
- **Experts' contributions.** Expert agreements grant a licence to use their
  answers for training, credit them through reputation, and set pay.

**5. Outside experts on the HUB** (stage D, with ADR-037):
- **What experts can see:** only content whose data class allows it, or that
  the asker explicitly shares for that question. Sovereign-class content
  never leaves.
- **Expert checks:** vetting, conflict-of-interest checks and per-field
  reputation.
- **Payments** go through a licensed provider, with escrow.
- **Fair, lawful engagement.** This is a known legal risk in this market:
  contractors have sued expert-data platforms over misclassification and
  unpaid time.

**6. Parked** (kept in the repository, not extended, not in the default
install, security fixes only):

| Capability | Code | Plan |
|---|---|---|
| Robotics, vision and IoT | `agents/action_agent.py`, `agents/vision_agent.py`, `tools/ros2_tools.py`, `tools/iot_tools.py` | Unpark after M4, as modules |
| Recruitment, freelance and lead generation | `agents/recruitment_agent.py`, `agents/freelance_agent.py`, `agents/lead_gen_agent.py` | **To be reworked for the new vision** (the maintainer decides how). Candidate uses: expert vetting and onboarding (recruitment), expert engagements (freelance), and finding experts and customers (lead generation). Not subject to the twelve-month rule. |
| Fairness | `nettrades_fairness` | M3, as part of AI governance (ADR-038) |
| Odoo prototypes of the loop and the marketplace | `nettrades_ask_someone`, `nettrades_good_answer`, `nettrades_self_improving`, `nettrades_data_collection`, `nettrades_gpu_admin` marketplace models | Frozen as reference. Their data model is ported to the Coordinator (stages A to C) and the HUB (stage D and the GPU marketplace). |

A parked capability comes back as a **module** (ADR-023) built on the public
contract (ADR-032), not as core code.

### Consequences

- **The differentiator is on the roadmap**, staged so each stage is usable
  alone: review is useful before any fine-tuning exists.
- **The loop's data leaves Odoo early**, like the rest of the platform's
  data, so it upgrades automatically (ADR-041).
- **Fine-tuning needs GPU capacity**, so the loop drives Coordinator GPU
  scheduling. Training jobs are queued work with lower priority than live
  inference.
- **Parked code still costs maintenance** (dependency alerts). Anything
  parked for twelve months **without a plan** is moved to `archive/` or
  deleted. The items in point 6 have plans.
- **The default install gets smaller.** The `unsloth` image leaves the
  default stack until stage B brings training back with a pinned image.

### Alternatives considered

- **Keep the loop in Odoo.** Rejected: ADR-020 and ADR-037, and the Odoo
  upgrade burden.
- **Train one shared model on all customers' data.** Rejected: it breaks
  sovereignty and consent. Pooling is opt-in only (point 2).
- **Continuous online learning without a gate.** Rejected: regressions and
  forgetting would reach users silently, against ADR-007.
- **Only buy expert data from vendors.** Rejected as the only source: it
  doesn't capture an organisation's own experts or knowledge. It can
  complement the loop for base-model work.
- **Train the organisation's model only in Cloud mode, or with a provider's
  fine-tuning service.** Rejected: the organisation's experts' answers are
  among its most sensitive data. The loop has to work fully sovereign.
- **Rely on the model to refuse what a user may not see.** Rejected: access
  is checked outside the model, before the adapter is used.
- **Differentially private training for every fine-tune.** Not the default:
  it costs accuracy and can make training unstable on small datasets.
  Redaction, access scoping and the privacy check are the defaults;
  differentially private training is kept as a later option for the data
  classes the administrator chooses.
- **Develop everything in parallel.** Rejected: nothing reaches production
  quality.
- **Delete parked code now.** Rejected: it holds working ideas, and the old
  agents will be reworked.

### Exit criteria

- **The default install** contains only core components. Each parked item is
  listed in the roadmap with its plan.
- **Stage A:** on a Coordinator with Odoo stopped, a user asks for review, a
  reviewer in the organisation corrects the answer, and the item is stored
  with consent flags and appears in the audit log.
- **Stage B:** a dataset build produces supervised examples and preference
  pairs. An item marked deleted or objected-to is absent from the build, and
  personal data is redacted (tested).
- **Stage C:**
  - the gate **blocks** a deliberately degraded adapter;
  - it **promotes** a better one to a named new version, in stages;
  - one action rolls back to the previous version.
- **Stage D:** ADR-037's exit criterion.
- **Every mode:** stages A to C pass on a Coordinator in 100% Sovereign AI
  with no internet connection, and the egress audit shows that nothing left.
- **Access:** an adapter trained on one workspace's items is refused for a
  user outside that workspace, and retrieval returns none of those items to
  them.
- **Privacy check:** the gate blocks an adapter that reproduces a planted
  canary.

### References

- EDPB Opinion 28/2024 on AI models: https://edpb.europa.eu/system/files/2024-12/edpb_opinion_202428_ai-models_en.pdf
- Commission guidelines for general-purpose AI providers (July 2025; downstream modifiers, one-third compute): https://digital-strategy.ec.europa.eu/en/faqs/guidelines-obligations-gpai-providers, https://cms.law/en/swe/legal-updates/general-purpose-ai-models-obligations-and-roles-for-providers-and-downstream-modifiers-under-the-eu-ai-act
- Direct Preference Optimization, survey: https://arxiv.org/pdf/2503.11701; preference data from expert feedback (code-repair example): https://arxiv.org/html/2511.01043v1
- Forgetting in LoRA fine-tuning, and gating updates (preprints): https://arxiv.org/pdf/2603.02224, https://www.arxiv.org/pdf/2510.16089, https://arxiv.org/pdf/2611.10684; quantization and forgetting: https://arxiv.org/pdf/2512.18934
- Expert human-data market (secondary): https://techcrunch.com/2025/10/29/how-ai-labs-use-mercor-to-get-the-data-companies-wont-share/, https://research.contrary.com/report/surge-ai, https://www.herohunt.ai/blog/mercor-vs-surge-vs-scale-ai-2026-buyer-guide/
- Retrieval versus fine-tuning for new knowledge: Ovadia et al., "Fine-Tuning or Retrieval? Comparing Knowledge Injection in LLMs", EMNLP 2024: https://arxiv.org/abs/2312.05934
- Small curated datasets are enough to shape how a model answers: Zhou et al., "LIMA: Less Is More for Alignment", NeurIPS 2023: https://arxiv.org/abs/2305.11206
- Access control for fine-tuned models: "Enterprise AI Must Enforce Participant-Aware Access Control" (Microsoft Research): https://arxiv.org/abs/2509.14608; "Permissioned LLMs": https://arxiv.org/html/2505.22860v2
- Memorisation in fine-tuning (preprints): LoRA and memorisation: https://arxiv.org/abs/2506.20856; unintended memorisation of personal data: https://arxiv.org/html/2601.17480; differentially private fine-tuning against privacy attacks: https://arxiv.org/pdf/2504.21036
- Base-model licence terms (secondary; read the licence of each checkpoint): https://www.softwareseni.com/llama-mistral-deepseek-and-qwen-licence-terms-compared-for-commercial-use/, https://huggingface.co/Qwen/Qwen2.5-72B-Instruct/discussions/18

---

<a id="adr-040"></a>
## ADR-040 — Federation: one Coordinator per network, peering within an organisation, the HUB as optional broker

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Nothing yet. A Coordinator works on its own; linking two of them is part of #591.

> **The rule in one line:** Coordinators stay autonomous and federate within an organisation, by direct peering or through a broker: the organisation's own, or the HUB if it chooses.
>
> **Change accepted (2026-12-18):** (a) Answers the open question on the default: federation never needs the nettrades.ai HUB. The default is direct peering, or the organisation's own broker, for example its main data centre acting as its private HUB, with its sites connecting to it. The administrator chooses this in the admin screens; the nettrades.ai HUB is used only if the administrator chooses it. (b) In 100% Sovereign AI (ADR-045 decision 8), work may move only between the organisation's own Coordinators that the administrator has connected, within the allowed jurisdictions, and only over direct peering or the organisation's own broker. (c) Everything between Coordinators, and between a Coordinator and any HUB or broker (the nettrades.ai HUB or the organisation's own), is encrypted: mutual TLS on every connection, inside WireGuard between Coordinators. There is no unencrypted option; a peer or broker that doesn't offer it is refused, and the blind relay only forwards traffic it can't decrypt.

### Context

A Coordinator is one per **network** (ADR-031). It can see and schedule only
the NODEs it can reach within ADR-024's latency budget (≤ 50 ms RTT). Large
organisations have many networks: countries, sites, departments, data
centres. They want to share compute across them, for example:
- a London office using idle GPUs in Dubai overnight;
- a department borrowing a model that only another department's cluster can
  host.

Today nothing connects two Coordinators. The repository has the principles,
but no design:
- **`docs/developer/FUTURE-STATE.md` (D2):** "data stays within the tenant by
  default", "every spoke belongs to exactly one sub-hub", "federation is
  opt-in".
- **`architecture.md` §11:** "a sub-hub that does not wish to federate must
  be fully functional on its own".
- **`TRANSITIONS.md` T3.2:** a signed-invite flow (mTLS + WireGuard).

ADR-028 makes each Coordinator single-tenant, with its own `tenant_id`, able
to run with no HUB account. ADR-009 rejected Tailscale and ZeroTier because
their coordination servers are external.

**How mature systems federate independent clusters:**

- **HashiCorp Consul** offers two models.
  - *WAN federation* assumes one operator and replicates global state from a
    primary data centre.
  - *Cluster peering* connects clusters with no shared replicated state. Trust
    is set up by exchanging a peering token; each side explicitly *exports*
    the services a peer may use, and *intentions* authorise them.
  - Consul recommends peering for clusters run by different teams.
- **HashiCorp Nomad** federates regions with one *authoritative region* for
  ACL policy, mirrored to the others. Running workloads are **never
  interrupted by a federation failure**.
- **Kubernetes** multi-cluster federation (KubeFed) was archived. Its
  successors (Karmada, graduated in CNCF in September 2026; Open Cluster
  Management) keep native APIs and focus on specific problems such as
  failover and GPU pooling.
- **SPIFFE federation:** each trust domain publishes a *bundle endpoint* with
  its keys, and peers fetch it to verify each other's workload identities. The
  first exchange is configured out of band.
- **OAuth identity chaining** (IETF draft, revision 17, July 2026) carries a
  user's identity from one authorization domain to another, using token
  exchange (RFC 8693) and a JWT grant (RFC 7523), without replicating user
  databases.
- **Relays:**
  - Tailscale's DERP relays forward WireGuard packets they **cannot decrypt**,
    because private keys never leave the devices.
  - LM Studio's LM Link uses LM Studio's Hub **only for discovery**, then
    Tailscale's end-to-end encrypted connections.
  - Headscale and NetBird provide self-hostable coordination servers for the
    same pattern.
- **OpenBao** has no cross-cluster replication, and its operator roadmap lists
  it as a non-goal. Secrets therefore can't be shared by replication, and
  shouldn't be.

**Latency.** Cross-region routing adds network round-trip time to time to
first token. Vendor figures are 100–350 ms between continents. Research on
cross-region LLM load balancing shows that routing whole requests to another
region can still improve throughput and cost when the local region is short of
capacity. So **whole-request routing** across Coordinators is practical.
Splitting a model across Coordinators is not (ADR-024).

**Law.** Sending a request containing personal data to a Coordinator in
another country is a cross-border transfer **even inside one company group**:
- **GDPR, Chapter V:** needs adequacy, standard contractual clauses or
  approved binding corporate rules (Art. 46–47; EDPB Recommendations 1/2026
  for processor BCRs). The EU–US Data Privacy Framework is valid but under
  challenge.
- **Saudi PDPL:** transfer regulation with standard contractual clauses or
  binding common rules, plus a risk assessment. No adequacy list had been
  published as of early 2025, and I found no source confirming one since.
- **China PIPL:** a security assessment, a standard contract or
  certification; certification measures take effect 1 January 2026.
- **India DPDP:** allows transfers except to countries the government
  restricts by notification, phased in through May 2027.

NETTRADES can't decide whether a transfer is lawful. It can enforce the rules
the organisation declares and record the evidence.

### Decision

**1. Coordinators stay autonomous.**
- Each Coordinator owns:
  - its NODEs (a NODE belongs to exactly one Coordinator);
  - its users and SSO (ADR-034);
  - its secrets (OpenBao, never replicated);
  - its policies and its audit log.
- Federation adds **no shared global state** and is **opt-in**.
- A Coordinator works fully with every peer and the HUB unreachable.
- A federation failure never interrupts local work. It fails only the forwarded
  requests, loudly (ADR-007).

**2. An organisation groups Coordinators.**
- An `organisation_id` (UUIDv7) identifies a company or group that runs
  several Coordinators. It's created by the first Coordinator that starts
  a federation, or by the organisation's HUB account if it uses the HUB.
- Each Coordinator keeps its own `tenant_id` (ADR-028); the organisation
  record maps them.
- Two Coordinators of **different** organisations never federate. They trade
  only through the marketplace (ADR-037).

**3. Two ways to connect, with the same protocol.**

| Mode | How trust is set up | Who knows the peers | Data path |
|---|---|---|---|
| **Direct peering** (no HUB needed) | An admin on Coordinator A creates a single-use, signed, expiring **peering invite**; an admin on B accepts it. Both exchange trust bundles (keys) and set up WireGuard. | Each Coordinator's own peer list | Coordinator ↔ Coordinator, WireGuard + mTLS |
| **Brokered** (HUB, or a self-hosted broker) | Each Coordinator enrols in the organisation at the broker. The broker distributes the peer list and trust bundles. Admins still approve each export (point 4). | The broker's organisation directory | Direct WireGuard when reachable; otherwise via the broker's **blind relay**, which forwards encrypted packets it can't decrypt |

- **Direct peering** suits a few Coordinators. **Brokered** mode avoids
  pairwise invites for many Coordinators (n × (n−1) / 2 peerings) and handles
  networks that can't reach each other through NAT.
- **The broker is a role, not a place.** It runs on nettrades.ai or is
  self-hosted by the organisation (a "private HUB"). That keeps ADR-009's rule
  against external coordination servers.
- **The broker holds federation metadata only:**
  - organisation and Coordinator records;
  - public keys;
  - exported-capability listings;
  - usage counters.

  It never holds prompts, outputs, documents or secrets.

**4. Nothing is shared until it's exported.** Following Consul's model,
Coordinator B publishes **exports** to named peers or to its whole
organisation. An export names:
- the models or capacity pools offered;
- the data classes accepted;
- quotas (concurrency, tokens or GPU-seconds per period);
- time windows (for example, nights and weekends);
- a priority. Local requests always come first, and exported capacity can be
  reclaimed with a fail-loud 503 to the remote caller.

Coordinator A's routing policy then decides when to use an export, for
example: only when local capacity is exhausted, or only for a model that isn't
available locally.

**5. Requests, not model layers, cross networks.**
- A forwarded request is a whole inference or agent-tool call, streamed back.
- Pipeline or tensor splitting never spans Coordinators (ADR-024).
- Routing takes measured latency into account and prefers local capacity
  (cross-region routing that ignores network latency raises time to first
  token).

**6. Identity travels as short-lived assertions** (ADR-034):
- The home Coordinator vouches for the user with an identity-chaining
  assertion.
- The peer issues its own short-lived token and enforces its own policy.
- Coordinators authenticate each other with keys from the exchanged trust
  bundles, using the SPIFFE bundle-endpoint pattern, with rotation.

**7. Residency and data class are enforced before forwarding.**
- Each Coordinator declares its **jurisdiction** (country or region code).
- Each request carries its data class (ADR-037) and the **allowed
  jurisdictions** from the organisation's policy (for example, "EU only",
  "KSA only", "any jurisdiction covered by our BCRs").
- A request is forwarded only if:
  - its class is `organisation` or wider;
  - the peer's jurisdiction is allowed;
  - the export accepts it.

  Otherwise it runs locally or fails loudly. It's never silently sent
  elsewhere.
- Every forwarding is audited with both jurisdictions and the rule that
  allowed it (ADR-038).

**8. Accounting inside an organisation is showback first.** Each Coordinator
meters what it serves to each peer (requests, tokens, GPU-seconds) and what it
consumes. Reports come first. Quotas follow from point 4. Internal chargeback
is optional and is just an export of those figures. No money moves inside an
organisation.

**9. Organisation-wide policy is optional and one-way.** An organisation may
name one Coordinator, or its broker, as **authoritative for shared policy**:
the allowed-jurisdiction sets, data-class defaults and blocked models. Other
Coordinators mirror that policy, like Nomad's authoritative region. Local
admins can tighten it but not loosen it. If the authoritative source is
unreachable, Coordinators keep the last policy they received.

**10. The federation protocol is a public interface.** It's versioned, has
schema snapshots and contract tests, and follows ADR-032's deprecation rules.
Peers negotiate a version and support at least the previous minor.

### Consequences

- Multinationals can run a Coordinator per country, department or site, share
  capacity under their own rules, and prove where each request was processed.
- An organisation can use federation with no NETTRADES cloud at all (direct
  peering, or a self-hosted broker). Using the nettrades.ai HUB is a
  convenience, not a requirement.
- The HUB grows a second role besides the marketplace: organisation directory
  and blind relay. Both share its accounts and federation API (ADR-037).
- ADR-006 ("one per client company or network") and ADR-028 ("Coordinator is
  single-tenant") stay valid. A Coordinator remains single-tenant, and
  `organisation_id` groups Coordinators above it. ADR-006's wording should be
  amended to "one per network" (ADR-031).
- `FUTURE-STATE.md` D2's mDNS discovery between Coordinators works only on one
  LAN. Across networks, discovery is by invite or broker.

### Alternatives considered

- **One Coordinator for the whole multinational.** Rejected:
  - it breaks ADR-024's latency budget;
  - it creates one failure domain;
  - it moves every request through one jurisdiction.
- **Replicating users, secrets and state between Coordinators**
  (WAN-federation style). Rejected:
  - OpenBao can't replicate across clusters;
  - replication spreads secrets and personal data across borders;
  - one Coordinator's failure or compromise would affect all of them.
- **Only the HUB connects Coordinators.** Rejected: it would make nettrades.ai
  mandatory for multinationals, against ADR-028 and the sovereignty promise.
- **Only direct peering.** Rejected as the only option: pairwise invites don't
  scale to dozens of sites, and some networks can't reach each other directly.
- **Tailscale or LM Link as the transport.** Rejected: their coordination is
  vendor-hosted (ADR-009). The relay design follows the same principle, but
  runs on NETTRADES or customer infrastructure.

### Open questions for the maintainer

- Whether federation should be part of the Enterprise edition only.
- The default for new organisations. Proposed: brokered through the
  nettrades.ai HUB for convenience, with direct peering and the self-hosted
  broker documented for sovereign customers. The alternative is direct
  peering by default.

### Exit criterion

Coordinator A (EU) and Coordinator B (KSA), in one organisation:
- **Peering:** they peer directly, with no HUB, and also through a self-hosted
  broker.
- **Forwarding:** a user on A with an `organisation` request and allowed
  jurisdiction "any" is served by B's exported capacity, streamed back.
- **Residency refusal:** the same request with allowed jurisdiction "EU only"
  is refused with a clear error.
- **Isolation:** killing B or the broker affects only forwarded requests.
- **Audit:** A's audit log shows each forwarding with both jurisdictions.
- **Blind relay:** the relay's logs and storage contain no request content.

### References

- Consul cluster peering vs WAN federation: https://developer.hashicorp.com/consul/docs/east-west/cluster-peering, https://developer.hashicorp.com/consul/docs/east-west
- Nomad federation and failure behaviour: https://developer.hashicorp.com/nomad/docs/deploy/clusters/federation-considerations, https://developer.hashicorp.com/nomad/docs/deploy/clusters/federation-failure-scenarios
- Karmada CNCF graduation (September 2026): https://www.cncf.io/announcements/2026/09/07/cloud-native-computing-foundation-announces-karmada-graduation/
- KubeFed retirement and successors (secondary): https://dev.to/binyam/federated-kubernetes-the-post-kubefed-era-56bf
- SPIFFE Federation: https://spiffe.io/docs/latest/spiffe-specs/spiffe_federation/
- OAuth identity and authorization chaining across domains (draft): https://datatracker.ietf.org/doc/html/draft-ietf-oauth-identity-chaining
- Tailscale DERP and encryption: https://tailscale.com/docs/reference/derp-servers, https://tailscale.com/docs/concepts/tailscale-encryption
- LM Link (Hub for discovery only): https://lmstudio.ai/docs/lmlink/basics/faq, https://tailscale.com/blog/lm-link-remote-llm-access
- Self-hosted mesh coordination (Headscale, NetBird; secondary): https://wz-it.com/en/blog/mesh-vpn-comparison-2026-overview/
- OpenBao replication not on roadmap: https://dc-tec.github.io/openbao-operator/docs/next/roadmap, https://openbao.org/blog/vision-for-namespaces/
- Cross-region LLM routing: https://arxiv.org/html/2602.11688, https://arxiv.org/html/2505.24095v2
- GDPR binding corporate rules: https://gdpr-info.eu/art-47-gdpr/, https://www.edpb.europa.eu/system/files/2026-11/edpb_recommendations202601_bcr-p_v2_en.pdf
- EU–US Data Privacy Framework status (secondary): https://iapp.org/news/a/eu-us-officials-unmoved-by-litigation-potentially-impacting-data-privacy-framework
- Saudi transfer regulation (SCCs, binding common rules): https://www.hfw.com/insights/cross-border-data-transfers-in-ksa-standard-contractual-clauses-vs-binding-common-rules/, https://insightplus.bakermckenzie.com/bm/data-technology/saudi-arabia-updates-data-transfer-regulations-and-introduces-the-first-set-of-standard-contractual-clauses
- China cross-border certification measures: https://cms.law/en/chn/legal-updates/china-issues-measures-for-the-certification-of-the-cross-border-transfer-of-personal-information
- India DPDP Rules phasing: https://www.hoganlovells.com/en/publications/indias-digital-personal-data-protection-act-2023-brought-into-force-
- GPU showback, quotas and chargeback (secondary): https://introl.com/blog/cost-allocation-shared-gpu-infrastructure-chargeback-models-metering


---

<a id="adr-041"></a>
## ADR-041 — Upgrades are automatic and need no data migration work: NODE, Coordinator and HUB

**Date:** 2026-12-16
**Status:** **Accepted**
**Implementation (2026-12-26):** Built: the Coordinator's updater with signed releases, a snapshot, migrations, a health check and a way back (#551), the approval of a new major version (#602), and the Launcher's signed updates (#193). To come: the first signed release (#639), the update feed for each major version (#629), and the rules for NODEs on the Coordinator (#321).

> **The rule in one line:** Updates are automatic on every tier, under the organisation's control, and can be undone; nobody does data migration work.
>
> **Change accepted (2026-12-18):** Updates, engine and model downloads, and connections to the HUB use the computer's proxy settings and its trust store, so they work behind an organisation's proxy, including one that inspects TLS with the organisation's own CA. Integrity doesn't depend on TLS: every update and engine is checked against its signature (ADR-035), and every model against its checksum.

> **Change (2026-12-26):** A new major version waits until an administrator approves it; everything else still updates by itself (decision 6, #602).

### Context

Millions of installations can't be upgraded by hand. Users of LM Studio and
Ollama never run a migration: the app updates itself and their models,
chats and settings carry on. Odoo is the opposite. A major-version upgrade
needs a migration service or OpenUpgrade scripts, testing and often
consultants. That's a large part of why ADR-011 and ADR-020 move the
platform's data out of Odoo.

**State of `main` (8f95053):**

- **NODE:**
  - `electron-updater` downloads updates automatically, then asks the user
    "Restart Now / Later".
  - The Linux `.deb` and the Windows portable build don't update themselves
    (`launcher/updater.js`).
  - An installed NODE service (`--install-service`) is only *offered* an
    update after the Launcher updates.
  - `config.json` is rewritten in place with `writeFileSync`, so a crash
    during the write can corrupt it.
- **Coordinator:**
  - Its schema is `deploy/docker/init-infra.sql`, a set of
    `CREATE TABLE IF NOT EXISTS` statements run by
    `/docker-entrypoint-initdb.d`. That runs **only when the Postgres
    volume is empty**, so a table or column added in a later release never
    reaches an existing installation.
  - The recovery script it names (`scripts/migrate-phase1-databases.sh`)
    doesn't exist. Neither does the `apply-migrations.py` that ADR-026
    describes.
  - Upgrading is a manual `git checkout` and `docker compose` (ADR-026).
  - The install root and upgrade mechanism are still open questions (#14,
    #15).
  - 8 images use `:latest` (ADR-035).
- **HUB:** not built yet (ADR-037).

**What others do:**

- **Watchtower**, the common auto-updater for Docker hosts, was archived in
  December 2025. It also never ran database migrations or rolled back a
  failed update.
- **GitLab** needs *required upgrade stops*: an installation must stop at
  set versions so background migrations can finish before it continues. This
  is the burden NETTRADES should not impose.
- **Kubernetes** publishes a *version skew policy*: a node agent may be up to
  three minor versions older than the control plane, never newer. That lets
  thousands of machines upgrade at different times.
- **Postgres major upgrades** are the one data migration that can't be
  avoided. They can be automated:
  - CloudNativePG (1.26 and later) performs an in-place `pg_upgrade` when the
    image's major version changes;
  - the `pgautoupgrade` image does the same for single-host Docker;
  - Postgres supports each major for five years (16 ends November 2028).
- **`electron-updater`** supports staged rollouts through
  `stagingPercentage` in the update feed, decided per installation.

### Decision

**1. Updates are automatic by default on every tier, and the organisation
controls when.**

| Tier | Default | Control |
|---|---|---|
| NODE, standalone | Downloads in the background and installs at the next quit or restart, with no prompt. A security release that hasn't installed after 24 hours shows a non-blocking "restart to finish" notice. | An environment variable or managed policy can turn it off, for administrators only |
| NODE joined to a Coordinator | The Coordinator decides the version, ring and window for its NODEs. It caches the update, which saves bandwidth and works air-gapped. | The Coordinator admin |
| Coordinator | Its **updater** checks the signed release channel daily and applies updates in a maintenance window (default 02:00–04:00 local) | Defer up to 30 days, or 7 days for security releases; pin a version for air-gapped installations; `stable` or `early` channel |
| HUB | Continuous delivery by NETTRADES: blue/green, expand/contract | — |

**Releases roll out in stages:**
- NODEs use `stagingPercentage`.
- Coordinators follow a rollout percentage in the release manifest.
- Rollout pauses automatically when update failures or crashes are reported
  through opt-in telemetry and update-failure reports (ADR-038).

**2. Users never do data migration work.**

- **a. NETTRADES owns its data stores:**
  - NODE: SQLite and files under `~/.nettrades`;
  - Coordinator: its own Postgres databases, and OpenBao;
  - HUB: its own databases.

  No platform data lives in a third-party application's schema: Odoo, SAP
  and the rest are connectors (ADR-011, ADR-020, ADR-021). Upgrading
  NETTRADES never requires upgrading Odoo, and the reverse.
- **b. Schema changes are code:**
  - versioned, forward-only migration files are shipped in the release;
  - the new version applies them automatically before it serves traffic:
    each in a transaction, under a Postgres advisory lock (so two starting
    containers can't race), checksummed, and recorded in a migrations table;
  - on the NODE, SQLite uses the same scheme with `PRAGMA user_version`;
  - migration files are plain SQL (`psycopg` is already a dependency), which
    is easy to review and keeps an ORM out of the control plane.
- **c. Expand, then contract:**
  - release N's schema must work with release N−1's code;
  - a column or table is dropped or renamed only in a later release, at
    least 2 minor releases after the code stopped using it;
  - so rolling back just means starting the previous version, and **there
    are no down migrations**.
- **d. No required stops:**
  - every release upgrades directly from any release in the 12-month support
    window (ADR-032);
  - a large data change runs as an online, batched, resumable, idempotent
    background job while the application keeps working.
  - Release CI proves it: install each supported release, seed data, upgrade
    to the candidate, run the checks, then roll back and run them again.
- **e. Infrastructure majors are automated:**
  - the updater upgrades Postgres majors: a snapshot, then `pg_upgrade
    --link` on a single host, or CloudNativePG on Kubernetes;
  - it handles Valkey and OpenBao the same way, following their own upgrade
    rules.
- **f. Configuration is versioned too:**
  - new code reads old configuration files;
  - new settings have defaults;
  - files are written atomically (write a temporary file, then rename);
  - an upgrade never needs the user to edit `.env` or `config.json`.
- **g. Models are never migrated:**
  - model files are content-addressed (by SHA-256);
  - an engine upgrade must load every model the previous engine loaded,
    tested on a reference set.
- **h. The move out of Odoo follows the same rules.** Moving existing
  platform data out of Odoo (ADR-020) is a migration under these rules:
  - automatic, idempotent and resumable;
  - it reads Odoo through the connector and never writes to or deletes from
    Odoo;
  - it checks record counts;
  - Odoo's data is left as it was, so the previous version still works.

**3. Every upgrade can be undone, automatically.**

The Coordinator's updater works in four steps:
1. **Verify:** check the release manifest's signature and every image digest
   (ADR-035), and that there's enough free disk space.
2. **Snapshot:** a database backup (single host) or a CloudNativePG backup
   (HA).
3. **Apply:** pull the images by digest, run migrations as a one-shot step,
   start the services, then pass the health gate (the
   `verify-deployment.sh` checks plus a test inference).
4. **On failure:** start the previous images again (the schema is N−1
   compatible), report the failure, and retry the next night.

A migration that fails changes nothing, because it runs in a transaction.
A power cut during an upgrade leaves the previous version to start at boot.
The HA tier upgrades in rolling fashion, with no downtime. A single host is
down for minutes, inside its window.

On the NODE, updates are atomic (`electron-updater`). Because there's no
rollback, a bad NODE release is contained by the staged rollout and fixed
with a new release.

**4. A version-skew policy makes mixed versions safe.**

- **NODEs:** may be up to **3 minor versions older** than their Coordinator,
  and at most 1 newer.
  - The protocol version is negotiated when a NODE enrols and on every
    heartbeat.
  - A NODE outside the window is told to update, and the Coordinator serves
    it the update.
- **Federated Coordinators** (ADR-040): the same or the previous minor
  version.
- **The HUB:** supports every Coordinator release in the 12-month window.
- **Major versions** are rare. Each comes with 12 months' notice and an
  automatic upgrade path, and waits for approval (decision 6).

**5. The Coordinator's updater is a host service.**

- It's a small, signed program in Go, alongside `nettrades-netsvc`
  (ADR-030). It runs under systemd on Linux, or as a Windows service, because
  a container can't reliably replace itself.
- It drives Docker with argument arrays (ADR-025).
- **It settles the open questions:**
  - the install root is `/opt/nettrades` (#14);
  - upgrades are by **digest-pinned images, not `git checkout`** (#15). This
    replaces ADR-026's Coordinator upgrade path; ADR-026's NODE decisions
    stand.
- **The release manifest** is one signed file per release. It lists:
  - the Compose bundle;
  - every image digest;
  - `min_from_version`;
  - the migrations;
  - the rollout percentage.
- The same manifest and images, packed as an offline bundle, upgrade
  air-gapped installations (ADR-036).
- On Kubernetes, the Helm chart consumes the same manifest. An operator may
  come later.

**6. A new major version waits for a person (2026-12-26).**

Patches and minor versions install by themselves, as decision 1 says. In a new
major version something may work differently, so:

- **Coordinator:** an administrator approves it, once for each major version.
  The release says what changes. The approval is recorded (who and when) and
  can be taken back until the version is installed.
- **NODE joined to a Coordinator:** it follows its Coordinator, so nobody
  approves twice.
- **Launcher and NODE of one person:** the person is asked once.
- **PostgreSQL, Keycloak and other parts:** a new major version of a part that
  can't be undone by starting the previous images comes only with a new major
  version of the platform.
- While a major version waits, the installed one keeps getting its updates for
  the 12 months of support, security updates first.
- An approval doesn't skip anything: the signature, the backup, the health gate
  and the way back stay as they are.

### Consequences

- Upgrading is invisible to users and routine for administrators, and it
  stays the same through the move off Odoo.
- Each release costs more engineering:
  - expand and contract;
  - the upgrade-and-rollback CI matrix;
  - signed manifests;
  - staged rollouts.

  That cost is paid once by NETTRADES instead of by every customer.
- `init-infra.sql` becomes migration `0001`. Existing installations adopt
  the migrations table without changes, because `0001` is idempotent.
- ADR-026's Coordinator upgrade path (`git checkout`, `apply-migrations.py`)
  is superseded. Issues #14 and #15 are closed by this ADR.

### Alternatives considered

- **Watchtower or similar container auto-updaters.** Rejected: archived, no
  migrations, no rollback, no signature checks.
- **`git checkout` upgrades** (ADR-026). Rejected:
  - they need git and the source code on every server;
  - there's no signature or digest check;
  - the code and images can drift apart.
- **Down migrations.** Rejected: they're rarely tested, and they lose data
  written after the upgrade. Expand and contract makes them unnecessary.
- **Alembic.** Rejected for now: it adds SQLAlchemy to the control plane,
  and autogenerate encourages non-expand changes. Plain SQL files with a
  small runner do the job. Reconsider if migrations become complex.
- **Required upgrade stops** (GitLab's model). Rejected: they're the manual
  work this ADR exists to remove.
- **Ask users before every update.** Rejected for consumers. Organisations
  get windows, deferral and pinning instead.

### Exit criteria

1. A Coordinator installed from each supported release upgrades to the
   latest in its maintenance window with no human action (CI matrix).
2. Cutting the power during an upgrade leaves a working previous version.
3. A failed health gate rolls back automatically.
4. A NODE updates silently, and its chats, settings and models survive
   (tested from each supported release).
5. An automatic Postgres 16 → 18 upgrade is tested with real data.
6. Upgrading NETTRADES with Odoo stopped, or on a different Odoo version,
   changes nothing in Odoo.

### References

- Watchtower archived (December 2025): https://github.com/containrrr/watchtower, https://linuxiac.com/docker-update-tool-watchtower-reaches-end-of-maintenance/
- GitLab required upgrade stops: https://docs.gitlab.com/development/database/required_stops/, https://docs.gitlab.com/development/avoiding_required_stops/
- Kubernetes version skew policy: https://kubernetes.io/releases/version-skew-policy/
- CloudNativePG in-place major upgrades: https://cloudnative-pg.io/docs/1.29/postgres_upgrades
- pgautoupgrade: https://github.com/pgautoupgrade/docker-pgautoupgrade
- electron-builder auto-update and `stagingPercentage`: https://www.electron.build/docs/features/auto-update
- PostgreSQL versioning policy: https://www.postgresql.org/support/versioning/

---

<a id="adr-042"></a>
## ADR-042 — Agent Studio: assistants and skills

**Date:** 2026-12-23
**Status:** **Accepted** (builds on ADR-044 and ADR-045; acts through ADR-049)
**Implementation (2026-12-26):** Nothing yet of the Studio (#288). The built-in agents run on the Coordinator.

> **The rule in one line:** People build assistants from instructions, a model, tools, knowledge and skills without code; each is versioned, tested before release, scoped to a workspace, and runs as its own agent principal under the autonomy kernel.
>
> **Change accepted (2027-01-02, #977):** An assistant can have steps (a workflow): a definition of steps and how they follow each other, built as a picture or from a description. It holds no code. LangGraph runs it and keeps its state in PostgreSQL. There is no second engine, and no outside program for workflows is part of NETTRADES or embedded in it. Who already has one can connect it through the open interfaces (MCP, OpenAPI). Until the autonomy kernel (ADR-049) gives assistants principals of their own, a run has the rights of the person who began it, and only reads.

### Context

Hosted assistants let people build custom assistants and share skills
(`docs/developer/capabilities-and-use-cases.md` §2, UC-7). NETTRADES has
agents written in code (recruitment, freelance, lead generation, ask
someone, good answer, GPU management), and nothing a person can build
without a developer. Capability epic #288 asks for Agent Studio. This
number was reserved for it.

Agent Studio depends on decisions already taken: workspaces and keys
(ADR-044), model identity and placement (ADR-045), the Connector Gateway
and its transaction control (ADR-029, ADR-043), the audit (ADR-038), and
the evaluation gate (ADR-039). How an assistant is allowed to act, and who
it acts as, is the autonomy kernel (ADR-049). This ADR does not invent its
own identity or policy.

### Decision

1. **An assistant is a definition, not code:**
   - instructions and starter prompts;
   - a model identity (ADR-045), or "best available" within the workspace's
     placement rules;
   - tools: connector actions through the Connector Gateway and MCP
     servers (ADR-044), each named on an allow-list;
   - knowledge: projects and knowledge sets in the workspace (#281), with
     their own access rules;
   - skills (decision 4);
   - a memory setting and a data class (ADR-037), which limit where its
     requests may run.

   Definitions are stored in `nettrades_infra` and scoped to a workspace
   (ADR-044). A definition can be exported as a signed file and imported on
   another Coordinator or on a NODE on its own, where it runs with the
   NODE's local models and only the tools the NODE has.
2. **Every run acts as the assistant's agent principal** (ADR-049), never
   with the credentials of the person who built it or uses it. The person
   using an assistant can make it do only what both the person's roles
   and the agent principal's policy allow.
3. **Versions:** every change makes a new version. A run records the
   version it used. Rolling back is one action, and the previous version
   stays available.
4. **Skills are signed, versioned packages** of instructions, resources and
   optional scripts:
   - scripts run only in the code runner (gVisor sandbox, #284), with no
     network unless the skill declares it and the administrator allows it;
   - an unsigned skill can't be installed. An administrator installs a
     skill per workspace, pinned to a version;
   - a skill asks for tools and data classes; it gets no more than the
     assistant that uses it.
5. **Testing before release:** an assistant can have test cases (questions
   and expected behaviour). A new version that fails them does not replace
   the old one (the evaluation gate of ADR-039, applied to assistants).
6. **Sharing, phase 1:** private, the workspace, or the whole organisation.
   Nothing is shared outside the tenant. Each assistant has an owner and
   usage statistics.
7. **Every setting is visible and adjustable** by the assistant's owner,
   within the limits the administrator sets: model, tools, knowledge,
   memory, budget.
8. **Audit and budgets:** every run is recorded in the audit (ADR-038),
   with the version, model identity and tools used. Spend is charged to the
   assistant's budget (ADR-049 decision 4, ADR-045 quotas).
9. **The existing agents are kept.** Over time they are re-expressed as
   assistant definitions with skills; none is removed, and a parked agent
   stays parked until it is reworked (ADR-039 decision 6).

### Consequences

- People build assistants without code, and an administrator still
  controls what they can reach.
- A bad change is caught by its tests, or undone in one action.
- Skills add a signing step, and a sandbox for their scripts.

### Alternatives considered

- **Assistants run with the user's own credentials.** Rejected: an
  assistant shared with a team would act with whoever built it, and
  nothing would limit it separately.
- **Skills as plain code in the Coordinator.** Rejected: one bad skill
  could reach every tenant's data. Scripts run only in the sandbox.
- **A public marketplace of assistants now.** Rejected for phase 1: it
  needs review, licensing and trust that the HUB provides later
  (ADR-037).

### Exit criterion

- A person builds an assistant without code, shares it with their
  workspace, and a colleague uses it.
- The assistant's connector write is refused when its agent principal's
  policy does not allow it, even though the colleague's own roles would
  (tested).
- An unsigned skill can't be installed; a skill's script runs in the
  sandbox with no network (tested).
- A new version that fails its test cases is not released, and a rollback
  restores the previous version in one action.
- An exported assistant runs on a NODE on its own with a local model.

---

<a id="adr-043"></a>
## ADR-043 — Odoo exit: the platform's core leaves Odoo; Odoo is reached through the Connector Gateway

**Date:** 2026-12-17
**Status:** **Accepted (2026-12-18)** (supersedes ADR-017; amends ADR-010, ADR-011, ADR-021 and ADR-027)
**Implementation (2026-12-26):** Built: the platform's own tables and services for sign-in, peers, notifications, jobs, files, settings, audit and fairness (#261, #265, #266, #273 to #277), and the Connector Gateway (#267). To come: the agents without Odoo (#268), a stack without Odoo (#269), and the last screens (#272).

> **The rule in one line:** The platform's core leaves Odoo; Odoo is one connected business system, reached through the Connector Gateway.

### Context

The platform started inside Odoo. ADR-011 and ADR-020 already say Odoo is a
connector, not the core, but the code still depends on it: routing policy is
read from `gpu.cluster`, the routing mode lives in `odoo_proxy/mode.py`,
provider configuration lives in Odoo, and 13 Odoo modules (about 24,000
lines) hold prototypes. Each Odoo major version needs module and data
migration, the opposite of ADR-041. The platform has no users and no data,
so nothing needs migrating. The full plan, with the code survey, is
`docs/developer/odoo-exit-plan.md`.

### Decision

1. **Core functionality is rebuilt in the platform:** NODE enrolment and the
   registry, clusters and failover policy, identity (ADR-034), secrets and
   provider configuration (OpenBao), the routing mode, WireGuard peers and
   notifications move to the Coordinator; marketplaces move to the HUB
   (ADR-037). The order of work is the plan's section 5.
2. **NODEs never use Odoo.** A NODE talks only to its Coordinator.
3. **Odoo becomes one connected business system**, like SAP or Salesforce,
   reached through the **Connector Gateway**: a separate deployable in the
   top-level folder `nettrades-connectors/`, running as the
   `connector-gateway` service. It replaces `odoo-proxy` and gives every
   connector ADR-029's transaction control, one error model, ADR-028's tenant
   mapping, allow-lists of models and methods, and audit (ADR-038).
4. **Vendor names belong only to adapters** (`adapters/odoo`), never to
   platform services. The Odoo adapter uses JSON-2, with JSON-RPC for Odoo 18
   and older until Odoo 22. The SAP and Salesforce code is rebuilt, not
   moved.
5. **Odoo is never an identity provider** (ADR-034). Odoo users are imported
   and invited; Odoo can sign in through the Coordinator's Keycloak.
6. **The Odoo modules and `third-party/` leave this repository**, to a
   read-only archive kept for reference.
7. **NETTRADES depends on no Odoo version.** The adapter supports the
   versions customers run (supersedes ADR-017).
8. **An Odoo Community add-on** (a thin client) may be offered later, so
   Odoo Community users can run AI agents locally, on their own NODE or
   Coordinator (amended 2026-12-23):
   - **Its technical name must not suggest the HUB.** Not `nettrades_ai`:
     it reads as nettrades.ai, the HUB's domain, and the code already uses
     `nettrades_ai` for the HUB provider. The proposed name is
     `nettrades_assistant`. Odoo needs the same technical name for every
     Odoo version, so it is fixed before the first release.
   - **Its store name follows the Odoo Apps vendor guidelines:** at most 25
     characters, no company name and no adjectives.
   - **It says plainly that it needs the customer's own NODE or
     Coordinator,** explains what it sends there, and asks the user's
     consent before sending anything, as the guidelines require. It needs
     no activation key: the key it holds signs in to the customer's own
     NODE or Coordinator (ADR-044) and unlocks nothing.
   - Its licence and store are decided when it is built.
9. **Parity before removal** (amended 2026-12-23). Nothing is removed only
   because it lived in Odoo. Every function of the NETTRADES Odoo modules,
   and every Odoo framework feature they rely on (screens, access rules,
   change history, activities, e-mail, scheduled jobs, files, settings,
   payments, portal pages, translations), is rebuilt in the platform,
   replaced by a function that covers the same need, or retired by an
   explicit maintainer decision with its reason. Odoo leaves the stack only
   when the checklist in `docs/developer/odoo-parity-and-architecture-refinement.md`
   is complete.
10. **The Odoo records of the parked agents are rebuilt with those agents,
    not dropped** (amended 2026-12-23). `nettrades_core` holds three records
    that only the parked recruitment and freelance agents use (ADR-039
    decision 6). The agents are kept, so their data gets a home:
    - **`nettrades.project`** (a piece of work with a budget, required skills
      and a status, which the freelance agent matches people to) becomes an
      **engagement**. Inside an organisation it is a Coordinator record in a
      workspace; with an outside expert it is the HUB engagement and contract
      of ADR-037 decision 5. It is not the same as a *project* in a workspace
      (files, instructions and chats, capability epic #281), and the two
      names are kept apart.
    - **`nettrades.review`** (a rating of a person on a project) becomes part
      of **per-field reputation**: on the Coordinator for the organisation's
      own people (ADR-037 decision 6, ADR-039 stage A), on the HUB for outside
      experts (ADR-037 decision 5). A rating is tied to an engagement or a
      reviewed answer, never free-standing.
    - **`nettrades.experience`** (a person's work history) becomes part of the
      **expert profile** used for vetting (ADR-037 decision 5) and for routing
      questions to reviewers. It is personal data: the person sees and edits
      it, only what vetting needs is kept, and it is deleted with the
      profile (ADR-038).

    These are rebuilt when the agents are reworked (ADR-039 decision 6).
    Until then the agents stay parked, and an organisation that keeps the
    records in its own Odoo reaches them through the Connector Gateway
    (decision 3), like any other business data. Odoo's removal (#269) does
    not wait for this rework: a parked agent is not core functionality, and
    parity (decision 9) is met by this decision.
11. **Onboarding is four things, each decided in one place** (amended
    2026-12-23):
    - **A person on a NODE:** the first-run welcome in the Launcher (#302,
      ADR-033): hardware check, a recommended model, chat.
    - **A NODE joining a Coordinator:** enrolment by pairing code, fleet
      token or single-use token (ADR-048).
    - **A person joining an organisation:** an invitation, accepted at the
      first Keycloak sign-in (ADR-034, #261).
    - **An expert joining the marketplace:** vetting and an expert profile
      (ADR-037 decision 5). The Odoo `nettrades_onboarding` module (CV
      parsing and a profile wizard) is the prototype of this one. It is
      parked with the recruitment agent (ADR-039 decision 6) and rebuilt with
      stage D of the expert loop. The CV parsing runs on the organisation's
      own computing, and the person confirms every field it fills in.

### Consequences

- The Coordinator installs, upgrades and recovers without Odoo (ADR-036,
  ADR-041).
- Customers who use Odoo keep it, with safer writes than today.
- The old modules stop receiving changes.

### Alternatives considered

- **Keep the core in Odoo.** Rejected: yearly migrations, and Odoo's AI
  features depend on Odoo's cloud credits.
- **Move `odoo_proxy` as it is.** Rejected: its name and folder mix platform
  functions with one vendor's adapter.

### Exit criterion

- `docker compose config --services` lists neither `odoo` nor
  `self-improving`.
- `git grep -il odoo src/core` finds only the Odoo adapter's tests and
  strings in documentation.
- A fresh install enrols a NODE, signs a user in, routes a chat and runs
  `verify-deployment.sh` with `FAIL: 0`, with no Odoo anywhere.
---

<a id="adr-044"></a>
## ADR-044 — Application access: keys, workspaces and MCP

**Date:** 2026-12-17
**Status:** **Accepted (2026-12-18)**
**Implementation (2026-12-26):** Built: keys on the NODE (#178) and on the Coordinator, with owners and limits for each workspace (#179), service accounts (#378), and workspaces with their members (#272). To come: MCP, with the Coordinator as a server (#31) and the NODE as a host (#646); and the end of the shared start keys, where they are still used.

> **The rule in one line:** A NETTRADES key (scoped, hashed, revocable `ntk_`) replaces a Claude or ChatGPT key: the same OpenAI and Anthropic API shapes, served by the organisation's own GPUs and CPUs; workspaces divide a tenant; MCP both ways.
>
> **Change accepted (2026-12-26, #640):** Membership decides who sees a workspace's content, everywhere. An administrator of the organisation manages members, limits, keys and rules, and sees numbers and names, not what is in conversations, files and questions to experts. To read it for an audit, one named person is given an access for a reason and a limited time; administrators and auditors are told, and each look is recorded (#622). This replaces "tenant admins see all of it" in decision 3.
>
> **Change accepted (2027-01-02, #283):** Web browsing isn't part of the operational mode any more. This replaces "for example web search, counts like an external API: Cloud only" in decision 4, for the web search and the page reader of the platform itself. Any other external MCP server or tool stays Cloud only. The administrator chooses for the organisation, and stricter for a workspace: (a) **Off**, the default. (b) **Protected**: *separate*, where a web conversation holds no internal data, or *together*, where the search words are written without the internal data and then checked. (c) **Free**, without a check except for keys and passwords. 100% Sovereign AI allows Off and Protected *separate*; Hybrid Mode and Cloud allow all. An administrator can lock the web off for the whole installation. An update never turns it on, and nothing but an administrator makes it freer.

### Context

Applications need to call NETTRADES: editors and agent tools on a person's
computer, scripts and services in an organisation, and third-party apps built
on the SDK (ADR-032). The architecture review of 2026-12-17
(`docs/developer/architecture-review-2026-12.md`, use cases 2, 4, 9, 11, 12,
25 and 30) found no decision on how they authenticate, what they may use, or
how much.

What exists and what others do:
- The NODE daemon has **one** bearer token, held by the Launcher, on a
  loopback-only API (ADR-022, ADR-033).
- The Coordinator uses shared keys in `.env` (`LANGGRAPH_API_KEY`,
  `PROXY_API_KEY`), one per service, shared by every caller.
- **LM Studio:** one API token; "Require Authentication" is off by default.
  Its chat is an MCP host using `mcp.json`. Letting API callers use those MCP
  servers requires authentication, and LM Studio warns this is risky for
  servers with file or private-data access.
- **Ollama:** no authentication on the local server.
- **llama.cpp:** `--api-key` / `--api-key-file`; its MCP proxy is marked
  experimental and not for untrusted environments.
- ADR-034 already decides OAuth through Keycloak for people and MCP clients,
  service accounts for Coordinator-to-HUB traffic, and "platform-issued,
  hashed, scoped and revocable" keys for scripts, without the details.

Organisations also need a unit below the tenant (ADR-028): a department
on the same network, with its own budget, models and data.

### Decision

**1. Application keys, on the NODE and on the Coordinator.**
- A key has a name, an owner, scopes, an optional expiry, a quota (ADR-045),
  and, on the Coordinator, a workspace.
- Format: `ntk_` followed by 32 random bytes in base64url, so secret scanners
  can find leaked keys. Only a SHA-256 hash and the last four characters are
  stored. The full key is shown once, at creation.
- Scopes, for a start: `inference` (the ADR-032 inference API), `models:read`,
  `agents` (the Agents API), `review` (the Review API). Administration is
  never available to a key; it needs a signed-in person with step-up
  (ADR-034).
- Keys are revoked one at a time, and when their owner is deprovisioned
  (ADR-034). Each use updates "last used"; keys unused for 90 days are
  flagged to the owner.
- **NODE:** keys are created and revoked in the Launcher, and stored hashed
  in the NODE's SQLite store (ADR-025). The Launcher keeps its own daemon
  token. A key is required for every call; there is no setting to turn
  authentication off.
- **Coordinator:** keys are created in the admin screen or the API by a
  signed-in person, for themselves or, with the admin role, for a workspace
  service. They are stored hashed in the Coordinator database.
- Services that can use OAuth should use a Keycloak service account with the
  client-credentials grant instead (ADR-034).

**2. Serving to the local network.**
- The NODE API stays loopback-only by default. Serving to the network is
  opt-in, per interface, and needs a key on every call and TLS.
- **Certificates:** an enrolled NODE gets its certificate from its
  Coordinator. A standalone NODE makes a self-signed certificate and shows its
  fingerprint, which clients pin.

**3. Workspaces.**
- A workspace is a group inside a tenant: members, an optional quota, the
  models it may use, and the knowledge sources and connectors it may reach.
- Keys, agents, conversations and review items belong to one workspace.
  Members see only their workspaces' content; tenant admins see all of it.
- Every tenant starts with one workspace, so a small organisation never sees
  the concept.
- Workspaces are not tenants. One Coordinator, one tenant, one audit log
  (ADR-028, ADR-038).
- **Workspace roles.** A workspace admin manages that workspace's members,
  keys, quotas, models and NODE groups, and nothing outside it. Tenant roles
  (ADR-034) still apply across the whole Coordinator. This is how a
  department runs its own part of a shared Coordinator.

**4. MCP.**
- **The Coordinator as an MCP server** (ADR-032): OAuth through Keycloak with
  CIMD, as ADR-034 decides. Tools are limited by the user's role and
  workspace.
- **The NODE as an MCP host.** The NODE's chat can use local MCP servers, as
  LM Studio's can. It is off by default. Each server is approved by the person
  at the computer, with the tools it offers listed. Each tool call that
  changes something asks for confirmation, unless the person allowed that
  tool permanently. MCP servers are never reachable through the NODE's API by
  other applications.
- **The Coordinator calling external MCP servers.** It uses either:
  - its own credentials for that system (a connector credential, ADR-034);
    or
  - **delegated credentials**: the user's own OAuth grant to that system,
    obtained in the user's browser, stored in OpenBao per user and per
    system, refreshed by the Coordinator, and revoked when the user is
    deprovisioned.

  A user's NETTRADES token is never passed to another system (ADR-034).

  An external MCP server is outside the organisation, so it follows the
  operational mode and data classes (ADR-045 decision 8). The
  organisation's own business systems, which the administrator registers
  as connectors, work in every mode, limited to the data classes each
  registration allows. Any other external MCP server or tool, for example
  web search, counts like an external API: Cloud only.
- The NODE never runs llama.cpp's built-in web UI or MCP proxy (`--no-ui`).

**5. A NETTRADES key replaces a Claude or ChatGPT key.** The purpose of
application keys is that people use NETTRADES the way they use Anthropic's
or OpenAI's API, in VS Code, coding agents, scripts and their own apps,
served by the organisation's own spare GPU and CPU capacity instead of a
paid service.
- **Drop-in APIs.** The NODE and the Coordinator serve the same three API
  shapes, so an application changes only the base URL and the key:
  - OpenAI Chat Completions (`/v1/chat/completions`);
  - OpenAI Responses (`/v1/responses`);
  - Anthropic Messages (`/v1/messages`).

  These are request formats, served by the organisation's own models.
  Using the Anthropic or OpenAI format sends nothing to Anthropic or
  OpenAI, so they work in every operational mode, including 100% Sovereign
  AI. Whether work may go to an external provider is decided only by the
  administrator, through the operational mode (ADR-045 decision 8).
  The administrator can switch each format on or off: in the Launcher for a
  NODE without a Coordinator, and in the Coordinator's policy for its NODEs.
  For an enrolled NODE the Coordinator's setting is a ceiling: a person at
  the computer can switch a format off, but not on (ADR-045 decision 8).

  Each supports streaming, tool calling and structured output, and
  `/v1/models` lists the models with their capabilities (context length,
  tools, vision). The pinned llama.cpp already serves all three; the NODE
  daemon and the Coordinator forward them under the key's scopes.
- **Self-service.** Any signed-in member can create their own key in the
  Coordinator's user portal, within limits their workspace admin sets. An
  admin can turn self-service off. On a NODE with no Coordinator, the person
  at the computer creates keys in the Launcher.
- **"Connect an editor or app" page.** It shows the base URL, the models the
  key may use, and copy-ready settings for VS Code's Custom Endpoint model
  provider, Continue, Cline, Claude-compatible and OpenAI-compatible SDKs, and
  `curl`. The key is shown once.
- **Certificates.** Editors require a certificate they trust. The Coordinator
  uses a certificate from the organisation's own CA or a public CA. A
  standalone NODE serves on loopback, so no TLS is needed on the same
  computer.
- **The model behind the key** may be one NODE, replicas across many NODEs,
  or one large model split across pooled GPUs (ADR-024, ADR-045). The
  developer sees one endpoint.

**6. Shared bootstrap keys are retired.** `LANGGRAPH_API_KEY` and
`PROXY_API_KEY` are replaced by service identities and application keys.
`.env` keeps only the database password and the OpenBao bootstrap (amends
ADR-022).

### Consequences

- Developers get what LM Studio gives them, with a key always required and
  one key per application.
- Tools built for Claude or ChatGPT work with NETTRADES unchanged, so the
  organisation can move work off paid APIs onto capacity it already owns.
- A leaked key is limited to its scopes, quota and workspace, and revoked on
  its own.
- Departments share a Coordinator without seeing each other's data.
- Delegated credentials add per-user secrets to OpenBao, and a consent flow per
  external system.

### Alternatives considered

- **One key per NODE or Coordinator, as LM Studio does.** Rejected: one leak
  exposes everything, and revoking it breaks every application.
- **OAuth only, no keys.** Rejected: many scripts and tools only support a
  bearer key.
- **A Coordinator per department.** Rejected: it multiplies operations, and
  ADR-031 defines a Coordinator per network.
- **Passing the user's token to MCP servers.** Rejected by ADR-034 and MCP's
  security guidance.

### Exit criterion

- A key created in the Launcher works from VS Code; revoking it ends access
  at once; the NODE has no setting to drop authentication.
- With only the base URL and key from the "Connect an editor or app" page,
  VS Code's Custom Endpoint provider runs agent mode (streaming and tool
  calls) against a Coordinator model split across two GPU workers, through
  each of the three API shapes (tested).
- The official OpenAI and Anthropic SDKs, given the NETTRADES base URL and
  key, stream a reply and complete a tool call (tested).
- A Coordinator key with only `inference` is refused on the Agents API; a key
  over its quota gets 429 with `Retry-After`.
- A member of workspace A can't read a workspace B conversation, model or
  connector (tested).
- A user's delegated GitHub grant is revoked when the user is removed in
  Entra ID (tested).

### References

- VS Code, add model providers (Custom Endpoint): https://code.visualstudio.com/docs/agent-customization/model-providers
- VS Code, use your own language model key: https://code.visualstudio.com/blogs/2026/06/18/byok-vscode
- Continue, OpenAI-compatible providers: https://docs.continue.dev/customize/model-providers/top-level/openai
- LM Studio server settings and MCP via API: https://lmstudio.ai/docs/developer/core/server/settings, https://lmstudio.ai/docs/developer/core/mcp
- Ollama authentication: https://docs.ollama.com/api/authentication
- llama.cpp server README: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- MCP security best practices (token passthrough): https://modelcontextprotocol.io/docs/latest/tutorials/security/security_best_practices

---

<a id="adr-045"></a>
## ADR-045 — Inference providers, model identity and placement

**Date:** 2026-12-17
**Status:** **Accepted (2026-12-18)** (revises ADR-007 and ADR-024; overflow, budgets and external providers added from the large-organisation use case)
**Implementation (2026-12-26):** Built: registered data-centre engines with their keys in the vault (#180), placement by data class and mode, with overflow when the own computers are busy (#250), the stored operational mode (#185), and the administrator's choice of the model (#445). To come: a NODE as an engine for others (#611), scaling by itself (#632), the record of what leaves (#623), and priority classes, time windows, a mode for each workspace and outside AI services with a budget (#591).

> **The rule in one line:** Everything that serves inference is a registered provider. The operational mode (100% Sovereign AI, Hybrid Mode, Cloud), set only by the administrator, is a hard sovereignty limit; within it, the administrator's preferences for cost, quality and speed choose the provider.
>
> **Change accepted (2027-01-02, #283):** The operational mode decides where the AI works. What may be looked up on the web is a setting of its own (ADR-044). While web browsing is off, which is the default, nothing changes: in 100% Sovereign AI nothing leaves except to registered business systems. When an administrator turns it on, checked search words and the addresses of public pages go to the chosen service, and nothing else. Wherever the mode is shown, it says so, and each search is in the egress audit.

### Context

ADR-007 sets four tracks in a fixed order, with Dynamo first. ADR-024 says
replica routing across NODEs comes first and Dynamo is one backend among
others. The architecture review (use cases 10, 14, 15 and 16) and the
large-organisation use case (`docs/developer/use-case-large-organisation.md`,
steps 4, 5, 7 and 8)
found:
- no way to register a data-centre engine, such as NVIDIA Dynamo in an
  organisation's own data centre, or to hold its credential;
- no definition of "the same model". ADR-007 forbids a smaller model, but
  doesn't say whether FP8 on Dynamo and Q4_K_M on a NODE are the same;
- session affinity stricter than needed. The KV cache matters only within a
  turn; the transcript survives (ADR-003), so a conversation can move between
  turns;
- no priorities. A batch job can slow everyone's chat.
- no rule for "local first, data centre or marketplace at peaks", no money
  budgets, and only one external AI provider, with its key in the
  environment.

**NVIDIA Dynamo** serves models through vLLM, SGLang or TensorRT-LLM, with an
OpenAI-compatible frontend. NVIDIA's deployment guidance says the frontend has
**no client authentication** and must sit behind an authenticating gateway or
ingress, never exposed to untrusted networks.

### Decision

**1. Providers.** Everything that serves inference is a registered provider:

| Kind | Examples |
|---|---|
| NODE replicas | NODEs of this Coordinator, each serving a model (ADR-024) |
| RPC cluster | a model split across GPU workers (ADR-024, advanced) |
| Data-centre engine | NVIDIA Dynamo, vLLM, SGLang, in the organisation's data centre |
| Federated peer | another Coordinator's export (ADR-040) |
| Marketplace | HUB capacity (ADR-037) |
| External API | an outside AI service, subject to the mode |

- A provider record holds: its endpoint, its kind, the models it serves, its
  **data-class ceiling** (ADR-037), its jurisdiction (ADR-040) and its
  credential.
- **Data-centre engines** are registered by an admin with an endpoint and a
  credential. The credential is kept in OpenBao, never in `.env`. The
  endpoint must be behind an authenticating gateway (API key, mTLS or OAuth
  client credentials). The Coordinator refuses to register an endpoint that
  answers without authentication.
- **NETTRADES' Dynamo install** for a customer's Kubernetes cluster includes
  that gateway.
- Health is checked like a NODE's (ADR-008), and fail-loud rules apply.

**2. Model identity.**
- A model is identified by: family and version, the weights checksum, and the
  quantisation class (`bf16/fp16`, `fp8`, `int8 / Q8`, `int4 / Q4`).
- A request names a model. It runs only on a provider serving **that
  identity**, or one the organisation has declared **equivalent** (for
  example, FP8 on Dynamo and Q8_0 on NODEs). Never a silently different
  model (ADR-007).
- Fine-tuned versions are separate identities (ADR-039).

**3. Placement follows policy, not a fixed order.** For each request the
Coordinator filters providers by:
1. model identity;
2. data class and jurisdiction;
3. operational mode (100% Sovereign AI, Hybrid Mode, Cloud; decision 8);
4. workspace (ADR-044).

It then orders what is left by the administrator's preferences and rules
(decision 9), and picks by priority class, measured latency and load.
ADR-007's failover tiers become the default order within the mode and can
be reordered; tier 6, fail loud, stays terminal.

**4. Affinity is per turn.** A turn runs to the end on one provider. The next
turn prefers the same provider, for its KV cache, but may move to another
provider with the same identity, which re-processes the transcript.

**5. Priority classes and quotas.**
- Classes, highest first: `interactive` (chat), `agent` (agent runs),
  `batch` (embeddings, bulk jobs), `training` (ADR-039).
- A higher class takes capacity first. Training is pre-emptible and must
  checkpoint (amends ADR-039).
- Quotas are set per application key and per workspace (ADR-044), in
  requests, tokens or GPU-seconds per period. Over quota gives 429 with
  `Retry-After`; there is no silent throttling.
- **Money budgets** for paid providers (the marketplace and external APIs),
  per workspace, per day and per month. Use is counted per workspace
  (showback); a provider that would exceed the budget is filtered out.
- **Savings are shown.** The dashboard shows, per workspace and per key, the
  tokens served on the organisation's own capacity, what the same tokens
  would have cost at the external provider's list price the admin chooses for
  comparison, and what paid providers actually cost. This is how an
  organisation sees its API costs fall.
- Paid providers are used only when the mode allows them (decision 8) and
  the administrator's rules choose them (decision 9).

**6. Overflow and time windows.**
- Within the mode (decision 8), a workspace's policy can say "prefer local
  providers; overflow to another provider when the expected wait for this priority class is above a target
  (for example 2 seconds to the first token for chat), and come back when the
  local queue clears". Per-turn affinity lets a conversation move between
  turns.
- A rule can have a **time window**, for example "marketplace only 08:00 to
  18:00 on weekdays".
- Placement **never buys from the organisation's own listing** on the
  marketplace (ADR-037).
- A data-centre provider publishes the limits its operators set (for example
  the GPUs inference may use). The Coordinator never asks for more. How many
  GPUs go to inference rather than research stays with the data-centre team,
  through Kubernetes quotas or Slurm partitions; NETTRADES doesn't replace
  that scheduling.

**7. External AI providers** (OpenAI, Anthropic, Google and others):
- **By default, keys live on the Coordinator only**, in OpenBao. NODEs and
  users never receive them. Requests go through the Coordinator, which adds
  the key, so a stolen computer holds no provider key. The administrator can
  also allow a key on chosen computers (below).
- A policy rule names the provider and model, and limits who may use it:
  - by workspace, role or NODE group;
  - by agent or task type (for example "the code review agent may use
    Claude");
  - by data class. An external API counts as data leaving the organisation,
    so it is used only in Cloud mode (decision 8), and only for the classes
    the policy allows.
- Each provider is used under its commercial API terms with an organisation's
  API key. Consumer subscriptions are not API keys and are never used.
- **Two ways to give a few computers a provider:**
  - **On the Coordinator, limited to a NODE group** (recommended). The key
    stays in OpenBao, so it never sits on the computers, and use is metered
    and audited centrally. For example, "the five computers in Design may use
    Claude for the code review agent".
  - **On the computer itself**, where the administrator allows it for chosen
    NODEs. The key is stored in that NODE's OS keychain and used only by that
    computer. The NODE still applies the Coordinator's mode and data
    classes, so outside Cloud mode the key is not used. It reports usage
    counts, never content, in its heartbeat. The dashboard lists which
    computers hold keys, and the administrator can remove a key remotely.
- **A NODE with no Coordinator** may hold a provider key in the OS keychain,
  entered by the person using it, for their own use.
- **GitHub Copilot is a client, not a provider.** It has no general model
  API. Copilot connects **to** NETTRADES through NETTRADES' MCP server
  (ADR-032, ADR-044); NETTRADES never routes requests to Copilot.

**8. The operational mode is the sovereignty limit, and the administrator sets it.**

Sovereignty is never weighed against cost, quality or speed. It is a hard
limit, set first and set only by the administrator. The limit is the
existing operational mode, unchanged:

| Mode | Button | Behavior |
|---|---|---|
| **100% Sovereign AI** | 🔴 | All requests to local GPUs. External APIs disabled. |
| **Hybrid Mode** | 🟡 | Local first. Use GPU marketplace when local capacity exceeded. |
| **Cloud** | 🟢 | Local GPUs → GPU Marketplace → External APIs (user-selectable) |

**What each mode covers:**
- **"Local GPUs" means all the organisation's own computing:** the GPUs and
  CPUs in its PCs and workstations (NODEs and GPU workers), and the servers
  in its own data centre, for example H100, H200 or RTX 6000 servers running
  NVIDIA Dynamo, vLLM or llama.cpp. An organisation with its own
  data centre can run in 100% Sovereign AI and use all of it.
- **An organisation with several sites** counts its own Coordinators as
  its own computing too. In 100% Sovereign AI, work may move between them
  only when the administrator has connected them (ADR-040). The traffic is
  encrypted (WireGuard and mTLS), stays within the jurisdictions the
  administrator allows, and uses only the organisation's own
  infrastructure: direct peering, or the organisation's own broker, for
  example its main data centre acting as its private HUB. It never passes
  through the nettrades.ai HUB.
- **Hybrid Mode** adds the NETTRADES GPU marketplace, used only when the
  organisation's own capacity is exceeded.
- **Cloud** adds external AI providers, for example Anthropic (Claude),
  OpenAI (ChatGPT) and Google (Gemini). The administrator chooses which, and
  users choose among those allowed, by performance and price (decision 9).
  GitHub Copilot has no general model API, so it is never a provider; it
  connects to NETTRADES as a client (decision 7).

This decision adds only the rules that make the mode hold:

- **A new installation starts in 100% Sovereign AI.** Nothing leaves
  until an administrator chooses otherwise.
- **The data class narrows the mode; it never widens it** (ADR-037,
  ADR-038). In Cloud mode, work classed `network` or `organisation` still
  never leaves. The marketplace takes only the classes its provider tier allows.
- **Only the administrator changes the mode**, with step-up sign-in
  (ADR-034). Each change is audited (ADR-038). Moving towards Cloud shows,
  before it applies, what may now leave and where to.
- **The administrator may set a different mode per workspace** (ADR-044),
  for example one department in 100% Sovereign AI and another in
  Hybrid Mode. A workspace admin can
  make their workspace stricter, never looser.
- **Nothing else can loosen the mode:** not a preference, rule, budget,
  application key, user, agent, LangGraph workflow or tool call, and not
  overflow at peak demand. When no allowed provider is available, the
  request waits or fails loudly (ADR-007 tier 6). It never leaves.
- **Enforced in one place.** The Coordinator checks the mode and data class
  at the single point where any request leaves for a provider, outside the
  LangGraph workflows. The NODE daemon applies the same check to any
  provider key it holds, so outside Cloud mode a NODE-held external key
  is not used. Until the provider gateway exists (decision 1), every
  component that can send a request out calls the same check.
- **Stored on the Coordinator, and it fails closed.** The mode is kept in
  the Coordinator database (ADR-002), with a record of every change written
  in the same transaction as the change. A change that can't be saved is
  reported as an error, and the previous mode stays in force. If the mode is
  unset or can't be read, 100% Sovereign AI applies.
- **What counts as the organisation's own computing** is decided by where a
  request goes: loopback and private addresses, single-label host names (the
  Coordinator's own services on its internal network), and the servers the
  administrator registers or lists as its own, such as its data-centre
  engines (decision 1). Everything else is outside the organisation. The
  nettrades.ai HUB is outside it too, so any of the organisation's requests
  that would reach the HUB (the marketplace, overflow, or a request passed to
  the HUB) needs Hybrid Mode or Cloud.
- **The mode limits where the organisation's own requests go.** Selling
  spare capacity on the marketplace brings other organisations' work in and
  sends none of the organisation's data out, so it is a separate choice of the
  administrator, off by default and possible in any mode (ADR-037). Buyers'
  work runs only in gVisor sandboxes, on whole computers that never serve the
  organisation at the same time, so only hardware gVisor can sandbox is sold
  (ADR-037, #201).
- **A tighter mode applies at once**, including to conversations already
  running: at its next turn, a conversation that was using a destination the
  new mode doesn't allow moves to the organisation's own computing
  (decision 4).
- **Enrolled NODEs: stricter wins.** For an enrolled NODE, the Coordinator's
  mode and policy are a ceiling, and settings on the computer can only be
  stricter:
  - a person at the computer can switch an API format off but not on
    (ADR-044 decision 5), and can't loosen the mode;
  - in 100% Sovereign AI the NODE sends nothing to an external provider,
    even if someone adds a provider key on that computer;
  - the Launcher shows these settings greyed out, with "Set by your
    organisation", as it does for host-safety settings (ADR-046);
  - a NODE that can't reach its Coordinator keeps the last policy it
    received, and never falls back to a looser one. A permission to send
    work outside the organisation (Hybrid Mode or Cloud) lapses when the
    NODE hasn't heard from its Coordinator for a set time (15 minutes by
    default), so a change to a stricter mode can't be missed for long.
    Serving on the organisation's own computing carries on.
- **Tools follow the mode too.** An agent's call to an external MCP server
  or tool sends data out, so it counts like an external API: Cloud only,
  within its data classes. The organisation's own business systems,
  registered by the administrator as connectors (ADR-043, ADR-044
  decision 4), work in every mode, limited to the data classes each
  registration allows.
- **Proof of what left.** Every request, tool call or transfer that leaves
  the organisation's own computing is recorded in the egress audit
  (ADR-038), with the mode and the rule that allowed it. An administrator
  can show what left, when and why, and that in 100% Sovereign AI nothing
  went anywhere except the organisation's own computing and its registered
  business systems.
- **One control panel.** The Coordinator is where an organisation governs
  all of its AI use, on the Coordinator and on every enrolled NODE: its own
  models, the GPU marketplace and external providers.

**9. Within the mode, the administrator's preferences decide.**
- In **Cloud** mode the choice between external providers is by
  **performance and price**: the administrator lists the providers and
  models allowed, and sets the defaults; users pick among those allowed
  ("user-selectable"), within budgets.
- The administrator orders the providers the mode allows by **cost**,
  **model quality** (scores on the organisation's evaluation suite for that
  kind of task, ADR-039) and **speed** (time to the first token, queue
  length), in the admin screens.
- **Rules** narrow or change the choice per workspace, NODE group, agent or
  task type, priority class or time window. Example, in Cloud mode: "on weekday
  afternoons, if the local wait is over 2 seconds, use the marketplace for
  `shareable` work, and Claude for the code review agent, up to 500 a month".
- **The admin screens** show the mode first, then each rule in plain words,
  with a "what would happen" preview for a sample request: the provider
  chosen, and why each other provider was excluded (by the mode, the data
  class, or a preference). Changes are audited and can be undone.
- **The same settings** are in the Launcher for a NODE with no Coordinator,
  which also starts in 100% Sovereign AI.

**10. Use of an organisation's data for NETTRADES model training.**
- **Only in Cloud mode, and only with a separate opt-in.** Choosing Cloud
  doesn't turn it on. In 100% Sovereign AI and Hybrid Mode it is impossible.
- **Off by default.** The administrator turns it on explicitly, under a
  written agreement, and can turn it off at any time. Data already used is
  handled as the agreement says.
- **Narrowed by data class:** only the classes the administrator selects
  (for example `shareable`). Sovereign classes (`network`, `organisation`)
  are excluded unless the administrator gives explicit consent for that
  class and that use, as ADR-039 requires.
- **De-identified before it leaves**, recorded in the audit log (ADR-038),
  and kept separate from each organisation's own fine-tuning (ADR-039),
  which never needs this opt-in because it stays on the organisation's own
  capacity.
- **External providers' terms are separate.** Whether Anthropic, OpenAI or
  Google may train on requests sent to them is set by their API terms, not
  by this opt-in. The admin screen shows each provider's terms next to it.

### Consequences

- An organisation's own Dynamo becomes a governed provider, with its
  credential in OpenBao and its data-class ceiling enforced.
- Failover never quietly changes the model, and organisations can still
  declare equivalents.
- Conversations survive the loss of a provider between turns.
- Placement needs provider and model registries in the Coordinator database
  (ADR-041 migrations).

### Alternatives considered

- **Keep ADR-007's fixed order.** Rejected: an office with no data centre
  would always start at a missing track, and policy can't express "this department
  only on our own GPUs".
- **Any quantisation of a model counts as the same model.** Rejected: answers
  differ measurably, which is what ADR-007 exists to prevent.
- **Expose Dynamo directly.** Rejected: it has no client authentication.

### Exit criterion

- A Dynamo endpoint behind a gateway is registered with its key in OpenBao.
  An endpoint without authentication is refused.
- A request for a Q4 identity never runs on an FP8 provider unless they are
  declared equivalent (tested both ways).
- Turn 2 of a conversation runs on another provider after turn 1's provider
  is removed (tested).
- Under load, a `batch` job never delays `interactive` requests beyond a set
  target.
- With the local queue over its target, chat overflows to the data-centre
  provider and returns when the queue clears (tested).
- An external provider's key held on the Coordinator is never sent to a
  NODE, and a request whose data class the rule doesn't allow is refused
  (tested).
- In 100% Sovereign AI, with every local GPU down and a rule preferring the lowest
  cost, a request fails loudly and nothing reaches the marketplace or an
  external API, including through a NODE-held key (tested).
- In Cloud mode, a `network`-class request never leaves the organisation
  (tested).
- In 100% Sovereign AI, a request is served by a data-centre engine the
  organisation registered (for example Dynamo on its H100 servers) when the
  NODEs are busy, and never by the marketplace (tested).
- With Cloud mode on and the training opt-in off, no data is ever exported
  for NETTRADES training. With the opt-in on, only the selected data classes
  are exported, de-identified, and each export is audited (tested).
- A workspace admin can't set a looser mode than the administrator set
  (tested).
- With the mode unset or unreadable, requests are handled as in 100%
  Sovereign AI. A mode change that can't be saved is reported as an error,
  and the previous mode stays in force (tested).
- After the mode is tightened, the next turn of a running conversation never
  goes to a destination the new mode forbids (tested).
- An enrolled NODE refuses a local setting looser than its Coordinator's,
  and keeps the last policy it received while the Coordinator can't be
  reached. After the set time without contact it stops sending anything
  outside the organisation, and starts again only with a current policy
  (tested).
- In 100% Sovereign AI an agent can't call an external MCP server or tool
  that isn't a registered business system, and each call that leaves the
  organisation in Cloud mode appears in the egress audit (tested).
- An organisation in 100% Sovereign AI can sell spare capacity when the
  administrator turns selling on. None of its own requests reach the
  marketplace, sold work can't reach its internal network, and a computer
  that gVisor can't sandbox, or that people use, can't be sold (tested).
- A marketplace request allowed only in the EU/EEA is placed only on
  listings verified to be in the EU/EEA, and fails loudly when there are
  none. With no allowed jurisdictions set, the marketplace isn't used
  (tested).
- A confidential marketplace request is placed only on a listing in the
  chosen region whose site holds a verified, unexpired certification for
  the chosen standard, and fails loudly when there is none (tested).
- Changing the mode needs step-up sign-in, is audited, and the next request
  follows it. The "what would happen" preview predicted the provider
  (tested).
- A provider key added to one enrolled NODE, with the administrator's
  permission, is used only by that NODE, appears in the dashboard, and is
  removed remotely (tested).

### References

- NVIDIA Dynamo secure deployment guidelines: https://docs.nvidia.com/dynamo/dev/security/secure-deployment-guidelines
- Run:ai Dynamo deployment (endpoint not protected without a gateway): https://run-ai-docs.nvidia.com/self-hosted/tutorials/inference-tutorials/disaggregated-dynamo
- NVIDIA Slinky (Slurm on Kubernetes): https://github.com/SlinkyProject
- Anthropic commercial terms: https://www.anthropic.com/legal/commercial-terms
- GitHub Copilot SDK: https://docs.github.com/en/copilot

---

<a id="adr-046"></a>
## ADR-046 — NODE host safety and idle capacity

**Date:** 2026-12-17
**Status:** **Accepted (2026-12-18)**
**Implementation (2026-12-26):** Built: the safety limits that are always on (#171, #172), and the engine with reduced rights on Linux (#190). To come: the modes and their settings (#173, #174, #175), and reduced rights on Windows (#245) and macOS (#246).

> **The rule in one line:** A NODE keeps safety limits always on, and lends more capacity when nobody uses the computer, without recording anyone's activity.

### Context

A NODE runs on someone's computer. In the November tests, inference took the
GPUs from the desktop until the AMD rig was switched to headless mode by hand.
Office computers are idle for hours, so a NODE that always holds back wastes
capacity. The full design is `docs/developer/node-host-safety.md` (#169).

### Decision

- **Safety limits that are always on** (#171, #172):
  - a GPU memory reserve through llama.cpp's `--fit-target`, and no
    hard-coded `-ngl`;
  - small GPU batches on a display GPU;
  - low priority, and cores left for the person;
  - a system-memory cap, with the engine stopped first when memory runs out.
- **Modes:**
  - **Shared** when someone uses the computer, or when that is unknown;
  - **Available** when it has been idle for the idle time (15 minutes; 2 in
    quiet hours; at once when locked);
  - **Paused** above the temperature limit, on battery, or on request.

  Leaving Available takes about 2 seconds, with no reload by default.
- **No record of anyone's activity:** signals are read live and forgotten. The
  Coordinator sees only current capacity.
- **Settings** on the Coordinator for the organisation, and the same settings
  in the Launcher for a NODE with no Coordinator. On an enrolled NODE a value
  the Coordinator sets wins, and the Launcher shows it greyed out, with "Set
  by your organisation"; Pause is always available to the person at the
  computer. If the Coordinator can't be reached, the last copy applies.

### Consequences

- NODEs can run on desktops people use, and give more capacity when nobody is
  there.
- Training (ADR-039) runs where capacity is idle, and must be pre-emptible
  (ADR-045).

### Exit criterion

The use cases in `node-host-safety.md` section 13 pass on Windows and Linux.

---

<a id="adr-047"></a>
## ADR-047 — One NODE daemon for every NODE role

**Date:** 2026-12-17
**Status:** **Accepted (2026-12-18)** (amends ADR-019, ADR-023 and ADR-030)
**Implementation (2026-12-26):** Built: the Go daemon runs the desktop NODE and the GPU worker (#181), and the installers use it (#322). To come: WireGuard built into the program on Linux and macOS (#101).

> **The rule in one line:** One Go NODE daemon runs every NODE role; `spoke-agent.py` is retired.

### Context

ADR-030 gives process supervision, GPU telemetry and WireGuard to the Go
daemon, and forbids them to Python. The GPU worker is still
`scripts/spoke-agent.py`, a Python program that runs `rpc-server` and
`wg-quick`. There are three hardware detectors (`scripts/lib/detect.py`,
`spoke-agent.py`, the daemon's `internal/gpu`), and ADR-019 knows of two.
ADR-023 has the Launcher supervise modules, but a headless NODE has no
Launcher running.

### Decision

- **The Go NODE daemon runs every NODE role:**
  - the engine (`llama-server`);
  - the GPU worker (`rpc-server`, under its own account, with the safety
    limits of ADR-046);
  - modules (ADR-023);
  - WireGuard.

  The Launcher shows and configures them; it supervises nothing.
- **Enrolment and heartbeats** (ADR-034 decision 9) are done by the daemon,
  for every role.
- **`spoke-agent.py` is retired** once the daemon covers the GPU worker. Until
  then it receives fixes only.
- **The daemon's detector (`internal/gpu`) is the runtime source of truth.**
  `scripts/lib/detect.py` stays only for installer-time manifests; the schema
  is shared.

### Consequences

- One signed binary per platform for every NODE role, updated by ADR-041's
  mechanism.
- GPU workers get the same service, signing and update path as NODEs on
  Windows, macOS and Linux.
- The GPU worker's Python install steps (`install-spoke.sh`) become the
  daemon's installer.

### Exit criterion

The AMD rig runs as GPU workers using only the NODE daemon. No Python process
runs on it, and its GPU memory reserve and memory cap are in force.
---

<a id="adr-048"></a>
## ADR-048 — NODE fleet: discovery, enrolment at scale, shared computers and the model cache

**Date:** 2026-12-17
**Status:** **Accepted (2026-12-18)** (extends ADR-034 decision 9)
**Implementation (2026-12-26):** Built: enrolment with a single-use token and a key for each computer (#162), the Coordinator's certificate pinned at enrolment (#192), tokens on the screen (#272), and the rule where models come from (#310). To come: finding the Coordinator (#666), pairing codes, fleet tokens and silent installation for whole rooms (#591), and the Coordinator's model store (#617).

> **The rule in one line:** NODEs find their Coordinator, appear in the dashboard, enrol by code or fleet token, share one model store, and download models from the Coordinator's cache.

### Context

A computer room or an office floor has dozens of identical
computers, often re-imaged every night. ADR-034 decision 9 enrols one NODE
with one single-use token, typed by hand. The use case in
`docs/developer/use-case-large-organisation.md` (steps 1 and 2) found:
- a NODE has no way to find its Coordinator, except the old `spoke-agent.py`
  (mDNS);
- an administrator can't see computers that aren't enrolled yet;
- one token per computer doesn't work for a room of 40;
- on Linux the NODE installs as a per-user service with models in the user's
  home, so on a shared computer each person downloads every model again and
  the service stops at sign-out;
- a re-imaged room downloads every model from the internet again.

### Decision

1. **The NODE finds its Coordinator** by, in order:
   - its configuration, set by the installer or device management;
   - a DNS service record, `_nettrades._tcp.<domain>`, which works across
     subnets;
   - mDNS on the local subnet.
2. **The Coordinator lists NODEs that aren't enrolled.** An unenrolled NODE
   announces only its computer name, NODE version and key fingerprint, never
   anything about its users. The dashboard shows them as "found, not
   enrolled". Announcing can be turned off.
3. **Three ways to add a NODE:**
   - **Pairing code:** the NODE shows a short code (in the Launcher, or in the
     log of a headless computer). An admin types it in the dashboard, checks
     the computer name and fingerprint, and approves. The NODE collects its
     credential by polling, so the Coordinator never connects to the NODE.
   - **Fleet token**, for roll-outs by device management: it names a NODE
     group (for example "Computer room 2"), has a maximum number of uses and
     an expiry, is audited on each use, and can be revoked.
   - **Single-use token** (ADR-034 decision 9), for one-off computers.

   **The NODE checks the Coordinator too.** Discovery by DNS or mDNS is
   only a hint. A fleet token or single-use token carries the fingerprint
   of its Coordinator's key, and the NODE presents it only to a Coordinator
   with that key. With a pairing code, the Launcher (or the log of a
   headless computer) shows the Coordinator's name and fingerprint, and the
   admin confirms them before approving. After enrolment the NODE pins the
   Coordinator's certificate, and the Coordinator issues the NODE's own
   certificate (ADR-044 decision 2).
4. **Shared computers:** the NODE service and its model store are
   machine-wide on every operating system. A person's chats belong to their
   signed-in account (ADR-034), never to the computer.
5. **The model cache:** the Coordinator keeps the models its NODEs use,
   addressed by SHA-256 (ADR-041), and NODEs download from it on the local
   network before trying the internet.
6. **Silent install:** the NODE installer takes its Coordinator address and
   fleet token as installer options, for Intune, Configuration Manager,
   Ansible and similar tools.

### Consequences

- A room is added in one step; a re-imaged room is back in minutes.
- The Coordinator needs disk space for the model cache.
- Discovery adds a small, documented announcement on the local network.

### Alternatives considered

- **The Coordinator scans the network for NODEs.** Rejected: it looks like an
  attack to security tools, and it needs the Coordinator to reach the NODE.
- **One shared secret for all NODEs.** Rejected: one leak enrols anything
  (this is what enrolment replaced).

### Exit criterion

- Forty NODEs installed silently with one fleet token appear in the
  dashboard in the right group; the 41st use is refused.
- A NODE with only a DNS service record finds its Coordinator on another
  subnet.
- A pairing code enrols a headless NODE without the Coordinator connecting
  to it.
- A NODE given a fleet token never presents it to a Coordinator with a
  different key, even when that Coordinator answers discovery first
  (tested).
- After re-imaging, a NODE gets its model from the Coordinator's cache, and
  the checksum matches.
- On Linux, a second person signing in to the same computer uses the same
  model files.

---

<a id="adr-049"></a>
## ADR-049 — The autonomy kernel: agent identity, policy, approvals, budgets, events and the kill switch

**Date:** 2026-12-23
**Status:** **Accepted** (builds on ADR-029, ADR-034, ADR-038, ADR-044 and ADR-045)
**Implementation (2026-12-26):** Nothing yet (#293). Until it is built, agents only read and propose (#268).

> **The rule in one line:** Every agent action is taken by an agent principal, allowed by a versioned Cedar policy before it runs, held for approval above its limits, paid from a budget, recorded with its reasons, and stoppable by a kill switch.

### Context

NETTRADES is meant to grow from an assistant into an Autonomous Enterprise
Platform, one supervised step at a time
(`docs/developer/capabilities-and-use-cases.md` §5). Autonomy grows in
levels, chosen per process: L0 assist, L1 act on request, L2 delegated
tasks, L3 supervised processes, L4 goal-driven, L5 self-improving. Every
level above L0 needs the same foundations, the **autonomy kernel**
(issue #293). Agent Studio (ADR-042) needs the kernel's identity and
policy before an assistant can act.

Today an agent acts with the service key, and nothing checks, limits,
pauses or explains what it does. That is acceptable for answering
questions (L0). It is not acceptable once an agent writes to a business
system.

This ADR decides what L1 and L2 need. L3 to L5 (process definitions,
limits that rise with evidence, simulation, outcome evaluation, goals) get
their own ADRs when they are built.

### Decision

1. **Agent principals.** Every assistant, automation and built-in agent
   acts as an agent principal: a NETTRADES principal (ADR-034) of kind
   `agent`, with its own roles, limits, budget and a named owner, scoped to
   a workspace (ADR-044). Never a person's credentials, and never the
   service key. When a person starts an action, both the person's roles and
   the agent's policy must allow it.
2. **One policy engine: Cedar, in process.**
   - Policies are declarative rules over principal, action, resource and
     context (amount, data class, time, autonomy level). They are versioned
     in `nettrades_infra`, and every change is audited.
   - Every action is checked before it runs: each connector write (through
     the Connector Gateway, ADR-043), each tool call, each spend. The
     decision and the IDs of the policies that decided it are recorded.
   - The engine runs inside the Coordinator through its Rust core's Python
     binding. A Coordinator gets no extra service (small profile, R10).
     Cedar can be analysed: the platform can prove that a policy change
     grants nothing beyond what it intends before it is enabled.
   - **Fail closed:** if a policy can't be evaluated, the action is denied
     and the reason recorded (ADR-007).
   - The engine sits behind one interface, so it can be replaced without
     changing the policies' meaning for callers.
   - **What the agent has read counts.** A task that took in text from
     outside the organisation (a web page, an e-mail, an uploaded file) is
     marked. The policy sees the mark, and from then on an action that
     changes, sends or spends something needs an approval, unless a policy
     allows exactly that action.
3. **Approvals.** An action above a limit (amount, quantity, data class,
   time window, or a type the policy marks) waits for approval. Approval
   chains are set by amount and type. Approvers are notified (#266) and
   approve in the admin console (#272) or on a phone. **A time-out denies**;
   nothing is approved by waiting. Each approval is audited with who
   approved and what they saw.
4. **Budgets.** Compute, money and API spend have limits per agent, per
   process and per workspace (ADR-045 quotas). An action that would exceed
   a budget is refused or sent for approval, as the policy says. Spend is
   recorded when it happens, not estimated afterwards.
5. **Events.** Agents subscribe to events; they don't poll.
   - Events are written through the transactional outbox (ADR-029), in the
     same transaction as the change, in a CloudEvents envelope.
   - On the Coordinator: PostgreSQL `LISTEN/NOTIFY` wakes listeners, and
     Valkey Streams carry durable queues with consumer groups. **No Kafka
     on the Coordinator**: one organisation's volume doesn't need it, and a
     Kafka cluster would undo the small profile (R10) and complicate
     upgrades (ADR-041).
   - The HUB may choose NATS JetStream or a Kafka-compatible broker later,
     by measured load. The envelope stays the same, so producers and
     consumers don't change.
6. **Kill switch.** A stop per agent, per workspace and for the whole
   Coordinator. It refuses new actions at once and finishes or compensates
   the ones in flight (ADR-029 sagas). Stopping is audited, and restarting
   needs an administrator.
7. **Explainability.** Every action records its inputs (or their hashes,
   for data the audit must not hold), the policy decision and policy IDs,
   the model identity and version (ADR-045), the assistant version
   (ADR-042), the approval if any, and the result, in the hash-chained audit
   (ADR-038). The question "why did this happen?" is answered from the
   audit alone.
8. **Autonomy level per process.** An administrator sets the highest level
   each agent or process may use, from L0 to L2 in this phase. The default
   for a new agent is L1 (it asks before it acts). A level can be lowered
   at any time; raising it is audited.
9. **Every limit is visible and adjustable** by an administrator: policies,
   approval chains, budgets, levels and the kill switch, in the admin
   console, with a test run of a policy change against recorded actions
   before it is enabled.

### Consequences

- No connector write happens without a policy decision, and every write
  can be explained.
- An agent can be stopped in one action, and what it was doing is
  completed or undone.
- Policies are a new thing for administrators to write. The console
  offers templates for common limits (amount, data class, working hours).
- Cedar is a dependency of the Coordinator, pinned like any other, with
  its Rust core built for each platform the Coordinator supports.

### Alternatives considered

- **Open Policy Agent (Rego) as a sidecar.** Rejected: another service in
  every Coordinator, against the small profile (R10). Rego is harder to
  analyse for "what can this change grant", and each check becomes a
  network call.
- **Keycloak authorization services.** Rejected: the policies need the
  request's amount, data class and autonomy level, which Keycloak does not
  see; and authorization would depend on the identity server being up for
  every action.
- **Rules written in Python in each agent.** Rejected: they can't be
  reviewed, versioned or analysed in one place, and an agent could skip
  them.
- **Kafka for events.** Rejected for the Coordinator (decision 5).

### Exit criterion

- No connector write happens without an allowing policy decision; a write
  attempted with no matching policy is refused and recorded (tested).
- A policy that can't be evaluated denies the action (tested).
- After a task has read text from outside, an action that sends, changes or
  spends something waits for approval (tested).
- An action above its limit waits for approval; a time-out denies it.
- The kill switch refuses new actions from all agents within one second,
  and in-flight transactions are completed or compensated.
- Every action in a test run can be explained from the audit alone: who,
  which policy, which model and version, which approval.
- A Coordinator on the small profile runs the kernel with no extra
  service.

---

<a id="adr-050"></a>
## ADR-050 — The NODE's agent runtime: one tool loop in the Go daemon

**Date:** 2026-12-26
**Status:** **Accepted** (builds on ADR-030, ADR-033, ADR-044, ADR-046 and ADR-047; acts through ADR-049 when enrolled)
**Implementation (2026-12-26):** Nothing yet. The order is #645, #646, #647, #648.

> **The rule in one line:** On a NODE, the agent loop (plan, call a tool, observe, repeat) runs in the signed Go daemon, with the same tool contract and the same approval rules as the Coordinator; the Launcher only shows the conversation and asks the person.

### Context

The NODE serves models through the OpenAI and Anthropic API shapes, and
ADR-044 decision 4 makes its chat an MCP host: local MCP servers, off by
default, each approved by the person at the computer, each tool call that
changes something confirmed. No ADR decides **what runs the loop** that
calls those tools, keeps the conversation's state and stops when a tool
needs approval.

That loop is what turns a model server into an assistant that can replace
a hosted one: work over local files, use MCP tools, retrieve from the
person's documents, run a step of code, and stop to ask before it changes
anything. There are three places for it, and two of them are wrong:

- **Python on the NODE** (LangGraph, as on the Coordinator). ADR-030 keeps
  Python off the NODE: one signed binary, no interpreter to patch, nothing
  for a user to install.
- **In the Launcher's main process.** Fast to write, but the rules would
  then hold only for the Launcher: the daemon's API is used by editors,
  scripts and the CLI (ADR-044), and a rule enforced in the UI can be
  skipped by any of them. #310 already had to put the `cache` model-source
  rule in the daemon for this reason.
- **In the daemon.** One place for the loop, the tool permissions, the
  audit and the limits, whoever calls.

### Decision

1. **The loop runs in the NODE daemon** (`nettrades-node/internal/agent`): a bounded
   tool-calling loop over the local engine. Each run has a step limit, a
   time limit and a token budget, and can be stopped at once.
2. **Tools come from three places, all described the same way (MCP tool
   schemas):**
   - local MCP servers approved by the person (ADR-044 decision 4);
   - built-in tools in the daemon: read and search files in folders the
     person chose, and retrieval over a local knowledge base (decision 4);
   - when enrolled, tools the Coordinator offers (Connector Gateway tools,
     #268), called through the Coordinator, never directly.
3. **Approvals are the daemon's, shown by the Launcher.**
   - A tool call that reads runs if the tool is allowed; one that changes
     something waits in the daemon's approval queue until the person
     answers in the Launcher, unless they allowed that tool permanently.
   - The same rule holds for a run started through the API: the call waits,
     or is refused if no person can answer (a headless NODE).
   - Every tool call is written to the NODE's local audit log with its
     arguments' digest and the decision.
4. **Local knowledge base.** Documents the person adds are split, embedded
   by the local engine and stored on the computer in a cgo-free store; the
   daemon answers with citations. Nothing leaves the computer.
5. **Code and commands run outside the daemon**, in a child process in the
   strictest sandbox the platform offers (#245, #246; Linux namespaces and
   seccomp), with no network unless the person allows it for that run.
   Until a platform's sandbox exists, the tool is not offered there.
6. **One policy language with the Coordinator.**
   - On its own, the NODE uses its local settings.
   - Enrolled, the Coordinator's policy is the ceiling (as for the
     operational mode and the model source): it can switch tools off, limit
     them, or require approval, and a local setting can only be stricter.
     When ADR-049 is accepted, that policy is Cedar, checked in the daemon
     with `cedar-go`, so a rule means the same on both tiers.
7. **The Coordinator's LangGraph runtime is unchanged.** It stays the
   multi-agent, multi-user layer (teams, the expert loop, autonomy levels
   above L1). The NODE's runtime is the personal layer, at L0 and L1.
8. **API.** The daemon exposes runs through the Responses API shape
   (tool calls, approval-required events) behind the same application keys
   (ADR-044), so an editor gets the same behaviour as the Launcher.

### Consequences

- The assistant a person uses offline has the same safety rules as the
  organisation's, enforced in the one signed binary.
- The NODE stays as easy to install, set up and use as LM Studio (#296):
  the loop is part of the one signed binary, so there is nothing more to
  install, and the person turns it on with a switch in the Launcher.
- The daemon grows: the loop, a knowledge-base store and an approval queue.
  Each is its own package with its own tests, and each is off until the
  person turns it on (the NODE starts as a plain model server).
- The sandbox work (#245, #246) gates code execution on Windows and macOS.
- Build order: the loop with read-only built-in tools and approvals (#645);
  then local MCP servers (#646); then the knowledge base (#647); then code
  execution where the sandbox exists (#648).

### Alternatives considered

- **Python (LangGraph) on the NODE.** Rejected: ADR-030 keeps Python off the
  NODE.
- **In the Launcher's main process.** Rejected: the rules would hold only for
  the Launcher, not for editors, scripts and the CLI, which use the daemon's
  API directly.

### Exit criterion

- A run ends at its limit of steps, time or tokens, and at a stop, and says
  why (tested).
- A tool call that changes something never runs before the person's answer,
  and is refused on a computer where no one can answer (tested).
- The same rules hold for a run from the Launcher and one through the API
  (tested).
- A local setting can't loosen the Coordinator's policy (tested).
- Code execution isn't offered on a platform without a sandbox (tested).

---

<a id="adr-051"></a>

## ADR-051 — The agent marketplace

**Date:** 2026-12-26
**Status:** **Accepted** (builds on ADR-037, ADR-042 and ADR-049)
**Implementation (2026-12-26):** Nothing yet (#430).

> **The rule in one line:** An agent is shared or sold as a signed package of text and scripts, runs only on the buyer's own NETTRADES, and gets no more than the buyer's administrator approved.

### Context

Somebody who built a good agent should be able to share or sell it, and another organisation should be able to run it with its own models, also without a connection. The research and the full design are in `docs/developer/agent-standards-and-marketplace.md`.

### Decision

1. **The package** is a valid Agent Plugin (open format) with Agent Skills in it, and a folder `ai.nettrades/` for the assistant definition (ADR-042), permissions, tests and the list of contents. It holds no program, container image, hook, MCP server that starts as a program, password, or knowledge of the organisation that built it. Agent Studio exports the same package.
2. **Where it runs:** on the buyer's Coordinator or NODE, with the buyer's models. The HUB lists, sells and delivers. It never runs an agent, and neither the HUB nor the seller learns how one is used. A rating is what a buyer chooses to write. Scripts run only where the NETTRADES sandbox is; a NODE without it takes only packages without scripts.
3. **Signatures:** the seller signs every version. NETTRADES adds a second signature after automatic checks and tests in its sandbox, and after a review by a person where the agent can change something, use the network or work with confidential data. An organisation's own agents are signed with its own key and stay in its own catalogue.
4. **Installation** needs an administrator, who sees the permissions in plain words, connects the tools to the organisation's own systems, and chooses the workspace, the budget and the level of autonomy (ADR-049). An update that asks for more needs a new approval.
5. **In 100% Sovereign AI** the package, its licence, its updates and the list of withdrawn versions can be brought as files. Checking them needs no connection.
6. **The publisher is the seller,** and is named in every listing with verified details. NETTRADES is the seller only of packages it publishes itself. Money goes through the licensed payment provider (ADR-037). Prices are free, one payment, or a subscription. When a licence ends, the agent takes no new work after a period of grace; data and results stay.
7. **Everything in a package is readable** for the buyer's administrator.
8. **Withdrawal:** a signed list of versions, packages and seller keys. A version withdrawn for safety stops, and the administrator is told why.
9. **To begin with:** sellers and buyers in the United Kingdom and the European Economic Area. Agents of other publishers only read and propose; those that change something come later. Not accepted: what `ETHICAL-STATEMENT.md` prohibits, uses that the EU AI Act calls high-risk, and advice that needs a licence which the seller doesn't have.

### Consequences

- An organisation can share agents between its own Coordinators, as files, before the HUB exists.
- Before the first paid package, a lawyer confirms the contracts, and a tax adviser who accounts for VAT: in the EU a platform can count as the supplier of an electronic service to a consumer.
- NETTRADES's share is in the terms for sellers, not here.

### Alternatives considered

- **Agents that the HUB runs.** Rejected: the buyer's data would leave the buyer's network.
- **NETTRADES sells everything itself,** as some shops do. Rejected: it would hold the money (ADR-037) and answer for every agent as its seller.

### Exit criterion

- A package from one computer is installed on another that has never had a connection, and runs there on a local model.
- A package with a changed byte, a missing signature, an undeclared permission, a program, or a withdrawn version is refused, and the screen says why.
- Nothing leaves the network while an agent is installed and used in 100% Sovereign AI (measured).

### References

- `docs/developer/agent-standards-and-marketplace.md`, issue #430

---

<a id="adr-052"></a>
## ADR-052 — What the platform must always be

**Date:** 2026-12-26
**Status:** **Accepted**

> **The rule in one line:** Secure and private first; then data-safe, honest when it fails, easy to use, scalable, and easy to deploy, update and maintain. Every change is measured against this.

### Context

The other ADRs each settle one question. The qualities behind them were never
written down in one place, so each contributor, human or AI, had to infer them.

### Decision

Every change keeps all of these. When two pull in different directions, the
one higher in the list wins.

| # | Quality | What it means here | How it is shown |
|---|---|---|---|
| 1 | Secure and private | Nothing is open or shared unless an administrator allows it. What can't be protected isn't offered; there is no weaker fallback. This comes before revenue. | Access tests for each route and each role; the egress record |
| 2 | Data-safe | Installing, updating and repairing never delete people's data. Only a reset that asks for confirmation does. | Tests with existing data; restored backups |
| 3 | Correct, and honest when it fails | No silent change of model, no hidden error, no half-finished write. A message says what happened and what to do. | A failing test first; transactions; fault tests |
| 4 | Easy to use | It works after installation without a terminal and without reading a manual. Good defaults; every behaviour can be seen and changed by the person responsible. | A browser test of the whole task; defaults |
| 5 | Scalable | Designed for millions of users: any number of identical replicas, no work that grows with all users, queues and limits instead of overload. | A measurement with realistic numbers in the pull request |
| 6 | Easy to deploy and update | One way to install. Updates, patches and upgrades are signed, automatic and can be undone; old and new versions run side by side meanwhile (ADR-041). | An installation on a clean computer; an update and its undo |
| 7 | Easy to maintain | The simplest design that does the job, one way to do each thing, few moving parts. What is replaced is removed. | Review; the number of services and dependencies |

A change that can't keep one of them says so in its pull request, with the
reason, and the maintainer decides.

### Consequences

- `AGENTS.md` has the short form for daily work. This ADR has the order and the
  reasons.
- A rule that a program can check becomes a check in CI, and doesn't stay only
  a sentence.
- Some features take longer, or aren't offered.

### Alternatives considered

- **Only in `AGENTS.md`.** Rejected: that file says how to work. This is a
  decision about the product, and people need it too.
- **Only in the README.** Rejected: the README describes the product to users
  and changes with every release.

---

<a id="adr-053"></a>
## ADR-053 — Growing without installing again, and where own code lives

**Date:** 2026-12-26
**Status:** **Accepted** (builds on ADR-023, ADR-032, ADR-036, ADR-040, ADR-041 and ADR-044)
**Implementation (2026-12-26):** Built: the modules and setups of today's installer. To come: the catalogue that the installer, the command and the Launcher share (#575, #589, #590), and the steps in #591.

> **The rule in one line:** An installation grows from one computer to many sites by adding, never by installing again; an organisation's own code runs beside the platform, never in it.

### Context

People start with one NODE, then add a Coordinator, more computers, a data centre, more servers and more sites. `docs/developer/growth-paths.md` follows five such journeys and compares SAP, Odoo, Salesforce, GitLab, Open WebUI, Dify and Home Assistant. Systems that let customers change them in places that the next version replaces are hard to upgrade.

### Decision

1. **Every step adds.** The address, accounts, keys and data stay, every stage uses the same signed release, and each step can be taken back.
2. **One catalogue** (`deploy/docker/catalogue.json`) says which setups and modules there are. The installer, the `nettrades` command and the Launcher read it. Something planned is shown as planned and can't be installed.
3. **Own code has four levels,** from the easiest to maintain:
   1. settings, name and logo;
   2. signed agents and assistants without a program (ADR-042);
   3. **own services beside the platform:** containers of the organisation in a folder of their own that updates never touch, on a network of their own, with a NETTRADES key instead of shared secrets, using only the public interfaces of ADR-032. Before an update the updater checks them, and says so if one doesn't fit;
   4. a changed copy of the platform, as far as the licence allows. Its owner builds, signs and corrects it. The updater doesn't update it.
4. **Kubernetes is an option, not the base.** It is a Helm chart from the same signed release, for organisations that run Kubernetes already. No smaller installation needs it. People's computers are NODEs, never members of the cluster.
5. **Different risk, different Coordinator.** A public website and confidential work get a Coordinator each, with their own administrators, keys and backups. Workspaces separate departments, not these. They lend each other capacity through federation (ADR-040).
   A site that must work when its line is down has a Coordinator of its own (ADR-040). A small second office doesn't need one: its NODEs join the first Coordinator over the VPN. The Growth tier includes the second Coordinator for a public website; more are the Enterprise tier (ADR-016).
6. **Public sign-up** exists, is off at first, and needs a confirmed e-mail address and limits for each person. Payments go through a provider that the organisation connects; NETTRADES keeps no card data.
7. **Sizes are measured.** How many people an installation serves is published from a repeatable load test, not from an estimate.

### Consequences

- An update never has to merge an organisation's changes.
- The public interfaces carry more weight: a missing one is a reason to add it, not to change the core.
- The high-availability tier comes before the Helm chart.

### Alternatives considered

- **Kubernetes for everybody, hidden in the installer.** Rejected: more memory and more parts that can fail on one computer, and its failures still need knowledge of Kubernetes.
- **Plug-ins inside the platform's processes.** Rejected already by ADR-023; this is what makes Odoo's upgrades a project.

### Exit criterion

- A test installation goes through the stages with data in it, and back one step from each.
- An update with an own service in place leaves its files unchanged, and reports one that no longer fits before anything is changed.

### References

- `docs/developer/growth-paths.md`, issue #591
