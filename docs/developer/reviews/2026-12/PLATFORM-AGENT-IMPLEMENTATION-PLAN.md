# NETTRADES Platform Agent Implementation Plan

**Prepared:** 2026-12-08  
**Review update:** 2026-12-08  
**Purpose:** Turn the platform review into bounded, dependency-aware work that
coding agents can implement and verify.  
**Scope:** Node, Coordinator, distributed inference, optional business-system
connectors, Hub integration boundaries, security, transaction guarantees,
operations, and release readiness. This is an implementation plan, not a claim
that the target product is already shipped.

Related reviews:

- [Node and Coordinator completion report](NODE-COORDINATOR-COMPLETION-REPORT.md)
- [Contributor workflow review report](WORKFLOW-REVIEW-REPORT.md)
- [Competitive and architecture research](PLATFORM-COMPETITIVE-RESEARCH.md)
- [Contributor workflow](../../WORKFLOW.md)

## Product outcome

NETTRADES should make local and distributed inference easy to adopt without
trading away commercial controls:

1. A user installs the **Node**, selects a compatible local model, and chats
   without Docker, WSL, Odoo, a repository checkout, or a Hub account.
2. The user can later connect that Node to an independently installed
   **Coordinator** using an explicit enrollment flow. The same Launcher offers
   local and governed team chat without making local use dependent on the
   Coordinator.
3. An organization can use Coordinator-owned identity, policy, usage control,
   audit, and distributed inference without Odoo.
4. Enterprise connectors are enabled deliberately. `odoo-proxy` remains the
   fast optional connector to a customer's own Odoo ERP/CRM; MCP is additive
   for systems such as SAP, Salesforce, and n8n. Neither connector class is a
   prerequisite for inference.
5. The **Hub** remains optional SaaS. It is not part of the self-hosted
   Coordinator installation.

The exact meaning of the advertised “60-second” experience needs a product
decision (installer launch, first model selection, or first response). Model
download and first-token benchmarks must state the model and hardware used.

## Non-negotiable architecture and quality constraints

- **No Odoo in Core:** Node operation, Coordinator administration, identity,
  enrollment, model placement, inference, audit, and failover must work with
  Odoo and `odoo-proxy` absent. Odoo may be configured only as a customer
  connector.
- **Trust boundaries:** Nodes authenticate to Coordinators; tenant and role
  checks apply to every protected read/write; no production defaults to
  anonymous access, shared admin credentials, or public RPC.
- **Least privilege:** Do not give the LangGraph/API container unrestricted
  Docker-socket access to control the RPC master. Use a narrowly scoped,
  authenticated host-side control interface.
- **Transaction truthfulness:** Use database transactions for atomic changes
  within one database. Do not claim distributed ACID across Postgres,
  inference workers, Odoo, or MCP servers. Coordinate cross-system work with
  idempotency, durable workflow/outbox state, and compensating actions.
- **Retry safety:** A retry must not duplicate a billable action, enrollment,
  marketplace operation, or external-system write. Define idempotency keys,
  retention, conflict behavior, and replay tests.
- **Fail loud, but useful:** Preserve policy-approved fallback and the existing
  `503` plus `Retry-After` behavior when no permitted inference path is
  available. Return stable public error codes and a correlation ID; log
  diagnostics without exposing secrets or internal exception text to users.
- **No success-shaped errors:** Do not convert connector failures into empty
  lists or apparent success. The UI must distinguish “no records” from
  “service unavailable.”
- **Compatibility claims are evidence-based:** Publish only OS, runtime,
  accelerator, RPC, and model combinations that have passed the appropriate
  automated or hardware test.
- **Data isolation:** User, tenant, policy, audit, usage, model, and connector
  state must have explicit owners, retention rules, and migrations.

## Current code facts that affect agent work

These are implementation constraints, not completed features:

- [launcher/main.js](../../../../launcher/main.js) still includes Compose, repository,
  `.env`, and model-path assumptions. Issues #7–#9 describe the intended
  runtime split, bundled inference server, and local SQLite store.
- The Coordinator path still makes Odoo-backed calls from
  [app.py](../../../../src/core/app.py),
  [rpc_scheduler.py](../../../../src/core/rpc_scheduler.py),
  [supervisor.py](../../../../src/core/supervisor.py), and
  [llm_factory.py](../../../../src/core/tools/llm_factory.py). Several agents import
  `odoo_tools` directly.
- init-infra.sql contains operational
  table definitions, but its comments still place business entities in Odoo
  and its node/cluster identifiers are Odoo IDs. Saga and idempotency tables
  exist as DDL; runtime use of those tables was not found in the reviewed
  source.
- A generic `src/core/db.py` transaction wrapper does not exist. The optional
  connector base declares transactions unsupported by default. The Odoo
  connector's transaction methods keep an in-memory transaction ID and issue
  separate remote `BEGIN`/`COMMIT`/`ROLLBACK` calls; this is not evidence that
  a transaction spans multiple JSON-RPC requests. Validate or replace this
  behavior before making ACID claims.
- [app.py](../../../../src/core/app.py)'s token-list route returns an empty list when
  its Odoo request fails. That hides an outage as a valid empty result. Other
  routes and supervisor fallbacks also need a policy-by-policy error review.
- The LangGraph service has global fail-closed service-key middleware and
  route-level authentication tests. This is useful defense in depth, but one
  shared service key is not a user/tenant identity system or Coordinator RBAC.
  The heartbeat endpoint uses a separate shared secret, with a compatibility
  fallback to the service key; replace that model with scoped Node identities
  during enrollment rather than weakening the current middleware.
- [supervisor.py](../../../../src/core/supervisor.py)'s hardware lookup initializes
  `allow_dynamo_fallback` to `true` and retains that default when the Odoo
  policy lookup fails or returns no cluster. A failure to load authoritative
  routing policy must not authorize an alternate inference destination.
- Node health and routing events are process-local in-memory state. The SQL
  schema documents durable health/failure/audit records, but the reviewed
  Core source had no runtime references to the declared operational tables
  (`nettrades_rpc_cluster`, `nettrades_rpc_node`,
  `nettrades_session_binding`, `nettrades_failure_log`, `nettrades_saga_log`,
  `nettrades_idempotency_keys`, and `nettrades_secrets_audit`). This is not
  restart-durable audit or safe multi-replica coordination.
- The production Compose file supplies `DATABASE_URL` pointing at the Odoo
  database and makes `langgraph-server` depend on `odoo-proxy`. It also
  supplies `CHECKPOINT_DATABASE_URL`; creating `nettrades_infra` and its DDL
  does not establish that Core repositories use that database.
- The Compose comments describe gVisor for untrusted LangGraph/UI workloads,
  but `deploy/docker/.env` defaults `RUNTIME_LANGGRAPH` and `RUNTIME_UI` to
  empty (the documented default runtime is runc); `langgraph-server` also
  sets `seccomp=unconfined`. Do not claim default tenant sandboxing; review
  these settings against the threat model, provide an explicit supported
  runtime profile, and test the actual deployed isolation/egress controls.
- [app.py](../../../../src/core/app.py)'s `/cluster` and `/rpc/relaunch` handlers can
  include upstream or exception details in client error responses. Keep
  authentication, but return stable public error codes and correlation IDs;
  preserve diagnostics only in sanitized logs.
- The desktop Launcher and [nettrades-ui](../../../../deploy/docker/nettrades-ui/app/main.py)
  do not share one model-selection or chat contract. Launcher chat calls
  LangGraph `/invoke`; the web UI routes `agent-*` names to LangGraph `/runs`
  and sends other models directly to `LLM_BASE_URL`. The web UI's model-list
  endpoint returns a default model when the backend fails, while its streamed
  LangGraph errors are emitted as ordinary chat content (including exception
  details). GPU and discovery endpoints still call `odoo-proxy`. Define one
  Coordinator-owned model catalogue, placement/policy response, chat API, and
  typed error contract before treating either client as the enterprise UI.
- `nettrades-ui` protects chat/upload/voice with an explicit access guard and
  Compose binds its port to loopback by default. Preserve those controls, but
  test the trusted-proxy/remote deployment path and require authenticated
  tenant identity when it is exposed to an organization. Health/model listing
  and several Odoo-backed administrative endpoints need a route-by-route
  authorization review.
- The Launcher uses Electron context isolation and disables Node integration,
  but its current package includes Compose/scripts, its Debian dependencies
  include Docker, and its preload bridge exposes a broad legacy control
  surface. Review sandboxing, IPC input validation, and privilege boundaries
  while splitting the standalone Node runtime.
- The package does not include a native local inference server or SQLite
  store. Its `extraResources` copy only selected Compose files and root shell
  scripts, although the packaged Compose file expects additional repository
  build contexts, Dockerfiles, and deployment assets. The ordinary install
  path therefore remains repository/Compose-dependent and is not a closed,
  reproducible desktop installation.
- The tag-triggered [release.yml](../../../../.github/workflows/release.yml) still
  targets `installer/` and Node 18, while the actual package is under
  `launcher/` and no `installer/` directory exists. The reviewed workflow has
  no signing/notarization steps. Treat the current release path as
  unverified until it builds the actual Launcher package and verifies each
  platform artifact.
- `compute_layer_assignment()` normalizes capacity across the supplied remote
  backends and sums those normalized values as `remote_share`; its minimum
  remote-share check therefore cannot reject a low remote contribution. It
  also floors missing/zero per-GPU memory to 1 GiB and uses independent
  `round()`/minimum-one layer counts, which can leave model layers unassigned
  (for example 28 layers over three equal workers can produce 9+9+9).
- `RPCScheduler.stop_master()` is synchronous with a 60-second subprocess
  timeout, and three asynchronous `restart_without_node()` failure paths call
  it directly. Those paths can block the LangGraph event loop during worker
  loss; route process control through a bounded asynchronous/constrained
  service and test heartbeat/API responsiveness during failure recovery.
- Scheduler master recreation calls `docker compose` from the LangGraph
  service, while Compose hardening deliberately prohibits a Docker-socket
  mount. Add a constrained control service rather than weakening that
  boundary.
- The documentation still encodes conflicting ownership decisions:
  `docs/developer/README.md` and `Architecture.md` call Odoo the source of
  truth, `database-schema.md` says Core reaches Odoo through the proxy, and
  `STRATEGIC-ROADMAP.md` still says to retire `odoo-proxy` in favor of MCP.
  Update those alongside the root README, connector guidance, and diagrams;
  appending another target-state paragraph is insufficient.
- `install-spoke.sh` defaults to disabling WireGuard. The RPC listener's
  bind/peer policy must be secure by default or require a conspicuous,
  documented opt-in. More fundamentally, upstream llama.cpp currently labels
  its RPC backend a fragile, insecure proof of concept and says not to use it
  on open networks or in sensitive environments. A VPN or encrypted transport
  alone does not establish protocol/runtime safety; see the
  [competitive research](PLATFORM-COMPETITIVE-RESEARCH.md).
- CI has a strict test workflow, but `ci-cd.yml` suppresses lint failures and
  builds a different LangGraph Dockerfile from the one used by production
  Compose. `verify-deployment.sh` is tied to the legacy Odoo/full-stack
  deployment and is not an Odoo-free Coordinator test.

The current scope does **not** establish support for millions of users or
organizations. Issue #30's 500-concurrent-request target is a useful bounded
load test, not a scale guarantee; it does not yet define the deployment
profile, request mix, latency/error SLOs, database sizing, or measured result.
Define separate capacity and availability targets for a self-hosted
Coordinator and the Hub SaaS, then benchmark the actual production request
path. The current in-memory health/routing state is a specific blocker to
horizontal Coordinator replicas.

## Agent execution rules

1. Keep one issue/branch/PR per bounded change. Use a parent issue and explicit
   dependencies for a user-visible feature split across layers.
2. Assign one active owner to each shared file. Do not run agents concurrently
   on `launcher/main.js`, `src/core/app.py`, `src/core/rpc_scheduler.py`,
   `src/core/supervisor.py`, or `deploy/docker/docker-compose.yaml`.
3. Before implementation, resolve decisions that affect migrations or
   packaging. Do not let separate agents independently choose database
   ownership, API contracts, install roots, versioning, or fallback semantics.
4. Each task must state the user-visible outcome, exact owned paths, upstream
   contract/dependencies, out-of-scope paths, tests, and rollback/data
   considerations.
5. Agents must report changed files, commands run, pass/fail results, and
   unresolved risks. A skipped test is not a pass.
6. Do not close an issue merely because code was written. Close it only when
   its revised acceptance criteria pass or it is explicitly superseded by a
   recorded decision.

### Agent task template

```text
Goal:
Issue(s) and dependency:
User-visible behavior:
In-scope files:
Files owned exclusively by this task:
Out of scope:
Required invariants:
Implementation steps:
Focused tests:
Integration/upgrade tests:
Acceptance evidence:
Rollback/data migration:
Completion response (files, commands, results, risks):
```

## Work packages and dependency order

### Dependency and file-ownership map

| Package | Depends on | Exclusive primary ownership |
|---|---|---|
| WP0 Contracts | None | ADRs, product/API contract, contributor workflow |
| WP1 Data foundation | WP0 | `src/core/db.py`, DB migrations, `deploy/docker/init-infra.sql` |
| WP2 Core API decoupling | WP0, WP1 | `src/core/app.py`, Core API routes, `llm_factory.py` |
| WP3 Standalone Node runtime | WP0 API contract | `launcher/main.js`, `preload.js`, runtime/store modules |
| WP4 Inference/failover | WP1, WP2, WP3 contracts | `rpc_scheduler.py`, `supervisor.py`, `node_health.py`, `scripts/spoke-agent.py` |
| WP5 Progressive UX | WP2, WP3, WP4 contracts | Launcher renderer files and `deploy/docker/nettrades-ui/**` |
| WP6 Connectors/MCP | WP0, WP1, WP2 | `src/core/odoo_proxy/**`, `src/connectors/**`, new `src/mcp/**` |
| WP7 Install/operations | WP0, WP1, WP2 | `deploy/docker/docker-compose.yaml`, Coordinator setup/upgrade/backup scripts |
| WP8 Quality/docs/distribution | WP0 contracts; others as they stabilize | `.github/workflows/**`, `docs/**`, scoped diagnostic scripts |

WP3 can proceed in parallel with WP1 after WP0 publishes the API and model
contracts. WP8 can begin independent cleanup immediately, but final docs and
release claims must follow verified implementation. The Coordinator
deployment owner (WP7) is the sole editor of the shared Compose graph during
integration; other packages submit required service/environment changes
through that owner. WP4 owns the `node_health.py` contract; WP2 consumes its API
and requests any changes through the WP4 owner. Any unavoidable shared-file
change is serialized and integrated before the next agent starts.

### WP0 — Resolve contracts and unblock the backlog

**Owner:** Product/architecture lead, with a documentation agent.  
**Precedes:** All schema, API, installer, and integration changes.

- Record the user's Odoo boundary and the `odoo-proxy`/MCP hybrid in the
  canonical ADR and connector architecture. Issue #20 is resolved by the
  product direction: keep `odoo-proxy` optional for customer Odoo; do not make
  MCP replace that fast path.
- Reconcile the conflicting claims in `docs/developer/README.md`,
  `Architecture.md`, `database-schema.md`, `index.md`,
  `STRATEGIC-ROADMAP.md`, `node-coordinator-split.md`, and the root README.
  Explicitly label current versus target behavior; keep the standalone Node
  and Coordinator independent of Odoo and retain Odoo only as an optional
  customer connector.
- Decide and record Coordinator installation root (#14) and upgrade artifact
  strategy (#15) before agents implement backups, upgrades, or status tools.
- Define the enrollment/API contract between Node and Coordinator: identity,
  short-lived enrollment, heartbeat, node capabilities, model catalogue,
  policy decision, inference request, error response, and revocation.
- Define the supported OS/accelerator/runtime matrix, and precisely define
  the 60-second onboarding target.
- Reconcile [WORKFLOW.md](../../WORKFLOW.md) with the actual branch policy and CI.
  Correct shell placeholder examples, overlapping area labels, and its
  universal `verify-deployment.sh` requirement using the
  [workflow review](WORKFLOW-REVIEW-REPORT.md).
- Route license/pricing questions in #16 and #18 to an authorized legal or
  business decision-maker; agents may correct headers/docs only after the
  license and product tiers are confirmed.

**Acceptance:** ADRs and API contract are reviewed; no dependent agent has to
guess the Odoo boundary, database ownership, PR target, or upgrade/install
strategy.

### WP1 — Coordinator storage, identity, and transaction foundation

**Issues:** #23, #24, #29, #30; supports #17.  
**Suggested ownership:** `src/core/db.py` and migrations, `deploy/docker/init-infra.sql`,
DB tests. Keep API and scheduler integration in later packages.

- Create versioned migrations and a database access layer with distinct
  lifecycle-managed pools for Coordinator operational data and LangGraph
  checkpoints. Do not put an Odoo pool in the Core API; an optional Odoo
  connector owns its own connection lifecycle.
- Establish the Coordinator's authoritative operational database and remove
  the current LangGraph `DATABASE_URL` dependence on the Odoo database.
  Keep checkpoint storage a separately specified pool only if the owning
  LangGraph/checkpointer contract requires it.
- Replace Odoo primary keys with NETTRADES-native IDs. Define tenants,
  principals, scoped API keys, Nodes, clusters, model catalogue/placements,
  usage, policy, audit, idempotency, saga/outbox, and session/checkpoint
  references. Every tenant-owned row needs a documented tenant key and
  retention policy.
- Implement RLS and transaction-local tenant context with restricted
  database roles. Ensure migrations and background workers cannot bypass
  tenant isolation accidentally.
- Apply tenant scoping to LangGraph checkpoint/thread data as well as
  operational tables. If checkpoint storage cannot use the same RLS design,
  enforce an equivalent repository boundary and test cross-tenant thread
  access explicitly.
- Implement `async with conn.transaction()` and bounded retry for
  serialization/deadlock errors. Retries must reuse idempotency keys and must
  not replay non-idempotent external side effects.
- Implement durable idempotency records with request identity, status,
  response/result reference, expiry, uniqueness, and concurrency semantics.
  Implement saga/outbox state transitions and recovery/compensation rather
  than treating DDL tables as active behavior.
- Evaluate PgBouncer transaction mode and AppRole bootstrap (#30) with
  connection-pool sizing and failure tests. Do not add a pooler without
  validating prepared statements, session state, and LangGraph checkpoint
  behavior.
- Resolve password migration policy in #29. Since Odoo is optional rather
  than the Core identity provider, any legacy hash support must be an explicit
  import/transition path, not a continuing Odoo runtime dependency.

**Acceptance tests:** rollback leaves no partial writes; duplicate concurrent
requests create one logical operation; retries are bounded and observable;
tenant-A queries cannot read or mutate tenant-B rows; audit rows are
append-only for application roles; pool exhaustion and recovery are measured.
Run the #30 500-concurrent-request benchmark against the actual supported
chat/API path on a defined deployment profile. The issue's
`/v1/chat/completions` target must be reconciled with the current LangGraph
routes and `nettrades-ui` inference path before treating the test as product
acceptance. Report workload, hardware, latency percentiles, errors, database
pool limits, and resource use; do not treat “500” as a hardware-independent
guarantee.

### WP2 — Remove Odoo from Core and ship Coordinator APIs

**Issues:** #17, #24, #25; depends on WP0 and WP1.  
**Suggested ownership:** `src/core/app.py`, `llm_factory.py`, Core API routes,
and integration tests. Coordinate the shared `node_health.py` contract with
WP4 rather than editing it concurrently.

- Replace Odoo reads/writes for node inventory, clusters, model/provider
  configuration, registration tokens, and health with Coordinator-owned
  repositories and authenticated APIs.
- Resolve routing policy from an authoritative Coordinator repository and
  fail closed when it is missing, stale, or unavailable. No default policy
  may enable a different inference destination after a control-plane read
  failure.
- Stop silently defaulting to `odoo-proxy`, Odoo database/user/password, or
  admin credentials in Core. A missing optional connector must not break
  startup or inference.
- Store provider endpoints/secrets in OpenBao under a scoped policy (#25),
  load with bounded caching/rotation behavior, and use AppRole or the
  approved machine identity rather than a static broad token.
- Implement authenticated Node enrollment/pairing, heartbeat, capability
  advertisement, revocation, and Coordinator admin endpoints from the WP0
  contract.
- Make `/tokens`, `/cluster`, `/nodes`, and other UI-facing API responses
  backed by Core state. Return a typed unavailable/error response when a
  dependency fails; never return `{"tokens": []}` to mask an Odoo outage.
- Keep identity and ERP connector availability out of local-only Node mode.

**Acceptance:** Compose starts with no Odoo service, URL, database, or
credentials. Stop/remove Odoo after startup; admin, enrollment, heartbeats,
provider resolution, model routing, and inference continue. Test upgrade from
legacy Odoo-backed state with a versioned export/import and reconciliation
plan. Keep one authoritative writer during each migration phase; verify counts
and checksums before cutover, and document a tested rollback path.

### WP3 — Deliver the standalone desktop Node

**Issues:** #7, #8, #9, #10, #28; #27 supports discovery.  
**Suggested ownership:** `launcher/**`, the binary acquisition code from #8,
and any Node-specific parts of `nettrades-netsvc/**`. Coordinate shared
scripts through a single owner.

- Split `launcher/main.js` into lifecycle/IPC, local store, local runtime,
  model management, and Coordinator client modules. Keep preload APIs narrow
  and typed. Enable Electron sandboxing where compatible, validate every IPC
  payload, and minimize privileged shell/process operations reachable from
  renderer content.
- Use a user data directory (`~/.nettrades` or the platform equivalent),
  SQLite WAL with migrations, and the OS keychain. Remove local Node
  dependence on repository `.env`, Postgres, Odoo JSON-RPC, and Compose.
- Bundle or securely acquire a signed/versioned `llama-server` runtime for
  each supported OS/architecture. Verify provenance and checksums before
  execution; use argument arrays, readiness checks, bounded logs, cancellation,
  safe shutdown, and controlled restart.
- Rework `launcher/package.json` resource closure and build scripts together:
  the current package declares Docker dependencies and packages only selected
  Compose/scripts, not all referenced Compose/build assets. The target Node
  package must build and install from a clean machine without Docker or a
  checkout, and must not invoke Coordinator Compose services for local chat.
- Implement model catalogue/download/import/delete flows with artifact
  integrity checks, resumable downloads, disk-space checks, and clear model
  licenses.
- Implement #28 admission using free usable VRAM, model weights, context/KV
  cache, runtime overhead, and conservative headroom. Make unsupported
  estimates fail safely; require explicit, recorded user override.
- Deliver a first-run flow that detects hardware, selects a compatible model,
  reaches local chat, and can continue offline. Sign installers and updates;
  document macOS notarization and Windows/Linux trust requirements (#10).
  Record immutable artifact digests, signing identity, provenance/SBOM, and
  supported upgrade paths in the release pipeline.
- Build the “Join Coordinator” path without removing local use: show
  Coordinator identity, enrollment scope, trust/certificate status, and
  revoke/disconnect controls.
- Audit `nettrades-netsvc` and the Linux spoke installer to determine which
  pieces are optional Coordinator connectivity/support versus obsolete
  runtime prerequisites. Do not bundle WSL, Docker, or a full Coordinator
  into the desktop Node.

**Acceptance:** Install and use from a clean supported desktop with no
Docker/WSL/Python/repository. Test offline startup, corrupt/partial downloads,
model-too-large rejection, safe update/signature failure, uninstall/data
retention, and local chat. Test each advertised accelerator/OS combination
before calling it supported.

### WP4 — Distributed inference, scheduling, and failover

**Issues:** #21, #26; depends on WP1/WP2 and the Node capability contract in WP3.
**New review tasks:** layer-share calculation and constrained RPC lifecycle.
**Suggested ownership:** `src/core/rpc_scheduler.py`,
`src/core/supervisor.py`, `src/core/node_health.py`, and
`scripts/spoke-agent.py`; coordinate API-facing changes with WP2 before
merging.

- Fix `compute_layer_assignment()` so the remote-share threshold compares
  remote capacity to the intended total, not a set normalized to sum to one.
  Remove the 1-GiB admission floor for unknown/zero GPU memory; use an
  explicit conservative unknown-capacity state. Test no workers, one worker,
  low share, zero/missing memory, uneven GPUs, CPU-only, fewer layers than
  workers, and exact once-only coverage of every model layer.
- Define a versioned per-model and per-node capability contract: backend,
  runtime/RPC protocol version, usable memory, devices, model-loading role,
  artifact digest/cache state, health, and drain state.
- Keep one model identity pinned for a pipeline/session. Distinguish the
  model-loading master from RPC workers; only nodes assuming a model-loading
  role need the full model artifact.
- Replace in-container `docker compose` control with an authenticated,
  constrained host/node runtime service that only accepts typed operations
  for approved RPC services. Do not mount unrestricted Docker socket in the
  LangGraph/API container.
- Implement planned shutdown drain before worker stop (#21), bounded waiting,
  and explicit forced termination behavior. Draining nodes must not receive
  new requests.
- Make stop/recreate operations nonblocking to the async API and health
  monitor. Reproduce worker-loss recovery while concurrently polling
  heartbeat, health, and inference endpoints; set explicit subprocess
  deadlines and surface control-service failure rather than stalling requests.
- Persist authoritative node state and routing/audit events outside process
  memory before supporting multiple Coordinator replicas. Define heartbeat
  ownership, duplicate/stale-heartbeat behavior, and single-writer or
  concurrency semantics for scheduler actions.
- Exercise all six failover tiers and preserve only policy-approved
  alternatives. Ensure a “fast path” (#26) enforces the same auth, tenant
  policy, budgets, audit, model pinning, and checkpoint guarantees as the full
  supervisor path.
- Require the same-model guarantee unless policy explicitly authorizes a
  change and the UI tells the user. If no eligible route exists, return 503
  with `Retry-After`; do not fabricate an empty or successful answer.
- Treat the current llama.cpp RPC backend as experimental and not approved for
  sensitive production workloads: upstream calls it fragile/insecure and
  warns against open-network or sensitive-environment use. Do not treat
  WireGuard/TLS as sufficient proof that the protocol/runtime is safe.
- Before enabling RPC for commercial workloads, require a documented threat
  model and security review of the actual server/protocol, isolated least-
  privilege runtime, authenticated peer identity, network restrictions,
  artifact integrity, protocol/security tests, and explicit release approval.
  If the security case cannot meet the product threat model, use a different
  backend. Do not expose raw RPC to public or client networks.

**Acceptance:** Automated tests per enabled tier; integration tests for drain,
worker/master loss, control-service unavailability, model mismatch, and
recovery; representative hardware rehearsals for each published topology.
Attach topology, model digest, versions, latency, throughput, memory, and
failure outcome to each rehearsal.

### WP5 — Progressive enterprise UX and feature ownership

**Depends on:** WP2 and WP3 API contracts; inference controls from WP4.

- Before porting legacy Odoo-backed product features, publish a feature
  ownership matrix using [COMPONENT-MAP.md](../../../../COMPONENT-MAP.md): Node
  local runtime, Coordinator enterprise control plane, optional customer ERP,
  Hub SaaS, or retired. Treat GPU administration as a Coordinator candidate;
  marketplace, Ask Someone, job matching, and federation as Hub candidates;
  review fairness, data collection, Good Answer, and self-improving separately.
  These are ownership candidates, not an instruction to copy their Odoo
  implementation into Core.
- Migrate only the approved user-visible behavior and data contracts to its
  target tier. Preserve export/migration paths where customer data is involved;
  do not make Odoo modules a prerequisite for the feature.
- In local mode, show local models, local resource fit, local chat, and local
  history. Do not display enterprise services as missing dependencies.
- In connected mode, show the selected Coordinator, organization/tenant,
  assigned policy, eligible logical models, and whether a request remains
  local or uses remote Nodes.
- Provide administrator flow for organization setup, identity/roles, budgets,
  audit, Node enrollment, model availability, and connector setup.
- After successful Node enrollment, progressively surface the Coordinator
  features the user's role and organization policy permit. Keep local chat
  available when enterprise services are unavailable, and keep Hub-only
  features clearly marked as optional SaaS. Do not require Odoo or Hub signup
  to discover or administer Core features.
- Keep customer ERP workflows visibly separate from platform Core actions
  and show when data is sent outside the organization's network.
- Align `nettrades-ui` and Launcher responsibilities. Avoid two independent
  model catalogs or authorization paths; document which client is the
  Coordinator admin console and which is the Node experience. Replace the
  `agent-*`/direct-LLM split with a Coordinator model contract that returns
  eligible models and placement/policy metadata. Do not mask an unavailable
  model backend with a normal-looking default catalog or encode backend errors
  as successful SSE content. Send sanitized diagnostics to logs and preserve
  typed non-success status/error semantics for streaming and non-streaming
  requests.

**Acceptance:** E2E tests for local-only, Node joining an organization,
Coordinator admin, revoked Node, unavailable connector, and denied policy.
The same model identity and error status appear consistently in UI/API.

### WP6 — Secure optional connectors and MCP integrations

**Issues:** #3, #6, #19, #20, #31, #33, #34; depends on WP0, WP1, and WP2.

- Fix #3's Odoo JSON-RPC admin-UID issue before production customer Odoo use.
  Apply least-privilege users, per-tenant credentials, timeouts, audit, and
  scoped model/method permissions. This is a connector gate, not a Core
  dependency.
- Keep Odoo proxy as an opt-in fast connector to a client's own ERP/CRM.
  Move its pool and failure handling out of the Core inference path. Test
  Core startup and inference with the connector absent.
- Build MCP server/adapters (#31) only on top of governed Core APIs. Apply
  tool allowlists, tenant scopes, per-tool authorization, egress disclosure,
  deadlines, bounded retries, redacted logs, and audit. Odoo MCP is an
  optional adapter, not a replacement for `odoo-proxy`.
- Decide whether the legacy `nettrades_bridge` remains supported. Fix #6's
  background-thread ORM access only if that component remains in the supported
  product; otherwise document and close it as retired after migration.
- Fix #19's stale connector page. Make Odoo metrics optional (#33), and audit
  which third-party Odoo modules are actually loaded and needed (#34).

**Acceptance:** Connector off means Core remains healthy; connector on means
only explicitly authorized business workflows can invoke it. Test credential
rotation, timeout, malformed response, rate limit, outage, retry/idempotency,
tenant isolation, and audit. Verify MCP conformance against named versions
and systems before publishing compatibility.

### WP7 — Coordinator install, upgrade, backup, and support

**Issues:** #11–#15; depends on WP0, WP1, and final Compose contract.

- Resolve install root and versioning strategy first (#14–#15). Keep Node's
  per-user state independent from Coordinator's server installation.
- Create non-destructive install and upgrade flows; reserve
  `destroy-rebuild.sh` for an explicitly destructive development reset.
- Add versioned migrations with preflight, backup, health gate, rollback
  strategy, and recovery instructions. Preserve operator secrets and user
  data across upgrades.
- Add operator status/doctor tools (#12) that report actionable checks without
  leaking secrets. Add scheduled backup/restore and retention tests (#13).
- Make Coordinator optional services explicit profiles; Odoo/ERP connectors
  must not be required by the base profile.

**Acceptance:** Fresh install, upgrade, interrupted upgrade, failed migration,
restore, rollback, disk-full, and uninstall/data-retention rehearsals on a
supported Linux server. The ordinary getting-started path never deletes
volumes.

### WP8 — Quality gates, documentation, licensing, and distribution

**Issues:** #4, #5, #16, #18, #22, #27, #32; additional review findings.

- Make CI checks fail honestly. Build/test the production Compose image, add
  Odoo-free Coordinator and Node tests, add docs build/link validation, and
  define required branch-protection checks. Do not use `|| true` on required
  checks.
- Define production service objectives before claiming enterprise scale:
  capacity profiles, availability targets, SLO/error budgets, rate and
  concurrency limits, overload behavior, recovery objectives (RPO/RTO), and
  the tested upgrade/rollback window. Keep Hub SaaS scale claims separate
  from a single self-hosted Coordinator's supported capacity.
- Reconcile `src/core/Dockerfile` with the production
  [Dockerfile.langgraph](../../../../deploy/docker/Dockerfile.langgraph); CI must
  test the production artifact and not a divergent image.
- Fix #5's diagnostic false positive and #32's Intel `device_idx` regression
  test. Add regression tests for new scheduler/API/transaction behavior.
- Resolve #4 after state migration: migrate required user behavior to Core or
  explicitly retire the Odoo-specific cluster UI; do not rebuild Odoo as a
  Core requirement.
- Treat #22 as a status-verification task: mark a capability shipped only
  when its runtime wiring, deployment, tests, and operator path are present.
  DDL alone does not establish a shipped Coordinator feature.
- Resolve #16 and #18 with authorized licensing/product decisions, then
  synchronize code headers, root docs, ADRs, pricing, and packaging.
- Replace the stale tag-release workflow paths (`installer/`) with the actual
  `launcher/` package, align the Node toolchain with the supported package,
  and gate publication on platform build, signature/notarization, provenance,
  and installer/update smoke tests.
- Use #27 for an approved model-distribution/catalogue plan; external badges,
  PRs, and outreach require product approval and accurate compatibility claims.
- Repair MkDocs navigation and remove conflicting/stale Odoo-centric quick
  starts, verification steps, and architecture diagrams.
- Update the specific contradictory sources, not only the published landing
  page: `docs/developer/README.md`, `Architecture.md`, `database-schema.md`,
  `index.md`, `STRATEGIC-ROADMAP.md`, and `VERIFICATION.md`. Fix case-sensitive
  or missing paths in `docs/mkdocs.yaml`; build the docs site in CI.

**Acceptance:** Required CI passes from a clean checkout; docs site builds;
release artifacts are reproducible, signed, and have a published support
matrix. No stale claim says Core requires Odoo or that an untested device/model
combination is supported.

### Current validation commands and their scope

- Core Python tests: from `src/core`, run
  `.venv/bin/python -m pytest tests -q` (or activate that virtual environment
  first).
- Launcher unit tests: from `launcher`, run
  `node --test test/compose-gpu.test.js`; add runtime/UI/install tests as
  those modules are introduced.
- Windows service static/build check: from `nettrades-netsvc`, run the
  Windows-targeted `go vet ./...` and `go build ./...` used by
  [tests.yml](../../../../.github/workflows/tests.yml).
- Shell syntax and targeted ShellCheck/Ruff commands are in
  [tests.yml](../../../../.github/workflows/tests.yml). Keep mandatory checks
  failing on errors; do not rely on `ci-cd.yml` commands ending in `|| true`.
- `scripts/verify-deployment.sh` is a legacy/full-stack check, not a substitute
  for Node tests or an Odoo-free Coordinator integration suite.

## Issue-linked test generation and CI/CD

Tests should be derived from observable issue acceptance criteria, not
generated from implementation code or copied from another test. For each
issue, agents should:

1. Rewrite each acceptance criterion as a stable `AC-1`, `AC-2`, etc. with
   explicit Given/When/Then behavior and expected status/data. Split criteria
   that mix independent user outcomes or deployment tiers.
2. Add a failing regression test for each changed behavior before or alongside
   the implementation. Cover the success path, denied/invalid input, and
   dependency failure where those are part of the contract. Prefer public API
   behavior and invariants over private function call counts.
3. Use deterministic fakes for GPU capacity, RPC peers, inference servers, and
   network failures in normal PR CI. Reserve real GPU/no-swap, heterogeneous
   hardware, signing, installer, and high-concurrency rehearsals for
   appropriately provisioned self-hosted, scheduled, or release jobs.
4. Maintain a proposed `tests/traceability.yml` mapping of
   `issue -> AC identifier -> test runner/node ID -> CI job`. Add a lightweight
   CI validator so a mapping cannot point at a removed or renamed test.
   The manifest is traceability, not a replacement for assertions; update the
   issue, test, and mapping together whenever behavior changes.
5. Require each PR to name the covered issue and AC IDs, list the exact focused
   test command and result, and state which broader CI jobs cover it. A green
   suite does not prove an issue's acceptance criteria unless the test covers
   that behavior.

Example traceability rows:

```yaml
requirements:
  - issue: 24
    acceptance: AC-1
    tests:
      - runner: pytest
        id: src/core/tests/test_node_health.py::test_heartbeat_persists_without_odoo
    ci: coordinator-integration
  - issue: 28
    acceptance: AC-1
    tests:
      - runner: pytest
        id: src/core/tests/test_model_admission.py::test_32gb_model_rejected_on_16gb_gpu
    ci: node-unit
```

The test architecture should follow the product boundaries:

| Test layer | What it proves | Examples for this platform |
|---|---|---|
| Unit/property | Deterministic logic and invariants | Layer assignment covers every layer exactly once; unknown VRAM is not admitted as capacity; model fit accounts for weights, KV cache, and headroom. |
| API/contract | Status, schema, auth, and stable errors | Node enrollment/revocation, tenant isolation, `503`/`Retry-After`, and consistent model identity through Launcher and Coordinator UI. |
| Service integration | Real service boundaries with disposable dependencies | PostgreSQL transactions/idempotency/audit; Coordinator starts and serves routes with Odoo and `odoo-proxy` absent; Odoo connector failures do not break Core. |
| System/chaos | Multi-service recovery and policy | Simulated Node loss, drain, failover denial, master-control outage, Coordinator restart, and stale heartbeat handling. |
| Hardware/performance | Claims dependent on real hardware or load | Cross-vendor inference, no-swap admission, thermal/resource behavior, and measured concurrency/latency on a declared profile. |
| Release/install | User's clean-machine experience | Windows/macOS/Linux package build, install/upgrade/uninstall, signature verification, offline local chat, and recovery. |

Apply these layers to existing issues rather than treating issues as test
names alone:

- **#17 / #24:** revise the vague “Odoo stopped” criterion into tests that
  start the Coordinator without Odoo credentials/services, persist a heartbeat
  in Coordinator-owned storage, return it from `/nodes`, and preserve it after
  restart. Keep the optional Odoo connector in a separate test profile.
- **#28:** encode the 16-GiB/32-GiB refusal, 24-GiB/8-GiB acceptance, and
  explicit override as deterministic unit/API tests with injected hardware
  capabilities. Verify actual no-swap behavior on a hardware runner; do not
  pretend a generic GitHub-hosted runner proves it.
- **#30:** first replace `/v1/chat/completions` with the actual supported
  Coordinator route and define workload/SLO/duplicate-write semantics.
  Run 500-concurrency testing as scheduled/manual integration against an
  isolated deployment, not as a slow or flaky required unit test on every PR.
- **Distributed inference:** add deterministic scheduler tests for exact
  layer coverage, invalid/missing capacity, policy-denied fallback, worker
  loss, and `503`/`Retry-After`. Keep actual llama.cpp RPC hardware tests
  behind the separate security/release gate in WP4.

CI/CD should have one authoritative set of required checks. On every PR, run
format/lint/type checks, focused unit tests, Go build/tests, Compose validation,
Odoo-free Coordinator integration, production-image build, and documentation
build/link checks. Keep the required Core/Launcher/Node checks visible as
separate jobs. Remove `|| true` from required checks and do not require a fixed
deployment test count. The current `.github/workflows/tests.yml` is the strict
test baseline; `.github/workflows/ci-cd.yml` duplicates lint/build work,
suppresses failures, and has its test job disabled. Consolidate or make their
ownership explicit before adding more gates. Keep expensive hardware,
concurrency, installer, and release-signing checks in scheduled or release
workflows with retained logs/artifacts and declared environments. Do not use
path filters that silently skip a required check for a PR.

### Latest review evidence

- Core tests passed: **330 passed, 28 skipped**, with 16 warnings, using the
  repository virtual environment. Launcher syntax and tests passed:
  `node --check main.js` and `node --test test/compose-gpu.test.js`
  (**5 passed**). These runs do not establish Odoo-free operation, native
  desktop installation, scheduler/failover correctness, or hardware support.
- GitHub currently lists **32 open issues (#3–#34)**. The default branch is
  `main`; open PR #35 (`fix/bug-042-nested-one2many`) targets `main` and says
  it closes #5. It is still open, so the issue remains pending until merge and
  required checks pass.
- The contributor workflow still instructs rebasing on `dev-deployment1`,
  while the repository default branch, CI PR filter, and current PR #35 use
  `main`. Resolve this in workflow documentation and CI policy; do not infer
  branch-protection requirements from the PR alone.

## Open GitHub issue disposition

The repository returned **32 open issues on 2026-12-08**. Every issue below
must be implemented, explicitly deferred with an owner/reason, or closed as
superseded with a replacement link. Do not blindly implement issue acceptance
criteria that conflict with the product contract.

| Issue | Work package / disposition |
|---|---|
| #3 | WP6: fix Odoo connector identity/security before enabling it for customers. |
| #4 | WP8: resolve after #24; migrate useful behavior or retire the Odoo UI. |
| #5 | WP8: PR #35 proposes the nested-One2many audit fix against `main`; verify its focused tests and merge before closing the issue. |
| #6 | WP6: fix only if the legacy bridge remains supported; otherwise retire explicitly. |
| #7–#10 | WP3: Node runtime split, bundled server, local store, signing/update. |
| #11–#13 | WP7: upgrade/migration, status/doctor, scheduled backup/restore. |
| #14–#15 | WP0, then WP7: record install-root and upgrade-artifact decisions first. |
| #16 | WP8: confirm license with the authorized owner, then correct the header. |
| #17 | WP2: umbrella for Odoo-independent Core; split into dependent, testable work. |
| #18 | WP0/WP8: resolve licensing tiers before updating commercial claims. |
| #19 | WP6/WP8: replace stale bridge-module content with connector guidance. |
| #20 | WP0/WP6: user direction is to keep `odoo-proxy` optional and MCP additive; record and close the conflicting decision. |
| #21 | WP4: drain before stopping; test in-flight completion and bounded shutdown. |
| #22 | WP8: verify each “planned/shipped” claim against implementation and tests. |
| #23 | WP1: retain separate Core/checkpoint pools; place Odoo pool only in optional connector boundary, not Core. |
| #24 | WP2: migrate node/cluster records to native Coordinator IDs and storage. |
| #25 | WP1/WP2: move provider config and credentials to scoped OpenBao access. |
| #26 | WP4/WP5: fast path only if it preserves policy, audit, budgets, and checkpoints. |
| #27 | WP3/WP8: model catalogue/distribution; external promotion requires approval. |
| #28 | WP3: VRAM admission and safe model-fit UX. |
| #29–#30 | WP1: native identity/RLS, transaction wrapper, idempotency, PgBouncer/AppRole; revise Odoo-era assumptions. |
| #31 | WP6: governed MCP services; change acceptance so Odoo MCP/proxy are optional, not default Core services. |
| #32 | WP8: confirm Intel device index behavior and add tests. |
| #33–#34 | WP6/WP8: make Odoo metrics optional and package only audited/required third-party modules. |

### Existing issue acceptance criteria that must be revised

- #23–#26 and #29–#30 refer to the current fixed `verify-deployment.sh`
  count. Replace it with profile-specific tests; keep the legacy deployment
  verifier only for the stack it actually checks.
- #23's third Odoo pool belongs behind the optional connector, not in the
  Core API process.
- #29's Odoo password-hash compatibility must be an explicit one-time
  migration/import policy, not a reason to keep Odoo in Core.
- #30's load test must target a real supported API route; its current
  `/v1/chat/completions` path is not a LangGraph route in `src/core/app.py`,
  while `nettrades-ui` sends completion requests to its configured
  `LLM_BASE_URL`.
- #31's expectation that `odoo-proxy` remains deployed and healthy must become
  an opt-in connector test. The base Coordinator must pass with it absent.
- #22 must not mark OpenBao, database pools, or audit as fully shipped based on
  SQL files alone.

## Error, transaction, and audit contract for every agent

### Database writes

- Use database constraints and a single transaction for related writes in one
  database. Roll back the complete operation on failure.
- Use an idempotency key for retriable external-facing state changes. Concurrent
  retries must return the same logical result or a documented conflict.
- Emit an append-only audit record with actor, tenant, action, target,
  correlation ID, timestamp, and outcome in the same transaction when
  possible. If audit is written to another store, use a durable outbox and
  document the consistency guarantee.
- Treat generation/checkpoint writes and business side effects separately.
  A model retry must not duplicate a tool call, payment, ERP write, or usage
  charge.

### External operations

- No network request to Odoo, MCP, marketplace, or a model provider should be
  treated as part of a Postgres ACID transaction.
- Use bounded timeouts, explicit retryability, backoff, idempotency, durable
  operation state, and compensating action where appropriate.
- Record data egress and connector failures. If the operation cannot complete
  safely, return an explicit failure rather than a partial-success response.

### API errors and UI behavior

- Validate input before side effects. Keep stable error codes and map them to
  appropriate status classes: invalid request, unauthenticated/forbidden,
  missing resource, conflict, unavailable/transient, connector failure, and
  internal error.
- Include a correlation/request ID. Return `Retry-After` only when retry is
  meaningful and state is safe to retry.
- Keep stack traces, credentials, provider responses, and internal SQL out of
  client payloads; retain sanitized structured server logs.
- UI distinguishes empty results from unavailable/unauthorized results and
  explains approved fallback use. It must not silently switch model,
  tenant, data destination, or privacy boundary.

## Release gates

Do not call the solution commercially ready until these gates pass:

1. **Node gate:** clean install, signed runtime/update, local chat, safe model
   admission, persistence, offline behavior, uninstall and recovery tests on
   each published OS.
2. **Coordinator gate:** starts and routes without Odoo; native identity,
   RLS, least-privilege secrets, transactional state changes, backups and
   upgrades verified.
3. **Inference gate:** model-specific placement, supported hardware matrix,
   security-approved runtime/backend and control plane, all enabled failover
   tiers tested, documented 503/retry semantics.
4. **Enterprise gate:** roles, budgets, append-only audit, connector
   allowlists, data-egress disclosure, idempotent external writes, and
   connector-off behavior tested.
5. **Quality gate:** strict CI, production image build, migration and load
   tests, documentation build, signed releases, and a known recovery path.

## Decisions and approvals still needed

- Confirm the Coordinator install root and image/tag strategy (#14–#15).
- Confirm the precise meaning and measurement environment for the 60-second
  Node experience.
- Have the authorized owner settle pricing/licensing issues #16 and #18.
- Confirm which NETTRADES business modules are Core, Hub, optional customer
  ERP integrations, or retired before migrating their data models.
- Confirm supported mixed-vendor RPC topologies; do not promise arbitrary
  GPU combinations based only on llama.cpp's vendor-neutral RPC interface.
- Decide whether the current llama.cpp RPC backend can satisfy NETTRADES'
  commercial security threat model; upstream documentation currently warns
  against using it in sensitive environments.

## Review limitations

This plan is based on the code and documentation reviewed in the workspace
and the 32 open GitHub issues listed on 2026-12-08. Core and Launcher tests
passed as recorded above; this does not claim that hardware, concurrent-load,
migration, Odoo-free startup/inference, scheduler recovery, or release
acceptance tests have passed. Those require implementation and recorded
evidence.
