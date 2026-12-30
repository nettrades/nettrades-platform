# NETTRADES Node and Coordinator Completion Report

**Prepared:** 2026-12-08  
**Review update:** 2026-12-08  
**Scope:** Review-based implementation report. No product code changes are included.

For bounded agent work packages, dependencies, and disposition of the current
open issues, see the [Platform Agent Implementation Plan](PLATFORM-AGENT-IMPLEMENTATION-PLAN.md).
For source-backed comparisons of related products and their design patterns,
see the [Competitive and Architecture Research](PLATFORM-COMPETITIVE-RESEARCH.md).

## Executive summary

The target product is a good fit for a Node-first, three-tier platform, but the
repository currently contains a mixture of target architecture and the older
Odoo/Docker-centric implementation. A mass-market Node, a self-hostable
Odoo-independent Coordinator, and a Hub that remains optional should be treated
as separate deployment products with explicit connection points.

The main work is:

1. Make the desktop Node install and run locally without Docker, WSL, Odoo, or a
   repository checkout.
2. Make Coordinator APIs, identity, node/model state, and inference routing
   work without Odoo; make Odoo an optional connector.
3. Give model selection a consistent contract: local model choice for a
   standalone Node, and Coordinator model choice/routing for a federated team.
4. Complete and exercise distributed inference and failover on supported
   heterogeneous hardware.
5. Align contradictory documentation and ship signed, upgradeable installers.

The current gaps are already partly captured by open issues, including [#7],
[#8], [#9], [#17], [#20], [#24], [#28], and [#31]. This report groups the
remaining work into deliverable phases and maps it to likely code areas.

**Priority interpretation:** First settle the product/API contracts and make
the test/CI gates truthful. Then the Node-only product and the Coordinator's
Odoo-free data/identity foundation can proceed in parallel; a standalone Node
release must not wait for Coordinator readiness. Do not enable governed
team inference until Coordinator identity, policy, and durable state pass
their gates. Keep cross-node RPC disabled for sensitive production workloads
until its separate security review approves the actual backend and runtime.

## Product and deployment decisions

### Node

- Native desktop install for Windows, macOS, and Linux.
- Local inference, model storage, chat, hardware detection, and admission
  control work without a Coordinator.
- SQLite stores local state; the OS keychain stores local credentials.
- A Node can optionally join a Coordinator and advertise its capabilities.
- Node installation must not install Docker, WSL, Odoo, or a full Coordinator.

### Coordinator

- Separate enterprise deployment, initially targeting a supported Linux VM
  with Docker Compose.
- Coordinator installation is a separate server/VM deployment. A Launcher
  workflow may guide or manage that deployment, but the native Node installer
  must not embed or require the Coordinator stack.
- Owns identity, policy, node/model registry, routing, audit, and failover.
- Must start and route inference with Odoo stopped and absent.
- Odoo is not part of NETTRADES Core. The Coordinator must own all state and
  APIs needed for Node enrollment, distributed inference, model scheduling,
  health, and failover without Odoo or `odoo-proxy`.
- `odoo-proxy` is an optional ERP/CRM connector for a client company's own
  Odoo instance. It may serve customer business workflows, but it must never
  be a source of truth or a runtime dependency for NETTRADES Core.
- Keep `odoo-proxy` as the preferred Odoo transport when that connector is
  enabled. MCP is additive for SAP, Salesforce, and n8n, with Odoo MCP
  optional.
- The Launcher may provide a guided Coordinator install/manage path, but must
  not make Coordinator dependencies part of the default Node install.

### Core independence invariant

The Node and Coordinator, including distributed inference, must run with no
Odoo instance, Odoo database, Odoo URL, Odoo credentials, or Odoo connector
service configured. Core identity, node/cluster state, model metadata,
heartbeats, health, routing policy, audit, and failover state belong to
NETTRADES services and databases. If an optional ERP connector is unavailable,
only workflows that explicitly call that ERP may fail; Node operation,
Coordinator administration, and inference must continue.

### Hub

- Remains a separate optional SaaS. Node-only and Node-plus-Coordinator
  installations must not require a Hub account.

### Model selection

- Standalone Node users select and download a model in the Launcher. The
  selected model is local to that Node.
- When connected to a Coordinator, users select a logical model in the
  Launcher chat. The Coordinator checks policy and schedules the request to
  eligible Nodes.
- In the current llama.cpp RPC pipeline design, the master loads one selected
  model and workers provide compatible RPC backends; workers do not select
  separate models within that pipeline. However, upstream labels the RPC
  backend fragile/insecure and warns against sensitive-environment use. Treat
  it as experimental until a security review approves the complete runtime;
  a transport tunnel alone does not resolve that concern. Do not promise
  commercial support for this path before that gate passes.
- Nodes may serve different models as separate inference targets or pools.
  The Coordinator chooses among those targets; it must not silently change a
  pinned conversation to a smaller or different model.

## Work plan

### Phase 0 — Establish one consistent contract

**Purpose:** Remove contradictory requirements before implementation splits
across teams.

**Documentation changes**

- Update [STRATEGIC-ROADMAP.md](../../STRATEGIC-ROADMAP.md) Phase 4: remove the
  retired instruction to replace `odoo-proxy` with MCP.
- Update [connector-architecture.md](../../connector-architecture.md) and remove its
  stale legacy section that says `odoo-proxy` will be retired.
- Reconcile [node-coordinator-split.md](../../node-coordinator-split.md) with the
  product deployment contract: the Coordinator is a separate Dockerized
  server/VM install, not a required component of the native Node install. The
  Launcher may guide or manage that server install without making Node depend
  on it.
- Keep [launcher-architecture.md](../../launcher-architecture.md) and
  [DECISIONS.md](../../../../DECISIONS.md) as target-state documents, and label
  behavior that is not yet implemented.
- State the Core independence invariant in Coordinator, inference, and
  connector documentation: no Core code may use Odoo or `odoo-proxy` for
  node/cluster/model state, identity, inference routing, or failover.
- Update [FAILOVER-HIERARCHY.md](../../FAILOVER-HIERARCHY.md) to distinguish
  implemented logic, automated tests, and hardware-verified behavior.

**Completion check:** Search current and archived active guidance for
contradictory claims about mandatory Odoo, mandatory Docker on the Node, and
retiring `odoo-proxy`. Record the supported OS and Coordinator deployment
matrix in one place.

### Phase 1 — Deliver a standalone Node

**Likely issue grouping:** [#7], [#8], [#9], [#28], and release work in [#10].
Follow the repository workflow's one-issue/one-branch discipline; split
cross-area work rather than combining unrelated Launcher and Coordinator
changes.

**Launcher runtime and local state**

- Add the runtime and storage modules described by [#7], such as
  `launcher/src/node-runtime.js` and `launcher/src/local-store.js`.
- Add a Coordinator HTTP client module, separated from local inference and
  local storage.
- Create the local SQLite database on first run with the agreed WAL settings.
  Add versioned schema migrations for users/tokens, settings, model catalogue
  cache, and chat history.
- Store local secrets in the platform keychain. Remove local-mode reads of
  repository `.env` files and Odoo JSON-RPC.
- Refactor `launcher/main.js` to own Electron lifecycle and IPC registration,
  not Docker Compose, local database access, inference orchestration, and
  Coordinator APIs all in one module.
- Update `launcher/preload.js` and the renderer API with typed, narrow
  operations for local chat, model management, health, and Coordinator
  connection state.

**Inference runtime and hardware support**

- Add a platform-specific `llama-server` packaging/download process and
  installation into the user's NETTRADES data directory. Verify checksums and
  release provenance before execution.
- Spawn the binary with an argument array, never a shell command string.
  Implement lifecycle management, readiness/health checks, restart handling,
  bounded diagnostic logs, and clean shutdown.
- Build and test supported backends for NVIDIA, AMD, Intel, and Apple
  hardware. Define minimum driver/runtime versions and an explicit fallback
  when the desired accelerator backend is unavailable.
- Replace the current repo-relative models directory with a user data
  directory. Support model download, import, integrity checks, cancellation,
  deletion, and model metadata.
- Implement the VRAM admission controller from [#28]. Estimate model weights,
  KV cache for the selected context, and runtime headroom using available
  memory—not just total device memory. Show fit status and require an explicit
  override for an unsafe load.

**Desktop UX and packaging**

- Make the first-run flow create local state, detect hardware, show a curated
  compatible model catalogue, download a model, and reach a first response
  without terminal use.
- Integrate the chat UI with the local Node runtime. Reuse visual components
  where practical, but do not require the current Docker-hosted
  `nettrades-ui` service for local chat.
- Add mode selection for local-only, connect-to-Coordinator, and (where
  supported) Coordinator installation. Connecting to a Coordinator must not
  disable local-only use.
- Update `launcher/package.json` so Node artifacts do not include or depend
  on Compose files, Docker, WSL, or an entire repository checkout.
- Configure and verify signed Windows installers, macOS signing/notarization,
  Linux packages, and signed auto-updates. Keep the existing release work
  tracked in [#10].

**Related existing files:** [launcher/main.js](../../../../launcher/main.js),
[launcher/preload.js](../../../../launcher/preload.js),
[launcher/package.json](../../../../launcher/package.json),
launcher/modules.js, and
nettrades-netsvc/main.go. The WSL/port
forwarding service must remain optional Coordinator support, not a Node
runtime prerequisite.

### Phase 2 — Make the Coordinator independently deployable

**Likely issue grouping:** [#17], [#23], [#24], [#26], [#29], and Coordinator
operations [#11]–[#15].

**Deployment and startup**

- Create or refactor a Coordinator Compose deployment containing only required
  platform services: Coordinator API/LangGraph, PostgreSQL platform state and
  checkpoints, Valkey where required, OpenBao, and the Coordinator UI.
- Omit Odoo and `odoo-proxy` from the default Coordinator dependency graph.
  Odoo integration must be opt-in and independently health-checked.
- Ensure a clean install can start, create an administrator, register a Node,
  and serve a chat request when no Odoo host is configured.
- Provide versioned DB migrations, backup/restore, health/status/doctor
  commands, safe upgrades, and rollback. Close the design decisions on
  install location and upgrade strategy before making scripts depend on them.

**Control-plane decoupling**

- Replace Odoo-backed platform records for nodes and clusters with the
  Coordinator's own schema, as tracked by [#24].
- Complete the separate connection-pool/state work in [#23] and the
  observability/fast-path work in [#26] according to their issue acceptance
  criteria.
- Remove all Odoo and `odoo-proxy` calls from Coordinator startup, node
  health, the RPC scheduler, model configuration, supervisor routing, and
  failover state. Do not retain a hidden Odoo dependency behind a helper,
  default URL, fallback, or migration compatibility path in the Core request
  path.
- Keep customer Odoo integration behind an optional connector boundary.
  Connector configuration, credentials, data access, and failures must be
  isolated from Core state and inference. With the connector disabled or
  stopped, Coordinator startup, Node enrollment, distributed inference, and
  failover must still succeed.
- Add native identity, tenant isolation, API keys, and row-level access
  controls as described in [#29]. Use OpenBao for Coordinator secrets and
  retain OS keychain storage on Nodes.
- Implement Coordinator endpoints and authorization for Node enrollment,
  pairing, heartbeats, capability/model advertisement, health, and inference.
  Use short-lived enrollment credentials and authenticated, encrypted
  transport.

**Relevant code areas:** [src/core/app.py](../../../../src/core/app.py),
[src/core/node_health.py](../../../../src/core/node_health.py),
[src/core/rpc_scheduler.py](../../../../src/core/rpc_scheduler.py),
[src/core/supervisor.py](../../../../src/core/supervisor.py),
[deploy/docker/docker-compose.yaml](../../../../deploy/docker/docker-compose.yaml),
[deploy/docker/nettrades-ui/app/main.py](../../../../deploy/docker/nettrades-ui/app/main.py),
and deploy/docker/init-infra.sql.

**Connector boundary**

- Keep `odoo-proxy` available only as an optional connector to a client's own
  Odoo ERP/CRM instance. It is not a Coordinator service required by NETTRADES
  Core, and it must not own or proxy Core node/model/cluster state.
- Keep the `odoo-proxy` connector's Core-facing dependency direction
  one-way: customer business workflows may call it; Core inference and
  scheduling must not call it.
- Add/use MCP for SAP, Salesforce, and n8n; offer Odoo MCP only as an
  explicitly chosen alternative.
- Ensure Coordinator startup, chat, identity, node registration, distributed
  inference, health, and failover do not fail when all ERP connector services
  are absent.
- Keep connector credentials and availability out of Node-only mode.
- Fix [#3]'s legacy JSON-RPC admin-UID issue before enabling that optional
  Odoo-proxy path for production customer workflows. This security fix does
  not change the Odoo-free Core acceptance criteria.

### Phase 3 — Make model selection and distributed inference model-aware

**Model catalogue and scheduling**

- Define a versioned model record with a stable model ID, artifact digest,
  format/quantization, layer count, weight size, supported runtime/backend,
  context limits, and memory estimates.
- Maintain a Node-local catalogue/cache separately from the Coordinator's
  logical catalogue and placement policy.
- Have Nodes advertise model availability and hardware capacity. Distinguish
  “can run this model locally,” “can provide a compatible RPC backend,” and
  “has the model artifact cached for a warm-spare or standalone role.”
- Replace global, single-model assumptions (`RPC_MASTER_MODEL`,
  `MODEL_SIZE_BYTES`, `MODEL_LAYERS`) with model-specific validated
  configuration passed to scheduling and worker startup.
- Calculate layer placement from actual per-device usable memory, with
  safety headroom, minimum layer constraints, and explicit handling for CPU
  workers. Verify that assigned layers cover the model exactly once and that
  split weights match the assignment.
- Require compatible llama.cpp RPC versions and backend support on every
  active worker. Require the model artifact on the model-loading master, and
  on a warm spare only when it may assume a model-loading role. Fail admission
  with an actionable reason when a node cannot join the selected pipeline.
  Separately, resolve the upstream RPC security warning before enabling this
  path for sensitive or commercial workloads.
- Expose one model picker in Launcher chat. In local mode it selects the
  local model; in Coordinator mode it selects a Coordinator model profile.
  Display whether a request remains local or is routed across Nodes.

**Heterogeneous hardware**

- Define a supported build/runtime matrix for Windows, macOS, Linux and
  NVIDIA, AMD, Intel, and Apple accelerators.
- Keep the worker's local accelerator backend separate from the
  vendor-neutral RPC protocol. Test actual mixed-vendor pipelines instead of
  relying on the protocol being vendor-agnostic. The current llama.cpp RPC
  backend is explicitly described upstream as fragile/insecure; hardware
  compatibility alone is not production approval.
- Replace or extend the current Linux-only `scripts/install-spoke.sh` path
  with Node-native installation and update behavior on supported desktop OSes.
  Avoid making users compile llama.cpp or install Python to join a Coordinator.
- Track model distribution, catalog curation, and first-run verification in
  [#27].

**Relevant code areas:** [src/core/rpc_scheduler.py](../../../../src/core/rpc_scheduler.py),
[src/core/supervisor.py](../../../../src/core/supervisor.py),
`scripts/spoke-agent.py` (retired since; ADR-047),
[scripts/install-spoke.sh](../../../../scripts/install-spoke.sh), and the RPC
service in [docker-compose.yaml](../../../../deploy/docker/docker-compose.yaml).

### Phase 4 — Complete failover and reliability guarantees

- Keep the six-tier policy explicit and ordered: warm-spare recovery,
  permitted same-model alternatives, and terminal fail-loud behavior.
- Separate scheduler recovery mechanics from supervisor routing policy in
  documentation and code. Make it clear which component executes each tier.
- Verify that warm spares are ready for the role they will assume and have
  enough usable capacity; only a spare that may become the model-loading
  master needs the full model artifact. Verify the rebuilt topology still fits
  the entire model.
- Test that partial RPC is allowed only by policy and still serves the same
  model. External APIs must be opt-in and clearly disclose that data leaves
  the private network.
- Preserve the HTTP 503 plus `Retry-After` behavior when no permitted
  alternative exists. Do not return a smaller model or a success-shaped
  fallback.
- Complete planned drain behavior in [#21]. Document that unexpected power
  loss can interrupt an in-flight generation even when conversation history
  is checkpointed.
- Expand the current rehearsal, which covers tiers 2, 3, and 6, to exercise
  warm-spare promotion and any enabled marketplace/external tiers. Keep
  claims limited to what has passed automated and real-hardware tests.

**Relevant code and tests:** [FAILOVER-HIERARCHY.md](../../FAILOVER-HIERARCHY.md),
[src/core/supervisor.py](../../../../src/core/supervisor.py),
[src/core/rpc_scheduler.py](../../../../src/core/rpc_scheduler.py),
[scripts/tests/failover/run-all.sh](../../../../scripts/tests/failover/run-all.sh),
and `scripts/spoke-agent.py` (retired since; ADR-047).

### Phase 5 — Release, upgrade, and adoption readiness

- Publish separate Node and Coordinator artifacts with clear prerequisites:
  - Node: signed native installer; no Docker, WSL, Odoo, or source checkout.
  - Coordinator: supported server install; Docker requirements documented;
    no mandatory Odoo.
- Verify fresh installation and upgrade paths, including interrupted
  downloads, rollback, database migration failure, and uninstall/data
  retention behavior.
- Provide Coordinator status, doctor, backup, restore, and upgrade commands
  from [#11]–[#15].
- Complete release signing and auto-update acceptance criteria in [#10].
- Publish model catalogue and onboarding guidance. Ensure the advertised
  “first model / first response” journey matches the shipped installers.

## Acceptance criteria for calling the solution complete

### Node-only

- On a clean supported Windows, macOS, or Linux machine with no Docker, WSL,
  Odoo, Python, or repository clone, a user can install the Launcher, select
  and download a compatible model, and chat locally.
- Restarting the Launcher preserves local settings, model catalogue state, and
  chat history.
- A model that exceeds safe memory limits is blocked by default; an explicit
  override is recorded and shown.
- Define and measure what the advertised 60-second experience means
  (installation, launch, or first model selection); benchmark first-token time
  separately on documented hardware and model sizes.
- Installer signing, update verification, and uninstall behavior pass on each
  supported OS.

### Coordinator without Odoo

- A clean Coordinator deployment starts and passes health checks with no Odoo
  URL, credentials, database, container, or `odoo-proxy` service present.
- A Node can enroll, send heartbeats, advertise a model, receive a governed
  inference request, and be removed/revoked.
- Identity, tenant isolation, secrets, audit, and policy are enforced by the
  Coordinator's own services.
- Verify Coordinator RBAC, budgets, append-only audit behavior, and OpenBao
  secret access independently of any ERP connector.
- Stop/remove Odoo and `odoo-proxy` after deployment; Node registration,
  model routing, distributed inference, health, and failover continue to
  work. Separately verify that an explicitly configured customer ERP workflow
  can use the optional connector without making Core depend on it.

### Model selection and distributed inference

- Local and Coordinator model pickers show only models valid in the active
  mode and report model identity/version.
- A single-node model request routes to a capable Node; a pipeline request
  uses one model loaded by the master and compatible RPC backends from its
  workers. Verify artifact-cache requirements separately for warm spares.
  Keep the current llama.cpp RPC path experimental until its security review
  gate passes; do not use it for sensitive production traffic solely because
  the network is tunneled.
- Mixed-vendor combinations are tested on actual supported devices, with
  measurements for load time, throughput, memory use, and error behavior.
- Insufficient VRAM, a missing master model artifact, incompatible worker
  versions, and unavailable Nodes produce explicit, actionable errors.

### Failover

- Each enabled tier has an automated test; hardware-dependent tiers have a
  recorded rehearsal on representative systems.
- Warm-spare and partial-cluster rebuilds preserve model identity and verify
  memory fit.
- When no permitted fallback exists, the API returns HTTP 503 and
  `Retry-After`; it does not silently downgrade.
- Planned shutdown drains workers before stopping them. Unplanned loss has
  documented and tested recovery behavior.

### Repository validation

- Run focused Launcher, Coordinator, model-scheduling, and failover test
  suites for each area changed.
- Run `./scripts/verify-deployment.sh` only against the legacy/full Compose
  deployment it currently verifies. Coordinator changes targeting the
  Odoo-independent architecture need a separate clean-stack verification
  profile and tests that run with Odoo and `odoo-proxy` absent.
- Add CI jobs that prove Node tests pass without Docker/Odoo and Coordinator
  tests pass with Odoo services absent.

## Recommended sequencing and ownership

1. **Docs/decisions:** complete Phase 0 and resolve Coordinator install-host
   behavior before implementation.
2. **Launcher/Node:** complete local store, runtime, model catalogue, chat,
   and admission control. Do not block Node-only validation on Coordinator
   readiness.
3. **Coordinator decoupling:** move platform state and identity out of Odoo;
   make the Odoo-free compose install and API work before building broader
   connector features.
4. **Distributed inference:** connect the model registry to runtime
   capabilities and validate mixed hardware.
5. **Failover and operations:** complete rehearsals, signed releases,
   upgrades, backups, and support tooling.

The repository's [WORKFLOW.md](../../WORKFLOW.md) calls for one issue, branch, and
logical change at a time, and says cross-area changes should be split. Treat
this report as the completion map, not as approval to bundle Launcher,
Coordinator, inference, and documentation work into one change.

## Full-platform review findings and required changes

The following findings expand the review beyond the Node/Coordinator delivery
plan. They should be tracked as separate, testable work items.

### Runtime and distributed-inference blockers

- **Replace in-container Docker control.** The scheduler's
  `recreate_master()`/`stop_master()` paths invoke `docker compose` from the
  LangGraph service ([rpc_scheduler.py](../../../../src/core/rpc_scheduler.py)).
  The production Compose image installs Docker and Compose
  ([Dockerfile.langgraph](../../../../deploy/docker/Dockerfile.langgraph)), but the
  service intentionally has no Docker-socket mount; the hardening tests enforce
  that restriction ([test_compose_hardening.py](../../../../src/core/tests/test_compose_hardening.py)).
  With no separately configured Engine endpoint, these scheduler operations
  cannot control the host daemon. Do not resolve this by mounting an
  unrestricted Docker socket into the API container. Move lifecycle control to
  a narrowly scoped, authenticated host/node agent or orchestrator interface,
  and test reconfiguration, stop, restart, and failure handling end to end.
- **Fix and test layer assignment.** `compute_layer_assignment()` derives
  normalized capacity shares and then sums them as `remote_share`; for a
  non-empty backend set the sum is approximately one, so the minimum-remote-
  share guard cannot reject a genuinely under-capacity remote assignment.
  Correct the calculation against the intended total capacity and add focused
  tests for empty, local-only, low-capacity, and mixed-capacity placements.
- **Complete scheduler/failover verification.** Add scheduler-specific unit
  and integration tests for assignment, warm-spare eligibility, worker loss,
  master recreation, fail-loud HTTP 503/`Retry-After`, and each enabled
  failover tier. The current failover documentation reports no tier verified
  on hardware, and the rehearsal does not exercise all six tiers. Separate
  “implemented,” “automated-test passed,” and “hardware rehearsed” status.
- **Resolve the upstream RPC security warning before production use.** The
  spoke installation path can disable WireGuard and bind the RPC listener to
  a LAN address, which increases exposure. More importantly, llama.cpp
  describes its RPC backend as fragile and insecure and warns against
  sensitive-environment use. Do not treat a VPN/TLS tunnel or trusted-LAN
  allowlist as sufficient approval. Keep the path experimental until a
  documented threat model, independent security review, runtime isolation,
  peer authentication, network controls, and security tests support an
  explicit release decision; choose another backend if it cannot meet the
  required security bar.

### Core ownership and Odoo boundary

- Remove Odoo as a source of Core state and runtime configuration in
  [app.py](../../../../src/core/app.py), [rpc_scheduler.py](../../../../src/core/rpc_scheduler.py),
  [llm_factory.py](../../../../src/core/tools/llm_factory.py), and
  [supervisor.py](../../../../src/core/supervisor.py). Node inventory, model
  configuration, identity, routing, health, and failover must use
  Coordinator-owned APIs and storage.
- Several active agents import `odoo_tools` directly, including GPU
  management/marketplace, lead generation, good-answer, recruitment,
  freelance, and Ask Someone. Decide and document which are Coordinator/Core
  features, Hub features, or optional customer-ERP workflows before migrating
  their data and APIs. Do not preserve an implicit requirement on NETTRADES
  Odoo modules in a supposedly Odoo-free product.
- Inventory the NETTRADES Odoo modules and assign each module's models,
  permissions, and business behavior to its owning tier. Keep
  `odoo-proxy` isolated as an optional connector to a customer's own Odoo
  system. Add tests for any retained Odoo modules; no Odoo module `tests`
  directories were found in this review.
- Prove the boundary with a clean Coordinator deployment and test suite where
  Odoo, `odoo-proxy`, Odoo URLs, and Odoo credentials are absent. Separately
  test that disabling an optional ERP connector affects only workflows that
  use that connector.

### Installer, deployment, and operations

- Replace the Coordinator onboarding instruction in
  [getting-started.md](../../getting-started.md) that points users to
  `scripts/destroy-rebuild.sh`. That script tears down the Compose stack and
  removes named data volumes; it is a reset tool, not an installer. Its
  production refusal depends on finding `ENVIRONMENT=production` in `.env`;
  with no `.env` it does not refuse, and `--yes` bypasses the interactive
  confirmation. Make the ordinary setup path non-destructive, label reset as
  development-only, and explain exactly which state it deletes and preserves.
- Align the two LangGraph image definitions. CI builds
  `src/core/Dockerfile`, while the production
  Compose service uses [Dockerfile.langgraph](../../../../deploy/docker/Dockerfile.langgraph).
  Build and test the same image used by Compose, or consolidate the definitions
  so CI validates the production artifact and its runtime dependencies.
- Decide whether [deploy/kubernetes/](../../../../deploy/kubernetes) and its
  Talos/GPU-stack paths are supported Coordinator deployments, experimental
  infrastructure, or legacy. Bring supported manifests under the same
  Odoo-free, Node/Coordinator/Hub boundary; mark or remove stale alternatives.
- Complete the operator lifecycle already represented by issues #11–#15:
  installation prerequisites, configuration validation, status/doctor,
  backup and restore, upgrades, migrations, rollback, uninstall, and data
  retention. Add documented recovery procedures and tests for interrupted
  upgrades and failed migrations.

### CI and test coverage

- Keep [.github/workflows/tests.yml](../../../../.github/workflows/tests.yml) as the
  strict test gate, but make [.github/workflows/ci-cd.yml](../../../../.github/workflows/ci-cd.yml)
  truthful: lint commands currently end in `|| true`, and its test job is
  commented out. Required checks should fail on lint/build errors rather than
  report success-shaped results.
- Add required CI coverage for the production Compose image, Odoo-free
  Coordinator startup/inference, scheduler lifecycle, migrations, and the
  supported Node packaging/install paths. Add hardware-matrix jobs or recorded
  hardware rehearsals for accelerator combinations that cannot run in generic
  CI.
- Add a documentation build/link check. Existing automated coverage includes
  Core Python tests, one Launcher unit-test file, and a Windows service build;
  it does not demonstrate a clean Node installation, full Odoo-free
  Coordinator inference, or mixed-hardware failover.

### Documentation and product-contract cleanup

- Reconcile the current product contract across [README.md](../../../../README.md),
  [VERIFICATION.md](../../../../VERIFICATION.md), Architecture.md,
  [ROLES.md](../../ROLES.md), TRANSITIONS.md, [FUTURE-STATE.md](../../FUTURE-STATE.md),
  [database-schema.md](../../database-schema.md), [api-reference.md](../../api-reference.md),
  [COMPONENT-MAP.md](../../../../COMPONENT-MAP.md), and deployment guides. The README
  and Architecture document contain both the new Odoo-independent target and
  extensive older Odoo-centric flows; verification still treats Odoo as a
  Core dependency. Mark each claim as current, planned, experimental, or
  retired, and remove contradictory instructions rather than appending more
  target-state text.
- Repair mkdocs.yaml: its navigation references missing or
  case-mismatched pages, including the root Try It Now/Getting Started pages,
  lower-case `developer/architecture.md`, `developer/bridge-architecture.md`,
  `developer/quick-start.md`, several troubleshooting pages, governance
  contribution pages, appendix pages, and `community.md`. Build the published
  site in CI so navigation cannot silently drift again.
- Publish one feature-ownership and deployment matrix for Node, Coordinator,
  optional customer ERP connectors, and Hub. It should distinguish code that
  exists from product capabilities that are only described, and identify
  which data/API owns each feature.
- Add user-facing operations material for supported platforms, resource and
  hardware requirements, network/security defaults, model compatibility,
  telemetry/data flows, upgrade/backup behavior, and troubleshooting. Ensure
  all quick starts use non-destructive commands and match the actual shipped
  installer rather than the repository's development stack.

## Production-readiness review update

This update re-checks the implementation-plan claims against the current
source and deployment files. It does not certify the product for production,
millions of users, or any untested hardware topology.

### Critical product blockers

- **Core is still Odoo-dependent.** The current Compose graph starts Odoo,
  injects Odoo credentials/configuration into LangGraph, and makes
  `langgraph-server` depend on `odoo-proxy`. Runtime inventory, model/provider
  configuration, cluster policy, scheduling, and failover still issue Odoo
  JSON-RPC requests. The Odoo-free product boundary is therefore an
  implementation target, not a property of the current deployment.
- **Failover policy must fail closed.** `supervisor.py` initializes
  `allow_dynamo_fallback` to `true` and can retain that default when the Odoo
  policy read fails or returns no cluster. A control-plane outage must not
  silently authorize an alternate inference destination. Persist policy in
  Coordinator-owned state and test absent, stale, denied, and unavailable
  policy cases.
- **Distributed scheduling has correctness and responsiveness defects.**
  `compute_layer_assignment()` normalizes only the remote capacities, making
  its `remote_share` check ineffective; it also treats unknown per-GPU memory
  as 1 GiB and can leave layers unassigned after rounding (28 layers over
  three equal workers can yield 9+9+9). `stop_master()` uses blocking
  `subprocess.run()` and is called directly from asynchronous node-loss
  recovery paths. Correct admission and exact layer coverage, then prove the
  health/API event loop remains responsive during bounded recovery.
- **No demonstrated tenant transactions or durable audit.** `init-infra.sql`
  contains tables for Coordinator state, secrets/audit, idempotency, sagas,
  session binding, and failure logs, but the reviewed Core source has no
  runtime references to those declared operational tables. The health monitor
  and routing event history are process-local memory. This leaves restart
  durability, concurrent retries, audit guarantees, and multi-replica
  consistency unproven. Treat DDL as schema scaffolding until runtime and
  failure tests pass.
- **Scale and availability targets are absent.** The open #30 target of 500
  concurrent requests is a bounded test, not evidence for millions of users.
  Its `/v1/chat/completions` path does not match a route in `src/core/app.py`;
  the current UI sends completion requests to its configured `LLM_BASE_URL`.
  First define the supported Coordinator deployment profile, request path,
  workload, SLOs, database/pool limits, rate limits, availability, and RPO/RTO.
  Keep Hub SaaS scale claims separate from a single self-hosted Coordinator.
- **The clients do not use one Coordinator chat/model contract.**
  Electron Launcher chat invokes LangGraph `/invoke`; `nettrades-ui` sends
  `agent-*` models to LangGraph `/runs` but sends other models directly to
  `LLM_BASE_URL`. The web UI returns a default model list on backend failure,
  emits streamed LangGraph failures as ordinary chat content (including
  exception details), and its GPU/discovery routes still call `odoo-proxy`.
  Implement one Coordinator-owned catalogue, placement/policy API, and error
  contract; test the same model identity and policy decision through both
  clients.

### High-priority reliability, security, and release gaps

- **Identity is not yet enterprise RBAC.** The LangGraph service correctly
  applies global fail-closed service-key middleware, protects the
  self-authenticated heartbeat separately, and has focused route-auth tests.
  This should be retained. A shared service key is not user/tenant identity,
  scoped Node enrollment, role authorization, or tenant isolation; those
  remain implementation requirements.
- **Error contracts are inconsistent.** `/tokens` returns an empty list after
  an upstream failure. `/cluster` and `/rpc/relaunch` can return upstream or
  exception detail to clients. Distinguish empty data from unavailable
  services; return stable, correlated error responses and keep sanitized
  diagnostics in server logs.
- **The Launcher artifact is still the repository/deployment controller.**
  `launcher/package.json` packages Compose and scripts, and its Debian
  dependencies include Docker. `main.js` retains repo-relative paths,
  Compose, WSL, and legacy enterprise integrations. Electron context
  isolation is enabled and Node integration is disabled, but the renderer
  bridge remains broad and needs payload validation, sandbox review, and a
  narrower least-privilege API.
- **The packaged desktop dependency closure is incomplete for both current
  Compose use and the target native Node.** `extraResources` copies selected
  Compose and shell files, not all referenced Compose/build assets, and does
  not bundle a native inference server or local database. Build and verify a
  clean-install artifact rather than assuming a source-tree development run
  represents the packaged product.
- **The UI access posture needs deployment-specific regression tests.**
  Compose currently binds `nettrades-ui` to `127.0.0.1:3002` and defaults
  `ALLOW_ANONYMOUS_UI` to false; its guard allows unauthenticated chat only
  from loopback unless explicitly opted in. Preserve this local-safe default,
  but validate proxy-aware identity and tenant authorization before remote
  organizational exposure. Public health/model-list and admin routes need
  individual authorization checks.
- **The container isolation claims are configuration-dependent.** The
  deployment `.env` defaults LangGraph and UI runtimes to empty/runc, while
  Compose sets `seccomp=unconfined` on `langgraph-server`. The comments
  describe gVisor as an option for untrusted workloads, not the default. Do
  not claim multi-tenant sandboxing until the supported runtime, syscall
  restrictions, egress policy, and deployed configuration are tested together.
- **Release integrity is not established by auto-update code alone.** The
  package has electron-builder publishing and updater wiring, but the
  tag-triggered [release workflow](../../../../.github/workflows/release.yml) targets
  `installer/` and Node 18 even though the actual package is in `launcher/`
  and no `installer/` directory exists. The reviewed release workflow has no
  signing or notarization steps. Release automation must build the actual
  package and produce and verify signed, versioned artifacts with immutable
  digests, SBOM/provenance, migration compatibility, and recovery evidence.
- **Current install guidance is unsafe for ordinary onboarding.**
  `getting-started.md` directs users to `destroy-rebuild.sh`, which removes
  database/model-related volumes and is guarded only by a production marker
  in `.env`; `--yes` skips the confirmation prompt. Replace it with a
  non-destructive, versioned installer/upgrade path and make destructive
  reset commands explicitly development-only.

### Verified controls and validation limits

- Keep the current global authentication middleware, weak-key rejection,
  explicit development-only bypass, CORS-closed-by-default behavior, and
  route-auth tests as regression gates while replacing the single-key model.
- The latest local validation passed: Core tests **330 passed, 28 skipped**
  with 16 warnings; Launcher `node --check main.js` and
  `node --test test/compose-gpu.test.js` passed (**5 tests**). This confirms
  the current focused suites only; there are no demonstrated scheduler
  allocation/recovery, Odoo-free inference, native installation, migration,
  or hardware failover acceptance results.
- GitHub currently lists 32 open issues, #3–#34, verified on 2026-12-08.
  PR #35 (`fix/bug-042-nested-one2many`) is open against `main` and says it
  closes issue #5. Do not mark #5 resolved until the PR is merged and its
  required checks pass. The repository default branch is `main`.
  Issue #30 itself requests a 500-concurrent
  load test and fixed `verify-deployment.sh` count; both acceptance criteria
  need a real API route and a defined deployment profile.
- The strict CI workflow runs the Core pytest suite, Launcher syntax/unit
  checks, and Windows-service cross-build; it does not prove native Node
  installation, Odoo-free Coordinator inference, database migration/recovery,
  or hardware failover. `ci-cd.yml` still suppresses lint failures and builds
  a different LangGraph Dockerfile from production Compose.
- No MkDocs site build or deployment test was run. Core/Launcher test passes
  are not a substitute for package, transaction, distributed-inference, and
  production-image gates.
- Issue-to-test traceability, AC identifiers, and the proposed CI validation
  process are documented in the
  [implementation plan](PLATFORM-AGENT-IMPLEMENTATION-PLAN.md); they are not
  yet implemented in the repository or enforced by CI.
- The previous response overstated the workflow fix: only the workflow review
  report contains a proposed branch-check example. The tagged
  [WORKFLOW.md](../../WORKFLOW.md) remains unchanged and still contains invalid
  `<number>` shell placeholders and the fixed `PASS: 32 FAIL: 0` requirement.
  It also directs rebasing on `dev-deployment1`; the current default branch,
  `ci-cd.yml` PR filter, and open PR #35 use `main`. No branch-protection
  settings were inspected.

### Documentation contradictions confirmed in this review

- The root [README](../../../../README.md) now describes Odoo as optional and keeps
  `odoo-proxy` as the fast Odoo path, but
  [developer/README.md](README.md) still calls Odoo the single source of truth.
- Architecture.md describes a no-Odoo Coordinator in its
  product-tier table, while its database diagram and invariants still put GPU
  registry, LLM configuration, and checkpoints in Odoo.
- [database-schema.md](../../database-schema.md) still says Core reaches the Odoo
  database only through `odoo-proxy`/MCP, and
  [STRATEGIC-ROADMAP.md](../../STRATEGIC-ROADMAP.md) still directs retiring
  `odoo-proxy` in favor of MCP. Both conflict with the approved hybrid
  connector direction and Odoo-independent Core.
- docs/mkdocs.yaml contains case-sensitive, duplicate, and
  missing navigation targets. The documentation contract needs a real site
  build and link validation, not just edits to the README.

## Work not performed

This report adds no runtime behavior, installer, schema migration, API
endpoint, or test. The changes above are proposed implementation work and
should be delivered through the repository's normal issue/branch workflow.

## Issue references

- [#3] Odoo-proxy legacy JSON-RPC admin-UID security issue (optional ERP
  connector gate; not a NETTRADES Core dependency).
- [#5] BUG-042 — audit-views.py false positive on nested One2many fields.
  PR #35 is open against `main` with a proposed fix; it is not merged.
- [#7] Launcher runtime/local-store split.
- [#8] Bundle llama-server per platform.
- [#9] SQLite WAL local store and remove local Odoo reads.
- [#10] Signing and auto-update.
- [#11] Coordinator upgrade/migration/rollback.
- [#12] Coordinator status and doctor commands.
- [#13] Scheduled Coordinator backups.
- [#14] Coordinator install-root decision.
- [#15] Coordinator upgrade-mechanism decision.
- [#17] Decouple control plane from Odoo.
- [#20] Resolve `odoo-proxy` retirement contradiction.
- [#21] Draining heartbeats and shutdown hooks.
- [#23] Separate connection pools.
- [#24] Move node and cluster state out of Odoo.
- [#26] Fast-path endpoint and observability tables.
- [#27] Model distribution and catalogue.
- [#28] Launcher VRAM admission controller.
- [#29] Native identity and row-level security.
- [#31] MCP server/adapters while retaining `odoo-proxy`.
