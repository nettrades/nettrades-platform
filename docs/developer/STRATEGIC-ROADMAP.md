# NETTRADES Platform — Strategic Roadmap

**Purpose:** the single authoritative roadmap: where the platform is going,
in what order, and how each step is judged done. Written for the maintainer,
contributors and AI coding agents.
**Last updated:** 2026-12-25 (section 5; the milestones are from 2026-12-16)
**Supersedes:** the 2026-12-05 version of this file. `docs/governance/roadmap.md`
is a summary of this file and must not disagree with it.
**Work queue:** [GitHub Issues](https://github.com/nettrades/nettrades-platform/issues).
Every milestone below lists its issues; an item with no issue gets one before
work starts.

---

## 1. Goal

NETTRADES becomes the most widely used **Sovereign AI Platform for
autonomous enterprises**: the AI engine companies build on, the way games
studios build on a game engine.

That means it must be:

- **easy to install and update**: a signed installer, no terminal, and
  updates that are **automatic on every tier with no data migration work**
  for the user (ADR-025, ADR-026, ADR-041);
- **easy to connect**: to business systems through `odoo-proxy` and MCP
  (ADR-021, ADR-027), and to other software through stable public APIs and
  SDKs (ADR-032);
- **sovereign and secure**: data stays on the customer's hardware unless they
  choose otherwise (ADR-022, ADR-037);
- **production grade**: highly available, recoverable, observable and
  auditable (ADR-036, ADR-038);
- **an engine, not just an app**: other people build agents, modules and
  products on it (ADR-032, ADR-023).

## 2. The three tiers

| Tier | What it is | Formerly |
|---|---|---|
| **HUB** | nettrades.ai, a data centre or the main website: accounts, GPU and expert marketplaces, and an optional broker between Coordinators. Holds no tenant business data. | Hub |
| **Coordinator** | **One per network.** Coordinates the NODEs on its network: identity, policy, routing, audit, connectors, agents. Can't see NODEs on other networks. An organisation with several networks runs several Coordinators, which can federate (ADR-040). | Sub Hub |
| **NODE** | One per computer. Desktop app, daemon and inference engine. Works alone or joined to a Coordinator. | spoke |

Names are fixed by ADR-031.

**Example.** A multinational with offices in London, Dubai and Frankfurt runs
three Coordinators, one per network. Each schedules only its own NODEs.
- **Sharing GPUs between offices:** the Coordinators **federate** (ADR-040).
  They either peer directly, or use a broker (the nettrades.ai HUB, or one
  the company hosts itself) for discovery and an encrypted relay.
- **What's shared:** only what each Coordinator exports, and only where the
  company's residency rules allow.
- **What isn't shared:** users, secrets and audit logs stay in each
  Coordinator.

## 3. Strategic thesis

**The market, December 2026** (sources in ADR-032, ADR-033 and ADR-038):

- **Local runners have moved up-market.**
  - LM Studio is free for work and has:
    - a headless server and serving on the LAN;
    - OpenAI- and Anthropic-compatible APIs, SDKs, a CLI and MCP;
    - "LM Link" to share GPUs between machines;
    - an Enterprise tier with SSO and admin controls.
  - Ollama added MLX and cloud models.
- **NVIDIA PAIR** (open source, September 2026) routes requests across the
  idle PCs on a network to Ollama or LM Studio. It routes but doesn't govern,
  and doesn't split models.
- **Odoo 20's built-in AI** is billed through Odoo IAP credits. Odoo 20 also
  ships an MCP server for external assistants.
- **Sovereign clouds** (IBM, Oracle) are governed but expensive, slow to buy
  and tied to their hardware.
- **Regulation is arriving:**
  - EU Cyber Resilience Act reporting since 11 September 2026, with full
    requirements from 11 December 2027;
  - EU AI Act deployer duties from 2 December 2027;
  - strict data residency in the Gulf.

  Sovereign, auditable, self-hosted AI is becoming a requirement, not a
  preference.

**What NETTRADES is:** a sovereign alternative to Claude and ChatGPT, on the
organisation's own hardware, with Autonomous Enterprise Platform features.

**What sets it apart most: the expert loop** (ADR-039).
1. Any AI answer can be sent to an expert to review, or the question handed
   to a human.
2. The experts' corrections and answers become the organisation's own
   training and evaluation data.
3. Its model improves, but only after passing an evaluation gate.

Frontier labs buy this kind of expert data from Mercor, Surge AI and
Scale's Outlier. NETTRADES gives every organisation the same loop for its
own model, privately. Review is valuable even before any fine-tuning: it is
quality assurance and an evaluation set.

SSO and GPU pooling on their own no longer set NETTRADES apart. The
combination does: the expert loop; a **self-hosted** control plane; fail-loud routing that
never substitutes a smaller model; VRAM refusal; tamper-evident audit;
connectors to business systems with transaction safety (ADR-029); data
classification that keeps sovereign work on the organisation's own hardware
(ADR-037); federation across a multinational's networks with no vendor cloud
required (ADR-040); and source-available code (ADR-016).

**How NETTRADES wins:** enterprise-grade sovereign AI with one-click desktop
simplicity, and a public contract that makes it a platform to build on.

1. **NODE (the hook):** free, installs in a minute, matches LM Studio and goes
   beyond it (ADR-033).
2. **Coordinator (the upgrade):** when a team grows, NODEs join a Coordinator
   for SSO, roles, budgets, audit, pooled GPUs and fail-loud routing.
3. **Federation (the multinational):** a Coordinator per country or site,
   sharing capacity under the company's own residency rules (ADR-040).
4. **The expert loop (the differentiator):** the organisation's experts
   review answers, and the model learns from them, gated and versioned
   (ADR-039).
5. **Platform (the moat):** versioned APIs, SDKs, MCP and modules let
   customers and partners build on NETTRADES (ADR-032).
6. **HUB (the network):** marketplaces for GPU capacity and experts, and an
   optional broker for federation, without breaking sovereignty (ADR-037,
   ADR-040).

## 4. Non-negotiable invariants

Every PR and agent session must keep these:

1. **Never silently downgrade a model.** Route only to a same-model fallback or
   fail loudly with `503` + `Retry-After` (ADR-007).
2. **No external data leakage by default.** `allow_external_api_fallback` is
   `False` unless an administrator enables it per cluster or model.
3. **Sovereign work never leaves the organisation's NODEs** (ADR-037).
   `network` work stays on its Coordinator's network. `organisation` work
   crosses to another Coordinator only where residency policy allows
   (ADR-040). The HUB never sees the content of either.
4. **No Odoo imports in the `src/core/` control plane** (ADR-020).
5. **The NODE runs natively** on Windows, macOS and Linux, with no Docker or
   WSL (ADR-025).
6. **Public interfaces change only under the deprecation policy** (ADR-032).
7. **Nothing unsigned ships** (ADR-026, ADR-035).
8. **The baseline passes:** `verify-deployment.sh` reports `FAIL: 0`.
9. **OpenBao keeps `cluster_address = "0.0.0.0:8201"`** in the Compose file
   (Raft).
10. **Every upgrade is automatic and reversible** (ADR-041):
    - schema changes ship as forward-only migrations;
    - release N's schema works with release N−1's code (expand, then
      contract);
    - nothing is dropped or renamed in the release that stops using it;
    - no release needs a manual step or a required upgrade stop;
    - every public interface and protocol respects the version-skew window.

## 5. Where we are (December 2026)

[Capabilities and use cases](capabilities-and-use-cases.md) has the complete
list, one row for each capability.

**Shipped on `main`:**

- **NODE:**
  - the Go daemon: a local API with keys, a pinned and hash-checked engine,
    the memory check before a model loads (#102), checked downloads, limits
    that protect the computer (#176), service install, WireGuard on Windows
    (#70);
  - the Launcher: a first start that suggests a model, streamed chat, the
    Models page with search, the operational mode, installers built from the
    source for Windows, Linux and macOS;
  - joining a Coordinator with a one-time token (#181).
- **Coordinator:**
  - its own data in `nettrades_infra`, with automatic migrations: computers,
    clusters, peers, notifications, settings (#24, #265, #266);
  - tenants, workspaces and row-level security (#29), database accounts with
    only the rights they need (#262), sign-in through Keycloak (#261);
  - application keys (#179) and the OpenAI-compatible inference API (#26);
  - data-centre engines as registered providers (#180), and the AI Router
    with failover and the automatic model choice (#250, #435);
  - the operational mode, applied to every request (#185);
  - the web chat and the admin console, signed in through Keycloak (#272);
  - background jobs (#273), a file store (#274), settings with a change
    history (#275, #277), and questions to the organisation's experts (#238);
  - scheduled backups, with a restore that is tested in CI (#13), and
    `status` and `doctor` (#12).

**Not yet shipped** (the gaps this roadmap closes):

- **Odoo is still installed:** agents and scripts use it (#267, #268, #269).
  People sign in without it.
- **No published installers.** Signing for Windows and macOS is #10.
- **NODE engine:** Vulkan only on NVIDIA; no MLX; one model at a time.
- **NODE storage:** no SQLite store, so chats aren't kept (#9).
- **The expert loop:** questions to the organisation's own experts work;
  training from their reviews doesn't exist yet (#239).
- **Identity:** no SCIM, no roles from the customer's identity provider.
- **No versioned public API contract or SDKs** (ADR-032).
- **Coordinator operations:** no HA tier, no air-gapped install, no
  automatic updates.
- **Release integrity:** no SBOMs or signed images.
- **HUB and marketplaces:** not started; the prototypes live in Odoo.

## 6. Milestones

Dates are estimates for a small team working with AI agents; the maintainer
adjusts them. Milestones can overlap only where marked.

### M0 — Stabilise (December 2026 – January 2027)

**Outcome:** the base is secure and the documents agree.

- Finish the security review: M1 (Odoo admin password out of the Launcher),
  M2 (Python dependencies), M3 (`nettrades-ui` login throttling, audit),
  M4 (docker-socket-proxy for Traefik), L1–L7.
- Shipped critical and high Dependabot alerts fixed (#69); the rest tracked
  under ADR-035's response times.
- Lint debt paid down (#42, #67).
- **Cyber Resilience Act reporting duty (in force since 11 September
  2026):**
  - `SECURITY.md` names GitHub private vulnerability reporting (already on)
    and a security email, with response times;
  - a 24 h / 72 h reporting runbook with an owner;
  - Dependabot security updates switched on (ADR-035).
- Every Coordinator image pinned by digest. There are 8 `:latest` images
  today (ADR-035).
- Docs:
  - one roadmap (this file);
  - ADR-031–041 accepted or rejected;
  - `README` licensing fixed (#18);
  - `odoo-connector.md` fixed (#19).
- Launcher UI uses HUB / Coordinator / NODE (ADR-031, step 1).
- **Upgrade foundations** (ADR-041), so no later release strands existing
  installations:
  - a Coordinator migration runner, with `init-infra.sql` as migration
    `0001`, applied automatically before services start;
  - this replaces the first-boot-only `docker-entrypoint-initdb.d` path and
    the missing `migrate-phase1-databases.sh`;
  - a CI job that upgrades a database seeded by the previous release;
  - atomic writes and a schema version for the NODE's `config.json`.

**Exit:**

- No open high or critical security finding in shipped components.
- `git grep -i "sub.hub\|spoke"` is clean in `docs/` and UI text.

### M1 — NODE 1.0, public release (Q1 2027)

**Outcome:** anyone can install the NODE on Windows, macOS or Linux and use a
private model in under five minutes, and it keeps itself up to date.

- **Signed installers and updates:**
  - Windows OV signing and macOS notarisation, with `forceCodeSigning` (#10,
    ADR-026);
  - an auto-update tested from the previous release on all three OSes;
  - silent updates: install at the next quit or restart, with no "Restart
    Now / Later" prompt; a non-blocking notice only for a security release
    still pending after 24 hours (ADR-041);
  - staged rollout through `stagingPercentage`, paused on update-failure
    reports;
  - an installed NODE service updates itself with the Launcher instead of
    only offering to;
  - Linux: an apt repository, so `.deb` installations update too.
- **Engines:**
  - CUDA on NVIDIA and Metal on Apple, with MLX as a second Apple engine;
  - Vulkan and CPU elsewhere;
  - engines downloaded per machine (ADR-033).
- **Models:**
  - Hugging Face model search;
  - curated catalogue (#27 item 3);
  - VRAM admission with a fit badge (#28, #102).
- **Chat:** streamed chat, presets, history in the SQLite store (#9).
- **Host safety** (ADR-046; design in `node-host-safety.md`):
  - safety limits that are always on: GPU memory reserve through `--fit`,
    low priority, a memory cap (#171, done; #172 for GPU workers);
  - the Shared, Available and Paused modes, with every setting in the
    Launcher (#173), and the organisation schedule (#174).
- **Application keys** (ADR-044): `ntk_` keys created in the
  Launcher, hashed and scoped, required on every call (#178).
- **MCP host** (ADR-044): the NODE's chat can use local MCP
  servers the person approves; off by default.
- **Code structure:**
  - `main.js` split into NODE-runtime and local-store modules (#7);
  - the Docker/Coordinator install path moved out of the NODE app (#100).
- **Local API:** OpenAI-compatible: chat completions, `/v1/responses`,
  embeddings (no daemon route today), tool calling and JSON schema output
  (ADR-032).
- **Engine choice is measured:** a first-run benchmark picks between CUDA and
  Vulkan on NVIDIA (ADR-033).
- Distribution seeding in parallel (#27): Hugging Face badges, the OCA
  connector.

**Exit:**

- Fresh Windows 11 (NVIDIA), Apple Silicon and Ubuntu 24.04 machines: installer
  → model found, fit shown, downloaded → streamed answer, under five minutes,
  no terminal.
- An oversized model is refused.
- Updating from each supported earlier release works on all three, silently,
  with chats, settings and models intact.

### M2 — Coordinator without Odoo (Q1–Q2 2027; may overlap M1)

**Outcome:** the Coordinator runs, routes and fails over with Odoo stopped,
and a NODE joins it in two minutes.

- **Phase 1 decoupling** (#17, #23, #24, #25):
  - connection pools;
  - node and cluster state in `nettrades_infra`;
  - provider config in OpenBao.
- **Fast path** (#26, done): `/v1/chat/completions` and `/v1/models` on the
  Coordinator, with the same contract as the NODE (ADR-032), application
  keys (#179) and a usage record per request.
- **NODE enrolment:** single-use enrolment token, then a per-NODE credential in
  the keychain (ADR-034). Done on both sides (#167, #181).
- **One NODE daemon for every role** (ADR-047): the GPU worker is a role of
  the Go daemon. Done (#181, #322).
- **NODE fleet** (ADR-048): the NODE finds its Coordinator
  (configuration, DNS service record, mDNS); "found, not enrolled" in the
  dashboard; pairing codes and fleet tokens; a machine-wide service and model
  store; the Coordinator's model cache.
- **Providers** (ADR-045): a provider registry, with data-centre
  engines such as NVIDIA Dynamo behind an authenticating gateway and their
  credentials in OpenBao (#180); external AI providers (OpenAI, Anthropic,
  Google), with keys on the Coordinator per NODE group, or on chosen
  computers where the administrator allows it.
- **Application keys on the Coordinator** (ADR-044): per
  application, scoped, with quotas (#179). They replace the shared
  `LANGGRAPH_API_KEY` and `PROXY_API_KEY`.
- **Connector Gateway** (ADR-043): `odoo-proxy` becomes the
  `connector-gateway` in `nettrades-connectors/`.
- **Coordinator updater** (ADR-041, closes #11, #14, #15):
  - a signed host service (Go), installed under `/opt/nettrades`;
  - it reads a signed release manifest of digest-pinned images and applies
    updates in a maintenance window;
  - each update: snapshot, then migrations, then a health gate, then an
    automatic rollback on failure;
  - admins can defer or pin a version, and an offline bundle covers
    air-gapped sites.
- **Version skew:** NODEs up to 3 minor versions older than their
  Coordinator keep working. The Coordinator caches and serves NODE updates,
  and controls their ring and window.
- **The move out of Odoo is a migration** (ADR-041 2h): automatic,
  idempotent and resumable; it reads Odoo and never writes to it.
- **Operations:**
  - `status`/`doctor` (#12);
  - scheduled, restore-tested backups (#13).

**Exit:**

- `docker compose stop odoo`, then `POST /v1/chat/completions` and
  `POST /invoke` succeed, and demo claims 2 and 4 pass.
- A NODE joins from the Launcher in under two minutes.
- An upgrade followed by a rollback leaves the data intact.
- A Coordinator installed from each earlier supported release upgrades
  itself overnight with no human action (CI matrix). Cutting the power
  mid-upgrade leaves the previous version working.

### M3 — Enterprise Coordinator (Q2–Q3 2027)

How an installation gets here from one computer, and what comes after it, is in
[growth paths](growth-paths.md) (#591).

**Outcome:** the Coordinator passes an enterprise security review and runs in
production without a single point of failure.

- **Identity:**
  - native identity tables and row-level security (#29);
  - OIDC SSO and SAML brokering together (proposed change to ADR-034);
  - SCIM provisioning;
  - fixed roles;
  - step-up authentication (ADR-034).
- **Scale:**
  - ACID wrapper, PgBouncer, OpenBao AppRole (#30);
  - HA tier (ADR-036).
- **Workspaces** (ADR-044): departments share one Coordinator,
  each with its own members, models, quotas and data, managed by workspace
  admins.
- **Placement by policy** (ADR-045):
  - the operational mode (🔴 100% Sovereign AI, 🟡 Hybrid Mode, 🟢 Cloud,
    unchanged) is a hard limit, set only by the administrator, 100%
    Sovereign AI by default, per workspace if needed, and enforced where
    requests leave the Coordinator; nothing can loosen it. "Local GPUs"
    covers the organisation's PCs and its own data centre;
  - in Cloud mode, users pick external providers by performance and price,
    among those the administrator allows; NETTRADES may use the
    organisation's data for model training only with a separate opt-in,
    off by default;
  - within the mode, the administrator's preferences for cost, model quality
    and speed, and rules per workspace, NODE group, task and time window;
  - admin screens showing the mode first, with a "what would happen"
    preview;
  - model identity, priority classes (`interactive`, `agent`, `batch`,
    `training`), per-turn affinity, quotas and money budgets;
  - provider keys on the Coordinator per NODE group, or on chosen computers
    where the administrator allows it.
- **Audit:** hash-chained audit with SIEM export and retention (ADR-038).
- **Air gap:** signed offline bundle (ADR-036).
- **Release integrity:**
  - SBOMs;
  - signed images by digest;
  - build provenance;
  - vulnerability response times enforced (ADR-035).
- **External penetration test** before the release.
- **Windows signing without an exportable key:** Azure Artifact Signing, or
  an HSM-held OV certificate (ADR-035).
- **Expert loop, stage A: review** (ADR-039). Built on the Coordinator, in
  its own tables (with automatic migrations), not in Odoo:
  - rate any answer;
  - "Ask an expert": route an answer or question to the organisation's
    reviewers (`reviewer` role);
  - approve, correct or answer;
  - per-field reputation (ported from Good Answer);
  - every item stored with model version, data class and consent flags,
    and audited.

**Exit:**

- 500 concurrent `/v1/chat/completions` with no pool exhaustion and no
  duplicate writes on retried idempotency keys.
- SSO works with Entra ID and Keycloak; SCIM deprovisioning revokes access.
- Killing any one host in the HA tier fails only in-flight requests.
- The weekly restore test meets the RTO.
- The penetration test has no open high finding.
- With Odoo stopped, a reviewer corrects an AI answer, and the item is
  stored with consent flags and appears in the audit log.

### M4 — The platform contract (Q3 2027; may start during M3)

**Outcome:** developers and partners build on NETTRADES without reading its
source.

- **Public API v1 frozen:** Inference, Agents (runs, threads, tools,
  approvals), MCP server (#31), and the Module API (ADR-023), with contract
  tests in CI (ADR-032).
- **Developer tools:** Python and TypeScript SDKs, the `nettrades` CLI, and a
  versioned docs portal.
- **Connectors:**
  - `odoo-proxy` with the `/json/2/` endpoint as the Odoo default;
  - the Odoo MCP path opt-in, using Odoo's built-in MCP server once on Odoo
    20 or later (ADR-017, ADR-032);
  - SAP, Salesforce and n8n via MCP (#31, ADR-021, ADR-027).
- **Connector boundary** (ADR-029): idempotency, outbox and sagas, with the
  three required CI tests.
- **Agent building blocks:** human-approval steps, a tool registry, knowledge
  retrieval (RAG) on the Coordinator.
- **Review API** (ADR-032): rate, request a review, submit a review, export.
- **Expert loop, stages B and C: learn, then prove** (ADR-039):
  - datasets from reviews: expert answers become supervised examples, and
    corrected AI answers become preference pairs;
  - redaction, and consent, objection and deletion honoured in every build;
  - LoRA fine-tuning on the organisation's own GPUs, with a training image
    pinned by digest, as low-priority queued work;
  - the evaluation gate: provenance and licence; better on the
    organisation's held-out expert set; no regression on a general suite;
    measured at deployed precision;
  - named model versions, staged promotion, one-action rollback, and
    lineage recorded (ADR-038).

**Exit:**

- An external developer builds an agent that uses inference, an Odoo tool, an
  MCP tool and a human approval, with only the SDK and the docs.
- CI blocks an unannounced breaking change to any public interface.
- The gate blocks a deliberately degraded adapter and promotes a better one
  to a new named version. Rollback is one action, and a deleted item is
  absent from the next dataset.

### M5 — Federation between Coordinators (Q4 2027)

**Outcome:** an organisation with several networks (countries, sites,
separate legal entities) runs one Coordinator per network and shares capacity between
them under its own residency rules. NETTRADES cloud isn't required
(ADR-040).

- **Organisation identity:** an `organisation_id` groups Coordinators. Each
  keeps its own `tenant_id`, users, secrets and audit log (ADR-028, ADR-040).
- **Direct peering:** a signed, single-use invite, trust-bundle exchange, and
  WireGuard + mTLS between Coordinators (ADR-009). Needs the Linux and macOS
  WireGuard work (#101) from M2.
- **Brokered mode:** an organisation directory and a blind relay. It runs on
  the nettrades.ai HUB or is self-hosted by the customer, and holds no
  content. The organisation's own broker (for example its main data centre
  acting as its private HUB, with its sites connecting to it) is the
  proposed default; the nettrades.ai HUB is used only if the administrator
  chooses it (proposed change to ADR-040).
- **Always encrypted:** everything between Coordinators, and between a
  Coordinator and any HUB or broker, uses mutual TLS (inside WireGuard
  between Coordinators). There is no unencrypted option (proposed change to
  ADR-040).
- **100% Sovereign AI across sites:** work may move between the
  organisation's own Coordinators that the administrator has connected,
  encrypted, within allowed jurisdictions, and only over direct peering or
  the organisation's own broker (ADR-045 decision 8).
- **Exports and routing:**
  - each Coordinator exports chosen models or capacity, with quotas and time
    windows;
  - whole requests are forwarded, never model layers;
  - local work comes first.
- **Residency:**
  - every Coordinator declares its jurisdiction;
  - a request crosses only if its data class is `organisation` and the
    destination is allowed;
  - otherwise it fails loudly.
- **Identity across Coordinators:** short-lived identity-chaining assertions
  (ADR-034).
- **Audit and showback:** every forwarding is audited on both sides, with
  per-peer usage reports (ADR-038).

**Exit:** ADR-040's exit criterion (an EU and a KSA Coordinator, peered
directly and through a broker, with residency refusal and isolation tested).

### M6 — HUB marketplaces (2028)

**Outcome:** organisations buy and sell GPU capacity and expert time through
the HUB without giving up sovereignty.

- **The HUB:**
  - a separate service and deployment (ADR-037);
  - accounts and a versioned HUB API with Coordinators (shared with the
    M5 broker);
  - its own identity namespace (ADR-028).
- **Data classification enforced by the Coordinator:** `network`,
  `organisation`, `confidential-provider`, `trusted-provider` or `shareable`
  (ADR-037).
- **GPU marketplace:**
  - provider trust tiers;
  - measured throughput and reputation;
  - payments through a licensed provider;
  - **reserved** listings (fixed capacity and period, with a service level)
    and **interruptible** listings (cheaper, reclaimed when the seller's own
    demand returns), each with a data-processing agreement (proposed change
    to ADR-037);
  - buyers set money budgets and time windows, and never buy from their own
    organisation's listing (ADR-045).
- **Expert marketplace ("Ask Someone"), stage D of the expert loop**
  (ADR-037, ADR-039):
  - verified experts, with conflict checks and per-field reputation;
  - contracts covering pay and a training licence;
  - escrow through the payments provider;
  - experts see only what the data class or an explicit share allows;
  - answers return to the asking organisation's loop.
- **Model and module catalogue** for signed modules (ADR-023).
- **Agent marketplace** (#430, proposed): agents and skills as signed
  packages that run on the buyer's own NODE or Coordinator, also without a
  connection. Design: `agent-standards-and-marketplace.md`. It builds on
  Agent Studio (#288), whose packages can already be shared as files.
- **Port the Odoo prototypes:** payments, escrow, pricing, token economics
  and directories move to the HUB. Review, reputation and training moved to
  the Coordinator in M3 and M4.

**Exit:** ADR-037's exit criterion.

### Continuous tracks (every milestone)

- **Compliance** (ADR-038):
  - EU AI Act deployer mapping published before 2 December 2027;
  - ISO/IEC 27001 certification first, then SOC 2 Type II;
  - CRA Annex I requirements met, and SBOMs shipped, before 11 December 2027.
- **Distribution** (#27): tutorials, Hugging Face presence, OCA, `winget` and
  `brew` as secondary channels (ADR-025).
- **Measurement:** opt-in telemetry (ADR-038) tracks installs, time to first
  answer, NODEs joined to a Coordinator and 30-day retention.

## 7. NODE parity checklist (ADR-033)

The LM Studio column lists features as publicly documented in December 2026;
the NODE column was checked against `main` on 24 December 2026.
Re-check before making marketing claims.

| Capability | LM Studio | NODE today | Milestone |
|---|---|---|---|
| Signed installer, auto-update | yes | Linux unsigned; Windows/macOS signing configured but no certificate yet | M1 |
| Hugging Face model search and download | yes | yes: search, licence, fit badge, SHA-256 pinned before the download, ModelScope as a second site (#308, #313) | — |
| VRAM fit shown before download | yes (estimate) | yes, in the catalogue and model search (#28) | — |
| NVIDIA CUDA engine | yes | Vulkan only | M1 (benchmark-chosen) |
| MLX on Apple Silicon | yes | Metal (llama.cpp) | M1 |
| Streamed chat, presets, history | yes | the API streams (SSE); the Launcher's chat shows complete answers, with no presets or history | M1 |
| Documents in chat (local RAG) | yes | no | M1 |
| Several models loaded, idle unload | yes | one model per engine process | M1 |
| OpenAI-compatible chat completions | yes | yes, token-protected | — |
| `/v1/responses`, embeddings, tools, JSON schema | yes | `/v1/responses` yes (#184); tools and JSON schema are passed to llama-server as sent, not yet tested per model; embeddings not exposed | M1 |
| Anthropic-compatible endpoint | yes | yes: `/v1/messages`, `/v1/messages/count_tokens` (#184) | — |
| Headless / background service | yes (llmster) | yes | — |
| Serve on the local network | yes (auth recommended, optional) | loopback only | M1 (opt-in, token always required) |
| Share a GPU with other machines | yes (LM Link) | via Coordinator (partial) | M2 |
| Vision models | yes | not exposed | M1 |
| CLI and SDKs | yes | no | M4 |
| MCP | yes (host) | no | M4 |
| Agent loop in chat: tools, approvals, local files and documents | yes (tools through MCP) | no; where the loop runs is a decision for the maintainer (#343) | M1–M4 |
| SSO and admin controls | Enterprise tier (vendor-hosted Hub) | no | M3 (self-hosted Coordinator) |
| **Beyond LM Studio** | | | |
| Token on every local API call; DNS-rebinding defence | — | yes | — |
| Refuses models that won't fit | — | yes: a measured shortfall is refused unless the person allows it in Settings (#28) | — |
| Self-hosted control plane: governed mode, audit, policy | — | partial | M2–M3 |
| Fail-loud routing, never a smaller model | — | yes (Coordinator) | M2 |
| Data classification for any shared compute | — | no | M5–M6 (ADR-037) |
| Share compute across an organisation's networks, residency-aware, no vendor cloud required | LM Link: same account, via vendor Hub and Tailscale | no | M5 (ADR-040) |
| WireGuard across networks | — | Windows only | M2 (Linux/macOS, #101) |
| Signed engines, modules, images; SBOMs | — | no | M1–M3 (ADR-035) |
| Tamper-evident audit with SIEM export | — | no | M3 (ADR-038) |

## 8. Parked (ADR-039)

Not extended until their plan starts; security fixes only. Each returns as a
module (ADR-023) on the public contract (ADR-032).

| Capability | Plan |
|---|---|
| Robotics and vision agents, ROS 2 tools | unpark after M4 |
| Recruitment, freelance and lead-generation agents | **to be reworked for the new vision** (maintainer decides how); not subject to the twelve-month archive rule |
| Fairness module | replaced by the [fairness checks](fairness.md) on the Coordinator (#276) |
| Odoo prototypes of the expert loop and the marketplaces (`nettrades_ask_someone`, `nettrades_good_answer`, `nettrades_self_improving`, `nettrades_data_collection`, `nettrades_gpu_admin` marketplace) | frozen as reference; ported to the Coordinator (M3–M4) and the HUB (M6) |

The expert loop itself (review, learning, the evaluation gate) is **core**,
not parked: see M3, M4 and M6.

## 9. Forbidden refactors

Agents must not do these:

1. **Add another orchestration framework.** LangGraph is the only
   orchestrator.
2. **Replace SQLite with PostgreSQL on the NODE.**
3. **Add Docker to the NODE.** Docker is Coordinator-only.
4. **Weaken the fail-loud tier, or add a "fall back to a smaller model"
   path.**
5. **Import Odoo in `src/core/`.** CI enforces this.
6. **Remove `cluster_address` from OpenBao.**
7. **Change a public interface outside the ADR-032 deprecation policy.**
8. **Rename identifiers, scripts or services as part of an unrelated change**
   (ADR-031).
9. **Build marketplace or expert-loop features in Odoo** (ADR-037, ADR-039).
10. **Delete or archive the recruitment, freelance or lead-generation agents**
    (ADR-039: they are to be reworked).
11. **Promote a fine-tuned model without the evaluation gate**, or replace a
    model version in place (ADR-007, ADR-039).

## 10. Instructions for AI agents

1. **Find the current milestone.** Read this file, `HANDOFF.md` and
   `git log -n 5`. Work only on the current milestone's issues unless the
   maintainer says otherwise.
2. **One issue, one branch, one PR** (`AGENTS.md`). Do not mix installer work
   with schema migrations.
3. **Verify before finishing:**
   - for Coordinator changes: `./scripts/verify-deployment.sh`, `FAIL: 0`;
   - for NODE changes: tests pass with Odoo and Docker absent;
   - for public interfaces: the contract tests.
4. **Update docs in the same PR.** When a capability ships, update this file's
   §5 and §7 and `HANDOFF.md`.
5. **Use HUB / Coordinator / NODE** in everything you write (ADR-031).

## 11. Open decisions for the maintainer

| Decision | Where | Proposed default |
|---|---|---|
| Deprecation window | ADR-032 | 12 months and 2 minor releases (matches MCP's policy) |
| Agents API shape | ADR-032 | NETTRADES shape, with a LangGraph-compatible adapter |
| RPO/RTO targets | ADR-036 | 24 h / 4 h single host; 15 min / 30 min HA |
| Install root and upgrade mechanism | #14, #15, ADR-041 | `/opt/nettrades`, digest-pinned images applied by the Coordinator updater |
| Default maintenance window and deferral limits | ADR-041 | 02:00–04:00 local; defer up to 30 days, 7 for security releases |
| Version-skew window | ADR-041 | NODE up to 3 minor versions behind its Coordinator; federated Coordinators N±1 |
| Payments provider and first countries | ADR-037 | — |
| ISO 27001 or SOC 2 first | ADR-038 | ISO 27001 first (UK, EU and Gulf markets) |
| HA PostgreSQL tooling | ADR-036 | `pg_auto_failover`; Patroni as the alternative |
| `confidential-provider` class at marketplace launch | ADR-037 | only once a partner with confidential-computing GPUs is signed |
| Federation default for new organisations | ADR-040 | direct peering, or the organisation's own broker (for example its main data centre); the nettrades.ai HUB only if the administrator chooses it |
| Federation in the Enterprise edition only | ADR-040 | — |
| Amend ADR-006 ("one per network") and ADR-028 (`organisation_id` above `tenant_id`) | ADR-031, ADR-040 | amend both |
| Pooling reviewed data across organisations to improve a NETTRADES base model | ADR-039 | opt-in only, contractual, de-identified; never sovereign-class data without explicit consent |
| How to rework the recruitment, freelance and lead-generation agents | ADR-039 | candidates: expert vetting and onboarding, expert engagements, finding experts and customers |
| First base models for organisation fine-tunes | ADR-039 | permissively licensed checkpoints (for example Apache-2.0), so adapters carry no naming or attribution duties |
| Milestone dates | §6 | as written |
| Accept ADR-042 (Agent Studio) and ADR-049 (autonomy kernel) | `DECISIONS.md` | accept; #288 and #293 build on them |
| Does ADR-016's free grant to education cover selling GPU capacity commercially on the marketplace? | ADR-016, ADR-037, `LEGAL/` | — (a licensing question for the maintainer) |
| One Coordinator for a whole site | ADR-031 | yes, with departments as workspaces; separate federated Coordinators only for other sites, legal entities or security domains |
