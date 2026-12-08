# NETTRADES Platform — Strategic Roadmap & Agent Execution Blueprint

**Document Purpose:** Authoritative product strategy, architectural sequence, and step-by-step engineering specification for AI coding agents and developers building NETTRADES.
**Baseline Verified:** `PASS: 32  WARN: 0  FAIL: 0` (OpenBao, 3-DB PostgreSQL split, LangGraph Supervisor, 14 Odoo modules).
**Last Updated:** 2026-12-05

---

## 1. Strategic Thesis: Why & How NETTRADES Wins

### The Market Gap
* **Hobbyist Local Runners (Ollama, LM Studio):** Excellent single-machine UX, but lack multi-node heterogeneous GPU pooling, RBAC, encrypted secret management, audit logs, and deterministic failover. Cannot pass enterprise security reviews.
* **NVIDIA PAIR (Personal AI Router):** Released late 2026. Excellent at LAN routing and compatible with Ollama/LM Studio. However, it is a *router*, not a governed platform. It has no RBAC, no audit trails, no per-user budgets, and no model splitting (pipeline parallelism). 
* **Odoo 20 Native AI:** Locked behind paid Enterprise plans and Odoo IAP cloud credits, preventing true on-premise sovereignty.
* **Heavyweight Sovereign Clouds (IBM, Oracle):** Enterprise-grade governance, but expensive, slow to procure, and locked to proprietary hardware.

### NETTRADES' Winning Position
**An enterprise-grade sovereign AI fabric packaged with 1-click desktop simplicity.**
1. **Mass-Market Hook (NETTRADES Node):** Free, 60-second native installer (Windows/macOS/Linux — **zero Docker, zero Odoo, zero WSL2**). Pools heterogeneous GPUs (NVIDIA, AMD, Intel, Apple) into a single local inference cluster with a Claude-grade UI. Includes a **VRAM Admission Controller** to prevent OOM crashes.
2. **Enterprise Upgrade (NETTRADES Coordinator):** When teams scale, Nodes connect to a Coordinator (FastAPI + PostgreSQL + Valkey + OpenBao) for RBAC, budgets, append-only audit logs, 6-tier fail-loud routing (HTTP 503), and high-concurrency orchestration — **still with zero mandatory Odoo dependency**.
3. **Optional ERP Integration (MCP):** Odoo, Salesforce, SAP, and n8n connect externally via Model Context Protocol (MCP) rather than sitting inside the NETTRADES control plane.

---

## 2. Non-Negotiable Engineering Invariants (For All Agents)

Every pull request and agent session MUST enforce these rules:
1. **Never Silently Downgrade Models:** If a pinned RPC cluster fails, route only to a same-model fallback (warm spare, vLLM, partial RPC, or opt-in external API) or fail loudly with `HTTP 503 + Retry-After: 30`. Never fall back to a smaller local model.
2. **Zero External Data Leakage by Default:** `allow_external_api_fallback` is always `False` unless explicitly enabled by an administrator per cluster/model.
3. **Zero Odoo Imports in `src/core/` Control Plane:** New code in `src/core/` must read/write `nettrades_infra`, `checkpoints`, Valkey, and OpenBao — never Odoo JSON-RPC.
4. **Native Desktop Execution for Nodes:** The Node must run natively on Windows, macOS, and Linux without Docker or WSL2.
5. **OpenBao Raft Constraints:** The `cluster_address = "0.0.0.0:8201"` line in `docker-compose.yaml` is mandatory for Raft clustering. Do not remove it.
6. **The Baseline Must Pass:** Every phase must preserve `verify-deployment.sh` at `PASS: 32 FAIL: 0`. If a phase regresses the baseline, it is not complete.

---

## 3. Target Two-Tier Architecture

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ TIER 1: NETTRADES NODE (Mass-Market Default — Zero Docker / Zero Odoo)  │
│                                                                         │
│  Electron Launcher (launcher/) ──► Local Web UI (nettrades-ui :3002)    │
│         │                                   │                           │
│         ├──► SQLite (WAL mode: ACID state, local users, API keys)       │
│         ├──► OS Keychain (DPAPI / macOS Keychain / Secret Service)      │
│         └──► Native Inference Binary (llama-server / rpc-server)        │
│                 ├─ NVIDIA CUDA  ├─ AMD Vulkan/ROCm  ├─ Intel  └─ Metal  │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ Optional "Join Coordinator" (HTTPS/WG)
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ TIER 2: NETTRADES COORDINATOR (Enterprise / Millions of Users)          │
│                                                                         │
│  Traefik TLS ──► FastAPI / LangGraph (src/core/ — Stateless Workers)    │
│                     ├──► OpenBao (ADR-020: Secrets, AppRole, KMS)       │
│                     ├──► Valkey (Sessions, Rate Limits, Routing Cache)  │
│                     ├──► PgBouncer ──► PostgreSQL 16:                   │
│                     │       ├─ db: nettrades_infra (Nodes, RLS, Sagas)  │
│                     │       └─ db: checkpoints (LangGraph state)        │
│                     └──► MCP Gateway ──► [Optional: Odoo / SAP / n8n]   │
└─────────────────────────────────────────────────────────────────────────┘

```

## 4. Phased Execution Roadmap (Strict Dependency Order)

### Phase 0: Documentation Sync & Graceful Shutdown (Week 1)

Why: Prevents active token generation from dropping mid-stream when a spoke shuts down, and aligns docs with the verified 32/32 codebase.
Tasks:

1. Docs Sync: Update `Architecture.md` (§10 & §14) to move `db: nettrades_infra`, `db: checkpoints`, and `OpenBao` from Planned to Shipped.

2. Draining Heartbeats:

    * `scripts/spoke-agent.py` (_shutdown): Send self.heartbeat(draining=True) before calling self.rpc.stop_all().

    * `src/core/node_health.py`: Add draining: bool = False to NodeHealth. Treat draining == True as is_healthy = False.

    * `src/core/app.py` (`_HeartbeatRequest`): Accept optional `draining: bool = False`.

3. OS Hooks: Add `ExecStop` + `TimeoutStopSec=90` to the systemd unit in `scripts/install-spoke.sh`.

Exit Criterion: Stopping a spoke via `systemctl stop nettrades-spoke` marks the node unhealthy in `GET /nodes` within 1 heartbeat (<10s) without dropping in-flight requests.

### Phase 1: Decouple Control Plane & Secrets from Odoo (Weeks 2–3)

**Why:** Removes Odoo from the inference and scheduling hot paths so `langgraph-server` and `nettrades-ui` boot and route with the `odoo` container completely stopped.

**Tasks:**

1. **Three Connection Pools:** In `src/core/app.py`, configure async `psycopg_pool` for `nettrades_infra` and `checkpoints`.

2. **Migrate Node & Cluster State:**

    * `src/core/node_health.py`: Persist heartbeats via `INSERT ... ON CONFLICT DO UPDATE` into `nettrades_infra.nettrades_rpc_node`.

    * `src/core/rpc_scheduler.py`: Read/write cluster topology from `nettrades_infra.nettrades_rpc_cluster`.

3. **Migrate Provider Config to OpenBao:** Store LLM provider endpoints and keys in `secret/nettrades/providers/*`. Remove JSON-RPC calls from `src/core/tools/llm_factory.py`.

4. **Fast-Path & Observability Tables:**

    * Add `nettrades_agent_runs`, `nettrades_agent_steps`, `nettrades_tool_calls` to `init-infra.sql`.

    * Add `/v1/chat/completions` fast-path in `app.py`.

    * **CRITICAL DESIGN:** The fast-path must read a Valkey routing table (`(model_name) -> node_ids`). If the table is older than 20s, fall back to the full supervisor path. The fast-path must write a **minimal checkpoint row** to the `checkpoints` DB before the first token (for crash recovery), and delete it on success.

**Exit Criterion:** Stop the `odoo` container (`docker compose stop odoo`). Send `POST /v1/chat/completions` and `POST /invoke`. Both must succeed with zero Odoo RPC errors.

### Phase 1.5: Distribution Seeding (Weeks 3-4, parallel with Phase 1)

**Why:** The Node's success depends on being discoverable before it launches. Ollama's growth came from Hugging Face model pages; LM Studio's from tutorials.

**Tasks:**

1. Add a "Run on NETTRADES" badge to Hugging Face model pages (via HF Hub API or outreach).

2. Ship `ai_oca_native_generate_nettrades` as an OCA/ai PR. (Free distribution to 28M Odoo users).

3. Curate the Node's first model catalog to 8 models that fit in 8GB, 12GB, 16GB, and 24GB VRAM.

**Exit Criterion:** `ai_oca_native_generate_nettrades` is merged into OCA/ai; 3 Hugging Face model pages link to the NETTRADES install guide.

### Phase 2: Native Node MVP (Weeks 4–6)

**Why**: Delivers the 60-second, zero-Docker, zero-terminal desktop experience required for mass-market adoption.

**Tasks**:

1. **Dual-Mode Abstraction** (`src/core/control_plane.py`):

    * `LocalMode`: SQLite (WAL) at `~/.nettrades/node.db` + OS Keychain.

    * `CoordinatorMode`: PostgreSQL + Valkey + OpenBao.

2. **Native Electron Launcher** (`launcher/main.js`):

    * Detect hardware automatically (CUDA, ROCm, oneAPI, Metal).

    * Download and spawn native `llama-server` / `rpc-server` binaries directly.

    * **VRAM Admission Control**: Read total VRAM at launch. Show a green/amber/red badge on models. **Refuse to start a model that will swap** unless explicitly overridden.

    * Serve `nettrades-ui` locally on `http://127.0.0.1:3002`.

3. **Code Signing & Packaging**: Build signed `.exe` (NSIS), `.dmg` (Universal macOS), and `.AppImage/.deb` in CI.

**Exit Criterion**: Fresh Windows 11 and Ubuntu machines install NETTRADES via GUI in <2 minutes with no Docker installed, and correctly refuse to load an oversized model.

### Phase 3: Native Identity & Scale Hardening (Weeks 6–8)

**Why**: Replaces Odoo's `res.users` and ORM transactions with high-concurrency PostgreSQL primitives.

**Tasks**:

1. **Expand** `init-infra.sql`: Add `nettrades_tenants`, `nettrades_users`, `nettrades_api_keys`, `nettrades_usage_ledger`, `nettrades_saga_log`, `nettrades_idempotency_keys`. Apply Row-Level Security (RLS).

2. **Identity Clash Fix**: `nettrades_users.password_hash_algorithm` must support both `pbkdf2_sha512` (matching Odoo's current hashes) and `argon2id` (for new users). Do not force an Argon2id migration until Odoo is fully retired.

3. **ACID Transaction Wrapper** (`src/core/db.py`): Implement explicit `async with conn.transaction():` with automatic retry on `psycopg.errors.SerializationFailure`.

4. **Connection Pooling & AppRole**: Add `pgbouncer` in transaction mode. Replace static OpenBao tokens with AppRole (`role_id` + `secret_id`).

**Exit Criterion:** Load test with 500 concurrent requests against `/v1/chat/completions` with zero connection exhaustion and zero duplicate writes on retried idempotency keys.

### Phase 4: MCP Connector Coexistence (Weeks 8–10)

**Why**: Add MCP as the standard connector for systems that have no optimised proxy (SAP, Salesforce, n8n), while **retaining `odoo-proxy`** as the fast Odoo path. Per ADR-027 (2026-12-07), `odoo-proxy` is not retired — the benchmark showing Odoo MCP is measurably slower per call for high-frequency tool use is the deciding factor.

**Tasks**:

* **Ship NETTRADES MCP Server** (`src/mcp/`): Expose governed NETTRADES tools, RAG knowledge retrieval, and inference endpoints over standard MCP. This is the connector for SAP, Salesforce, and n8n.

* **Ship the Odoo MCP Adapter** (`ai_connection` / equivalent): Provide a lightweight MCP path for Odoo for operators who explicitly want a single MCP surface. It is an option, not the default.

* **Retain `odoo-proxy` as the default Odoo transport**: Keep it in the default Coordinator stack, extend it with the `/json/2/` endpoint, and document when to choose each connector (ADR-021, ADR-027).

* **Ship the OCA `ai_oca_native_generate_nettrades` connector**: Independent of connector choice; this is the free-distribution channel.

**Exit Criterion**: A Coordinator can route an agent tool call to Odoo via `odoo-proxy` (default) **or** MCP (opt-in), and to Salesforce / SAP / n8n via MCP. `odoo-proxy` remains a first-class connector in the default stack; no PR retires it.

## 5. Forbidden Refactors (Agents must not do these)

1. **Do not add a new orchestration framework**. LangGraph is the only orchestrator.

2. **Do not replace SQLite with Postgres in the Node**. The Node is zero-dependency.

3. **Do not add Docker to the Node**. Docker is Coordinator-only.

4. **Do not weaken the fail-loud tier**. Do not add a "fall back to smaller model" path.

5. **Do not import Odoo in** `src/core`. (Enforced by CI).

6. **Do not remove** `cluster_address` **from OpenBao**. It will cause a port collision.

## 6. Instructions for AI Agents

When starting a work session:

1. **Check Current Phase:**  Read `HANDOFF.md` and `git log -n 5` to confirm which tasks are already merged.

2. **Execute One Phase Task at a Time:** Do not mix UI/installer refactors with database schema migrations in the same PR.

3. **Verify Before Finishing:**

    * For Coordinator/Docker changes: Run `./scripts/verify-deployment.sh` and confirm `FAIL: 0`.

    * For Node/Standalone changes: Verify tests pass with `odoo` and `docker` completely absent.

4. **Update Docs in Same Commit:** Whenever a planned component ships, update `Architecture.md` and `HANDOFF.md` in the same commit.