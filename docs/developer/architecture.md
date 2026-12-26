## `docs/developer/architecture.md`

# NETTRADES Architecture —  Authoritative Reference

**Status:** This is the canonical architecture document. Section 0 says what has changed since a diagram was drawn.

**Last updated:** 2026-12-25 (sections 0, 1 and 16; the other sections name their own date or are from 2026-12-05)

**Audience:** Anyone, a person or an AI agent, who needs to know in one document what the system looks like and what it is meant to become.

---

## 0. Changes since 2026-12-05

The diagrams below describe the system as it was on 2026-12-05. Since then:

- **Names** (ADR-031): "hub" or "Sub Hub" is now the **Coordinator**, and "spoke" is now the **NODE**. A GPU worker is a NODE role. File and option names such as `hub-manifest.json`, `install-spoke.sh` and `HUB_BIND_IP` keep their old names until they are renamed in their own pull requests.
- **Built since then:**
  - Computers, clusters, WireGuard peers and notifications are in the Coordinator's own database, not in Odoo (#24, #265, #266).
  - Tenants, workspaces and row-level security (#29), database accounts with only the rights they need (#262), and sign-in through Keycloak (#261).
  - NODE enrolment with a key pair for each computer (#167), and the GPU worker as a role of the Go daemon (#181). The Python agent `spoke-agent.py` is removed (#322).
  - Application keys (#179) and the OpenAI-compatible [inference API](inference-api.md) (#26).
  - The operational mode is stored durably and applied to every request (#185).
  - The [AI Router](ai-router.md) chooses the engine by speed and load, and the next one when an engine fails (#250, #435).
  - NODE engine safety limits that are always on: a reserve of GPU memory, low priority, a memory cap (#176).
- **Decisions behind it** (`DECISIONS.md`, accepted on 2026-12-18; the reasoning is in `architecture-review-2026-12.md` and `use-case-large-organisation.md`):

| ADR | What it changes in this document |
|---|---|
| ADR-043 Odoo exit | §4 and §10: Odoo leaves the Coordinator and the HUB. `odoo-proxy` becomes the `connector-gateway`, and Odoo is one connected system. NODEs never use Odoo. |
| ADR-044 Application access | §13: shared `LANGGRAPH_API_KEY` and `PROXY_API_KEY` give way to scoped `ntk_` application keys and service identities. Departments become workspaces on one Coordinator. |
| ADR-045 Providers and placement | §6 and §7: the operational mode (100% Sovereign AI, Hybrid Mode, Cloud, unchanged) becomes a hard sovereignty limit, set only by the administrator, 100% Sovereign AI by default, enforced where requests leave the Coordinator. Within it, the administrator's rule says which models may answer ([Which model answers](model-rules.md)), and the administrator's preferences for cost, quality and speed choose the provider; the fixed track order becomes the default order. Dynamo is a registered provider behind an authenticating gateway. Model identity, priority classes, per-turn affinity, quotas, budgets, overflow and external AI providers. |
| ADR-046 Host safety | NODEs on desktops people use: modes, quiet hours, no record of anyone's activity. |
| ADR-047 One NODE daemon | §9: the GPU worker becomes a role of the Go NODE daemon, and `spoke-agent.py` is retired. |
| ADR-048 NODE fleet | §9: NODEs find their Coordinator and enrol by pairing code or fleet token. Machine-wide model store, and a model cache on the Coordinator. |
| Changes to ADR-009 | §13: address ranges become configurable (/16 or IPv6 by default). GPU workers on a local network may run without WireGuard, behind a firewall rule that admits only the Coordinator. |

---

## 1. How to use this document

Read this document for the shape of the system: its tiers, its parts and how they talk to each other. [overview.md](overview.md) lists the page for every other question.

**Reading order:**

1. [`HANDOFF.md`](HANDOFF.md): how the work is organised, and the rules that every change must keep.
2. **This document**: the target shape, the current shape, and what the diagrams mean.
3. [`STRATEGIC-ROADMAP.md`](STRATEGIC-ROADMAP.md): what is built next, and why in that order.
4. The issue you work on, and the ADRs of its area in [`DECISIONS.md`](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md).
5. The page for the area. For `supervisor.py`, `rpc_scheduler.py` and `node_health.py` that is [`FAILOVER-HIERARCHY.md`](FAILOVER-HIERARCHY.md); for installing a computer it is [`ROLES.md`](ROLES.md).

**Do not read the whole codebase before acting.** The issue and these pages name the files for each work item.

**What this document is not:** It is not a deployment guide. It is not a bug catalog. It is not a design rationale (that is `DECISIONS.md`). It is the shape of the system, in pictures, with enough commentary that a reader can reason about what should exist and what should not.

---

## 2. The four planes

Rule: the planes degrade independently. The data plane runs with no Coordinator, no Postgres, no Odoo, and no Docker.


| Plane	| Owner	| What it contains	| Install tier |
|---|---|---|---|
| Surface | Launcher + local web UI + Agent Studio | Electron supervisor, local chat, model catalog, approval UI | Node (default) |
| Governance | Coordinator role | Identity, API keys + scopes, budgets/metering, append-only audit, tenant isolation | Coordinator |
| Control | Coordinator role | Node registry, heartbeat, model-aware routing, failover policy, replication planner | Coordinator |
| Data | Each Node | llama.cpp / RPC, MLX, vLLM, models, VRAM, local OpenAI-compatible API | Node (standalone) |
| Integration (optional) | MCP servers (out-of-process) | Odoo-Proxy for Odoo, and MCP for SAP, Salesforce, n8n | Enterprise / module |


---

## 3. Product tiers


| Tier | Product name | Install	Dependencies |
|---|---|---|---|
| Node | NETTRADES (the Node agent) | Signed .exe/.dmg/.deb/AppImage; winget/brew | None. SQLite + OS keychain. Bundled llama.cpp (CUDA/Metal/Vulkan). |
| Coordinator | NETTRADES AI Fabric (Coordinator role) | Runs on any Node; single binary or single container | OpenBao; SQLite for single-user, PostgreSQL for multi-user. No Odoo required. |
| Enterprise | NETTRADES AI Fabric (Enterprise) | Kubernetes / Argo / HA | odoo-proxy for Odoo (fast path); MCP for SAP/Salesforce/n8n. Both are first-class connectors. |


```mermaid
flowchart TB
  subgraph SURFACE["Surface"]
    LAUNCH["Launcher (Electron supervisor)"]
    UI["Local web UI (127.0.0.1)"]
    STUDIO["Agent Studio (Coordinator feature)"]
  end

  subgraph GOV["Governance (Coordinator role)"]
    ID["Identity (OIDC / local)"]
    KEYS["API keys + scopes"]
    BUDGET["Budgets / metering"]
    AUDIT["Append-only audit"]
    TENANT["Tenant isolation (RLS)"]
  end

  subgraph CTRL["Control (Coordinator role)"]
    REG["Node registry + heartbeat"]
    ROUTE["Model-aware router"]
    FAIL["Failover policy (six tiers)"]
    PLAN["Replication planner"]
  end

  subgraph DATA["Data (each Node, standalone)"]
    LLAMA["llama.cpp / RPC"]
    MLX["MLX (macOS)"]
    VLLM["vLLM / Dynamo (optional backend)"]
    MODELS["Models + VRAM"]
    API["OpenAI-compatible local API"]
  end

  subgraph INT["Integration"]
    ODOO["Odoo Proxy"]
    SAP["SAP MCP server"]
    SF["Salesforce MCP server"]
    N8N["n8n bridge"]
  end

  LAUNCH --> UI
  UI --> API
  API --> LLAMA
  API --> MLX
  API --> VLLM
  UI --> CTRL
  CTRL --> GOV
  CTRL -.-> INT
  GOV -.-> INT

  classDef node fill:#d4edda,stroke:#28a745,color:#155724
  classDef coord fill:#cce5ff,stroke:#004085,color:#004085
  classDef opt fill:#fff3cd,stroke:#ffc107,color:#856404
  class LAUNCH,UI,LLAMA,MLX,VLLM,MODELS,API node
  class ID,KEYS,BUDGET,AUDIT,TENANT,REG,ROUTE,FAIL,PLAN coord
  class ODOO,SAP,SF,N8N,STUDIO opt
```

### Compatibility with HUB / Coordinator / NODE (formerly Hub / Sub-Hub / Spoke)

| Existing topology	| New vocabulary	| What it maps to |
|---|---|---|
| Hub (nettrades.ai)	| Hub (unchanged)	| Cross-tenant services: federation registry, marketplace, cross-tenant checkpoint sync. Still one per platform. |
| Formerly Sub-Hub (one per client)	| Coordinator role	| Governance (identity, keys, budgets, audit, tenancy) + Control (registry, routing, failover). Runs on any Node. Still one per tenant/network. |
| Formerly Spoke (per computer)	| Node	| The machine running the NETTRADES Node agent. Still one per computer. |

The four-plane model (Surface / Governance / Control / Data) lives inside each Coordinator. The HUB is still the cross-tenant layer above it. The NODE is still the data plane below it. Nothing about the topology changes; the Coordinator does what the tier formerly called Sub-Hub did, but it now owns governance explicitly instead of borrowing it from Odoo.

The graceful-shutdown extension: the NODE sends a `draining: true` heartbeat to the Coordinator, not to Odoo and LangGraph separately. The file-based drain trigger (`drain.requested`/`drain.complete`) remains transport-agnostic; only the heartbeat endpoint changes when Odoo is removed from the control plane.

One caution: the Hub should still hold no tenant business data. The cross-tenant checkpoint sync remains the hard jurisdictional problem, and the Node/Coordinator split does not solve it — it only makes the tenant-side boundary cleaner.


### Add a Node/Coordinator sequence diagram

```mermaid
sequenceDiagram
    participant U as User
    participant N as Node agent
    participant C as Coordinator
    participant O as Odoo Proxy
    U->>N: Download + first run
    N->>N: Generate admin token (shown once)
    N->>N: Read secrets from OS keychain
    N->>N: Serve model locally (no Coordinator)
    U->>N: Join Fabric (code or mDNS)
    N->>C: Register (outbound HTTPS)
    C->>C: Governance: identity, key, budget
    C-->>N: Agent library + routing policy
    U->>N: Run agent "invoice-approver"
    N->>O: tool call (odoo://invoices.read)
    O-->>N: Result
    N->>C: Audit event (append-only)
    Note over C,O: Odoo is optional. If absent, the Node still works.
```

### Add the failover sequence with the Coordinator as owner

```mermaid
sequenceDiagram
    participant U as User
    participant C as Coordinator router
    participant N1 as Node (RPC worker)
    participant N2 as Node (Dynamo)
    U->>C: POST /v1/chat/completions
    C->>N1: request for the cluster's model
    N1--xN1: node dies
    C->>C: Tier 2 — same-model fallback
    C->>N2: retry on Dynamo
    alt N2 healthy
        N2-->>C: response
        C-->>U: 200
    else no same-model track
        C-->>U: 503 + Retry-After: 30 (Tier 6, fail loud)
    end
```


## 4. Odoo as an Odoo Proxy connector, not a plane

Odoo is one optional connector. It is not the identity provider, not the secrets store, not the scheduler, and not the system of record for platform entities. The Coordinator owns those. When Odoo 21 ships, the only change is the Odoo Proxy or the MCP container tag.


| Entity | Current home  | New home  |
|---|---|---|
| gpu.node, gpu.cluster | Odoo models | Coordinator DB (nodes, clusters) |
| expert.session | Odoo model | Coordinator DB (sessions with external_refs) |
| res.partner extensions | Odoo res.partner | Coordinator people entity; Odoo is one external_ref |
| Secrets | .env + ir.config_parameter | OS keychain (Node) / OpenBao (Coordinator) |
| NODE registration / heartbeat | Odoo and LangGraph | Coordinator only |

## 5. Diagram 3 — Supervisor graph (internal)

The LangGraph supervisor is a five-node graph. Every request traverses it in order (a medical or legal question that lacks something ends after `medical_screening`, with a question back to the person). The model and its engine are looked up first, so a request whose model nobody can serve now is told at once. Every later question to a model, by the graph or by an agent, goes through the [AI Router](ai-router.md) (`placement.ask()`), under the administrator's [rule](model-rules.md). This is the internal shape of the `LG` box in Diagram 1.

```mermaid
flowchart TB
    START(["Incoming request<br/>POST /invoke<br/>body: messages, config, thread_id"])

    BRIDGE["bridge_route<br/>hardware query + track selection"]
    CLASSIFY["classify<br/>intent detection"]
    SCREEN["medical_screening<br/>asks back before a medical/legal answer"]
    ROUTE["route<br/>dispatch to sub-agent"]
    POST["post_process<br/>record episode"]

    SUBS["Sub-agent dispatch (inside route)"]
    SUB_RECRUIT["recruitment_agent"]
    SUB_FREELANCE["freelance_agent"]
    SUB_LEAD["lead_gen_agent"]
    SUB_GPU["gpu_management_agent"]
    SUB_MKT["gpu_marketplace_agent"]
    SUB_VISION["vision_agent"]
    SUB_ACTION["action_agent"]
    SUB_ASK["ask_someone_agent"]
    SUB_GOOD["good_answer_agent"]
    SUB_LLM["Company LLM<br/>(default fallback)"]

    INVOKE(["Response returned to caller<br/>or ClusterRecovering → HTTP 503"])

    START --> BRIDGE
    BRIDGE -->|"track selected<br/>(dynamo | rpc | local | remote)"| CLASSIFY
    BRIDGE -.->|"ClusterRecovering<br/>if only the RPC cluster has<br/>the model, it is away, and<br/>no fallback is allowed"| INVOKE
    CLASSIFY -->|"image_base64 present"| SUB_VISION
    CLASSIFY --> SCREEN
    SCREEN -->|"screening_done=false<br/>(a question back)"| POST
    SCREEN -->|"screening_done=true"| ROUTE
    ROUTE -.->|"ClusterRecovering<br/>if the cluster breaks<br/>during the answer"| INVOKE
    ROUTE --> SUBS
    SUBS --> SUB_RECRUIT
    SUBS --> SUB_FREELANCE
    SUBS --> SUB_LEAD
    SUBS --> SUB_GPU
    SUBS --> SUB_MKT
    SUBS --> SUB_VISION
    SUBS --> SUB_ACTION
    SUBS --> SUB_ASK
    SUBS --> SUB_GOOD
    SUBS --> SUB_LLM
    ROUTE --> POST
    POST --> INVOKE

    classDef node fill:#cce5ff,stroke:#004085,color:#004085
    classDef sub fill:#e2e3e5,stroke:#6c757d,color:#383d41
    class CLASSIFY,SCREEN,BRIDGE,ROUTE,POST node
    class SUB_RECRUIT,SUB_FREELANCE,SUB_LEAD,SUB_GPU,SUB_MKT,SUB_VISION,SUB_ACTION,SUB_ASK,SUB_GOOD,SUB_LLM sub
```

Node responsibilities:

| Node | File | What it does |
|---|---|---|
| bridge_route | supervisor.py::bridge_route | Asks the AI Router which model answers, and where (`_select_inference_track`), and sets state["inference_track"], the name of that decision. Raises ClusterRecovering if Tier 6 fires. |
| classify | supervisor.py::classify | Extracts the last user message. Runs a keyword override table first, then asks the model. Produces state["intent"]. |
| medical_screening | supervisor.py::medical_screening | For medical/legal intents: asks the person for what the answer depends on. That question is the answer of the turn; the reply comes with the next one. Not after MAX_FOLLOWUP_ROUNDS=3 answers. |
| route | supervisor.py::route | Dispatches to the sub-agent named by state["intent"]. A general question goes to `placement.answer()`; the agents ask with `placement.ask()`. Both use the same model, rule and engines. |
| post_process | supervisor.py::post_process | Records the episode for the self-improving loop. Skips recording for remote-routed requests. |

The sub-agent dispatch is inside route, not a graph node. The sub-agents are separate compiled graphs; route calls await sub_agent.ainvoke(state). The dispatch order in supervisor.py::route has one documented quirk — the gpu_marketplace check must come before the gpu_management check, or marketplace requests get routed to the GPU manager. This is fixed in the current code (see the comment in route).

Where the fail-loud policy lives. `ClusterRecovering` comes from the AI Router (`placement.py`): only the RPC cluster has the model of the request, and it is away. bridge_route raises it before anything was asked, once the cluster's failover settings have nothing to offer; the later nodes pass it on when the cluster breaks during an answer. `/invoke`, `/runs` and `/threads/{id}/runs` catch it and return HTTP 503 with Retry-After: 30. Nothing else in the graph blocks, retries, or downgrades on failover. See [Failover hierarchy](FAILOVER-HIERARCHY.md).

## 6. Diagram 4 — Which model answers, and where

Every question to a model goes through the [AI Router](ai-router.md) (`placement.py`): the requests of the inference API, and those of the supervisor graph and its agents. It decides in this order. The deployment shapes behind it (one computer, a cluster, a data centre) are in [Who chooses the model](model-rules.md#who-chooses-the-model).

```mermaid
flowchart TB
    REQ(["A question to a model<br/>(it may name one, or auto)"])

    RULE{"The administrator's rule:<br/>may this model answer?"}
    REFUSED(["403: the rule doesn't allow it"])
    MODEL["The model: the one asked for,<br/>or the rule's, or the installation's<br/>default (the model of a started cluster)"]

    WHO{"Which engines have this model<br/>and may get this request?<br/>(mode, data class, enabled,<br/>pictures, length)"}
    ORDER["Their order: the last turn's engine,<br/>free NODEs, then the shortest<br/>expected time"]
    ANSWER(["The first one that answers.<br/>The next one if it fails<br/>before its first word"])

    AWAY{"Only the RPC cluster<br/>has it, and it is away?"}
    TIERS["Agents' graph: the cluster's<br/>failover settings (Diagram 5)"]
    WAIT(["503, Retry-After: 30"])
    NONE(["503 or 422 with the reason"])

    REQ --> RULE
    RULE -->|"no"| REFUSED
    RULE -->|"yes"| MODEL
    MODEL --> WHO
    WHO -->|"one or more"| ORDER
    ORDER --> ANSWER
    WHO -->|"none"| AWAY
    AWAY -->|"yes, /invoke and /runs"| TIERS
    AWAY -->|"yes, inference API"| WAIT
    AWAY -->|"no"| NONE

    classDef selected fill:#d4edda,stroke:#28a745,color:#155724
    classDef failover fill:#fff3cd,stroke:#ffc107,color:#856404
    classDef terminal fill:#f8d7da,stroke:#dc3545,color:#721c24
    class ANSWER selected
    class TIERS failover
    class REFUSED,WAIT,NONE terminal
```

* The model comes before the engine. An engine that has another model is never used instead, however idle it is.
* An RPC cluster runs one model, the administrator's choice ([RPC clusters](rpc-clusters.md)). That GPU workers are online isn't enough: without a cluster that has been started, nobody would answer.
* `auto` chooses among the models of the administrator's list that are loaded now. No engine loads another model for a request.

`inference_track` in the graph's state is the name of the decision for the event log and the screens: `rpc` (the RPC cluster), `dynamo` (Dynamo workers behind the Coordinator's own address, when `MODEL_SIZE_BYTES` fits in the memory of the healthy nodes with the role `dynamo_worker`) or `local` (the Coordinator's own engine, or a registered one).

Session affinity. It is per turn (ADR-045, decision 4). The next turn of a conversation prefers the engine that answered the last one, because that engine still holds the conversation in its memory. When it is busy, away or gone, another engine with the same model takes over. Each turn brings a state of its own, so `invoke_supervisor_with_retry` takes the engine's name over from the thread's last saved state.

## 7. Diagram 5 — Failover hierarchy (six tiers)

When only the RPC cluster has the model of a request and it can't answer (Diagram 4), the supervisor evaluates the cluster's failover settings in order. The operational mode and the administrator's rule for the models limit every one of them. The details are in [Failover hierarchy](FAILOVER-HIERARCHY.md).

```mermaid
flowchart TB
    FAIL(["Only the RPC cluster has the<br/>model, and it can't answer now"])
    T1["Tier 1, always: the scheduler starts<br/>the cluster again with every computer<br/>that is online (rpc_scheduler.py)"]

    T2{"Tier 2:<br/>allow_dynamo_fallback, Dynamo<br/>workers there, and the rule<br/>lets their model answer?"}
    T3{"Tier 3:<br/>allow_rpc_partial_fallback<br/>and ready within 20 s?"}
    T4{"Tier 4:<br/>allow_marketplace_fallback<br/>and Hybrid Mode or Cloud?"}
    T5{"Tier 5:<br/>allow_external_api_fallback<br/>and Cloud?"}
    T6["Tier 6: ClusterRecovering<br/>HTTP 503, Retry-After: 30"]

    DYN["track = dynamo"]
    RPCPART["track = rpc<br/>same model, fewer computers"]
    MKT["track = remote_marketplace<br/>(not connected yet)"]
    EXT["track = remote_external<br/>(not connected yet)"]

    FAIL -.->|"meanwhile"| T1
    FAIL --> T2
    T2 -->|"yes"| DYN
    T2 -->|"no"| T3
    T3 -->|"yes"| RPCPART
    T3 -->|"no"| T4
    T4 -->|"yes"| MKT
    T4 -->|"no"| T5
    T5 -->|"yes"| EXT
    T5 -->|"no"| T6

    classDef success fill:#d4edda,stroke:#28a745,color:#155724
    classDef terminal fill:#f8d7da,stroke:#dc3545,color:#721c24
    classDef check fill:#fff3cd,stroke:#ffc107,color:#856404
    class T1,DYN,RPCPART,MKT,EXT success
    class T6 terminal
    class T2,T3,T4,T5 check
```

The invariant. Tier 6 is terminal. `ClusterRecovering` propagates to the client and does not open the circuit breaker. If it did, a burst of RPC requests would trip the breaker and block all traffic (dynamo, local) for 30 seconds. This is intentional and must not be relaxed.

## 8. Diagram 6 — RPC pipeline topology (per-GPU layer assignment)

The RPC track uses pipeline parallelism. The model's layers are split into contiguous parts, and each part lives in the memory of exactly one worker. A machine with N GPUs contributes N workers, not one: this example has a machine with two cards and one with a single card.

```mermaid
flowchart LR
    REQ(["Chat request"])

    subgraph MASTER["llama-rpc-master (Coordinator, port 8082)"]
        ENGINE["llama-server<br/>--rpc 10.0.0.5:50052,10.0.0.5:50053,10.0.0.6:50052<br/>--tensor-split 11800,11800,23000"]
    end

    subgraph A["GPU worker 10.0.0.5"]
        R0["rpc-server :50052<br/>GPU 0, 12 GB<br/>layers 0-11"]
        R1["rpc-server :50053<br/>GPU 1, 12 GB<br/>layers 12-23"]
    end
    subgraph B["GPU worker 10.0.0.6"]
        R2["rpc-server :50052<br/>GPU 0, 24 GB<br/>layers 24-47"]
    end

    REQ --> ENGINE
    ENGINE --> R0
    ENGINE --> R1
    ENGINE --> R2

    classDef master fill:#cce5ff,stroke:#004085,color:#004085
    classDef worker fill:#d4edda,stroke:#28a745,color:#155724
    class ENGINE master
    class R0,R1,R2 worker
```

The layers are divided in proportion to the memory that is free on each worker just before the start. How the Coordinator gives its orders to the engine without access to Docker, why every part must be the same release of llama.cpp, and how to find a fault is in [RPC fabric](rpc-fabric.md); how to set up a cluster in [RPC clusters](rpc-clusters.md).

## 9. Diagram 7 — A NODE joins and stays known

NODEs and GPU workers use the same way: they join once with a one-time token, then send a signed heartbeat. Nothing of it goes through Odoo. The Python agent that registered there was removed with #322.

```mermaid
sequenceDiagram
    actor Admin as Administrator
    participant N as NODE or GPU worker<br/>(Go daemon)
    participant C as Coordinator<br/>(TLS, port 8443)
    participant DB as nettrades_infra

    Admin->>C: POST /nodes/enrolment-tokens
    C->>DB: hash of the token, role, expiry
    C-->>Admin: join token, shown once
    Admin->>N: join token
    N->>N: make an Ed25519 key pair
    N->>C: POST /nodes/enrol: token, public key
    C->>DB: the credential of this NODE
    C-->>N: its name, nd-…
    loop every 10 seconds
        N->>C: POST /nodes/heartbeat, signed
        C->>C: NodeHealthMonitor (in memory)
        C->>DB: the first one, every change, else once a minute
        C-->>N: operational mode and NODE policy
    end
```

- **Silent:** after 30 seconds without a heartbeat a computer counts as offline. The Coordinator looks every 10 seconds.
- **Stopping:** a GPU worker says so in a last heartbeat (`draining`), and keeps running for a moment for the work that is already on it.
- **Removed:** `POST /nodes/{node_key}/revoke`. From then on its heartbeats are refused.

[Joining a Coordinator](node-architecture.md#joining-a-coordinator-and-the-gpu-worker-role-181) has the details: the token, the certificate and the signature.

## 10. Diagram 8 — Data ownership (three databases, one Valkey)

Business data lives in the odoo database. Platform state lives in `nettrades_infra` and LangGraph execution state in `checkpoints`; both are shipped. Boxes marked [planned] or [to build] are Phase 3 work that does not exist yet.

```mermaid
flowchart TB
    subgraph ODOO_DB["db: odoo (postgres)"]
        direction TB
        O_BUS["Business entities<br/>res.users, res.company, res.partner<br/>nettrades.field, data.episode<br/>ft.dataset, ft.training.job"]
        O_GPU["GPU registry<br/>gpu.cluster, gpu.node<br/>gpu.registration.token<br/>gpu.sharing.schedule<br/>inference.model.policy"]
        O_LLM["LLM config<br/>nettrades.llm.company.config<br/>llm.provider (Apexive)"]
    end

    subgraph INFRA_DB["db: nettrades_infra [shipped]"]
        direction TB
        I_CLUSTER["nettrades_rpc_cluster<br/>topology snapshots"]
        I_NODE["nettrades_rpc_node<br/>worker membership"]
        I_SESSION["nettrades_session_binding<br/>thread ? track pinning"]
        I_FAIL["nettrades_failure_log<br/>failover audit"]
        I_SAGA["nettrades_saga_log<br/>[to build]"]
        I_IDEM["nettrades_idempotency_keys<br/>[to build]"]
    end

    subgraph CKPT_DB["db: checkpoints [shipped]"]
        C1["checkpoints"]
        C2["checkpoint_writes"]
        C3["checkpoint_blobs"]
    end

    subgraph VALKEY["Valkey :6379"]
        V1["Launcher sessions<br/>(24h TTL)"]
        V2["Operational mode<br/>red / yellow / green"]
        V3["Rate-limit counters"]
        V4["Idempotency hot cache [planned]"]
    end

    SUP["LangGraph supervisor"]
    PROXY["odoo-proxy :8090"]
    HEALTH["NodeHealthMonitor"]
    SCHED["RPCScheduler"]
    LAUNCH["Launcher"]

    SUP -->|"read business policy<br/>write episodes"| ODOO_DB
    SUP -->|"read/write thread state"| CKPT_DB
    SUP -.->|"read session pin<br/>[when split]"| I_SESSION

    HEALTH -->|"write heartbeats<br/>(currently: not written to DB)"| INFRA_DB
    SCHED -->|"read cluster config<br/>write topology snapshots<br/>(currently: writes to odoo)"| O_GPU
    SCHED -.->|"topology snapshots<br/>[when split]"| INFRA_DB

    PROXY -->|"JSON-RPC"| ODOO_DB
    PROXY -->|"sessions<br/>[partial]"| VALKEY

    LAUNCH -->|"HTTP"| PROXY
    LAUNCH -.->|"direct"| ODOO_DB

    classDef shipped fill:#d4edda,stroke:#28a745,color:#155724
    classDef planned fill:#fff3cd,stroke:#ffc107,color:#856404
    class ODOO_DB,VALKEY,INFRA_DB,CKPT_DB shipped
    class I_SAGA,I_IDEM,V4 planned
```

#### What exists today:

* **db: odoo** — business entities (res.users, res.company, res.partner), GPU registry (gpu.cluster, gpu.node), LLM config, and inference.model.policy. Reached only via `odoo-proxy` or MCP; `src/core/` never opens a direct connection.

* **db: nettrades_infra** — shipped: `nettrades_rpc_cluster`, `nettrades_rpc_node`, `nettrades_session_binding`, `nettrades_failure_log`. Not yet built: `nettrades_saga_log`, `nettrades_idempotency_keys` (Phase 3).

* **db: checkpoints** — shipped: `checkpoints`, `checkpoint_writes`, `checkpoint_blobs`. LangGraph's `PostgresSaver` writes here; retained on crash for resume.

* **Valkey** — Launcher sessions (auth.py, 24h TTL, BUG-002 fix). The operational mode is stored in `nettrades_infra` by the Coordinator (`src/core/operational_mode.py`, `GET`/`PUT /operational-mode`, #185).

The business-vs-execution split is what makes the ERP swappable: business state is in Odoo, platform and execution state are not.

#### Why the split matters. The "swap Odoo for Salesforce" story is not marketing. It is the design goal that determines which data lives where:

* Business entities must be in Odoo (or whatever ERP). They are per-tenant and ERP-specific.

* Operational telemetry (heartbeats, saga state, idempotency) must be independent of the ERP. It is the platform's own state.

* Execution state (LangGraph checkpoints) must be independent of the ERP. It is the agent's state, not the customer's.

If all three live in odoo, swapping the ERP is a migration. If they live in three databases, it is a connection-string change. The three-database split is the foundation of the multi-tenant story.

#### What is left, in order (STRATEGIC-ROADMAP.md Phase 1 and Phase 3):

* Done: `init-infra.sql` creates the `nettrades_infra` database, and the checkpointer uses the `checkpoints` database.

* Phase 1.1 (#23): hold async connection pools for `nettrades_infra` and `checkpoints` in `app.py`, so both survive the odoo container being stopped.

* Phase 1.2 (#24): `node_health.py` and `rpc_scheduler.py` write heartbeats and topology to `nettrades_infra` instead of Odoo.

* Phase 3 (#29, #30): runtime use of `nettrades_saga_log` and `nettrades_idempotency_keys` (their schema is already defined).

* Planned: a script that swaps the ERP during a demonstration and compares both runs ([FUTURE-STATE.md](FUTURE-STATE.md), D1).

## 10a. The expert loop (ADR-039)

The loop that sets NETTRADES apart:
1. an AI answer goes to an expert to review (or the question goes to a
   human);
2. the experts' corrections and answers become the organisation's own
   training and evaluation data;
3. its model improves, but only through an evaluation gate.

It runs on the **Coordinator**, in its own tables (applied by the
`infra-migrate` service, ADR-041), never in Odoo. Outside, paid experts come
through the **HUB** (stage D).

```mermaid
flowchart LR
    U[User] -->|asks| M[Model version<br/>acme-assistant@v3]
    M -->|answer| U
    U -->|rate / Ask an expert| R[Review queue<br/>Coordinator]
    R --> E1[Internal reviewer<br/>role: reviewer]
    R -.->|stage D, if data class allows| E2[Outside expert<br/>HUB marketplace]
    E1 -->|approve / correct / answer| I[(Reviewed items<br/>Coordinator DB)]
    E2 -->|answer returns| I
    I -->|redact, consent, deletions| D[Dataset build<br/>SFT examples + preference pairs]
    D --> T[LoRA fine-tune<br/>org GPUs, low priority]
    T --> G{Evaluation gate<br/>provenance and licence<br/>better on expert set<br/>no regression<br/>deployed precision}
    G -->|pass| P[New named version<br/>acme-assistant@v4<br/>staged promotion]
    G -->|fail| X[Blocked, reason recorded]
    P -->|rollback in one action| M
    I -.->|audit| A[(Audit log, ADR-038)]
    P -.->|lineage| A
```

| Stage | Component | Milestone |
|---|---|---|
| A. Review | Review queue, `reviewer` role (ADR-034), per-field reputation, Review API (ADR-032) | M3 |
| B. Learn | Dataset builder (redaction, consent, deletion); LoRA training jobs on the organisation's GPUs | M4 |
| C. Prove, then promote | Evaluation gate; named versions; staged promotion; rollback; lineage | M4 |
| D. Outside experts | HUB expert marketplace: vetting, contracts with a training licence, escrow (ADR-037) | M6 |

**Rules:**
- **Sovereign by default.** An organisation's loop data trains only its own
  models. Pooling across organisations is opt-in.
- **Models never change in place** (ADR-007): every fine-tune is a new named
  version.
- **What exists today:** the Odoo modules `nettrades_ask_someone`,
  `nettrades_good_answer`, `nettrades_self_improving` and
  `nettrades_data_collection`, and `self_improving_integration.py`. They are
  **frozen prototypes**; their data model is being ported.

## 11. Diagram 9 — Future federation (post-demo roadmap)

The future state is multi-tenant, federated, with a marketplace. This diagram shows the shape; nothing in it exists today.

```mermaid
flowchart TB
    subgraph HUB["HUB — nettrades.ai"]
        HO["Odoo :8069<br/>federation metadata only"]
        HG["LangGraph :8000<br/>cross-tenant ops"]
        HD["Dynamo + vLLM<br/>(H200 or successor)"]
        HF["Federation registry<br/>[planned]<br/>gossip + signed invites"]
        HPG[("odoo<br/>(metadata)")]
        HPGC[("checkpoints<br/>(central threads)")]
        HMKT["Marketplace<br/>[planned]<br/>bookings — settlement"]
    end

    subgraph SUBA["COORDINATOR A — University X"]
        AO["Odoo :8069<br/>tenant A"]
        AG["LangGraph :8000<br/>tenant A"]
        AR["RPC master<br/>(local office cluster)"]
        APGA[("odoo A")]
        APGC[("checkpoints A")]
        AINF[("nettrades_infra A")]
        ASPOKES["Local NODEs<br/>N servers / PCs"]
    end

    subgraph SUBB["COORDINATOR B — Research Lab Y"]
        BO["Odoo :8069<br/>tenant B"]
        BG["LangGraph :8000<br/>tenant B"]
        BD["Dynamo + vLLM<br/>(local GPU pool)"]
        BPGB[("odoo B")]
        BPGC[("checkpoints B")]
        BINF[("nettrades_infra B")]
    end

    subgraph SPOKES["NODEs (anywhere)"]
        S1["Windows workstation<br/>RTX 4090"]
        S2["Ubuntu server<br/>RTX 6000"]
        S3["Jetson Orin<br/>edge"]
    end

    HF -.->|"signed invite<br/>(mTLS + WG)"| AG
    HF -.->|"signed invite"| BG
    HPGC -.->|"cross-tenant<br/>checkpoint sync<br/>[planned]"| APGC
    HPGC -.->|"cross-tenant<br/>checkpoint sync<br/>[planned]"| BPGC

    AO <-.->|"marketplace listing<br/>replication"| BO
    AO <-.->|"policy compliance<br/>exchange"| HO

    AG -->|"tenant A traffic"| AR
    AR -->|"rpc://50052"| ASPOKES
    AG -->|"overflow (Tier 2)"| HD
    AG -->|"overflow (Tier 4)"| HMKT

    BG -->|"tenant B traffic"| BD
    BG -->|"overflow (Tier 4)"| HMKT

    HMKT -.->|"rents spare capacity"| ASPOKES

    S1 -.->|"registers with<br/>nearest Coordinator"| AG
    S2 -.->|"registers"| BG
    S3 -.->|"registers"| AG

    classDef shipped fill:#d4edda,stroke:#28a745,color:#155724
    classDef planned fill:#fff3cd,stroke:#ffc107,color:#856404
    classDef current fill:#cce5ff,stroke:#004085,color:#004085
    class AO,AG,BO,BG,AR,BD current
    class HF,HMKT planned
```

Design invariants that must hold in the future state:

* Data stays within the tenant by default. Cross-tenant traffic happens only through the marketplace (renting capacity) or through explicit, admin-configurable federation (signed invites).

* Every NODE belongs to exactly one Coordinator. A NODE can migrate (via registration token reissuance), but it never serves two Coordinators simultaneously.

* The hub does not hold tenant business data. Its Odoo holds federation metadata and marketplace settlement records, not tenant ORM rows.

* Federation is opt-in. A Coordinator that does not wish to federate must be fully functional on its own. This is already true; keep it that way.

### Secrets flow

```mermaid
flowchart LR
  subgraph NODE["Node"]
    KC["OS keychain<br/>(DPAPI / Keychain / Secret Service)"]
    NB["Node binary"]
  end
  subgraph COORD["Coordinator"]
    OB["OpenBao (MPL-2.0)"]
    GOV["Governance API"]
  end
  subgraph ENT["Enterprise"]
    HSM["External HSM / KMS"]
  end
  NB -->|read on start| KC
  NB -->|join Fabric| GOV
  GOV -->|fetch operator secret| OB
  OB -.->|optional| HSM
  NB -.->|never| DOTENV[".env"]
```


#### What does not exist yet:

* The federation registry (gossip or signed invites).

* Cross-tenant checkpoint sync (the hardest problem in the diagram).

* The marketplace (booking, settlement, policy enforcement).

* Multi-tenant Odoo (one Odoo serving many tenants with isolated data).

* The connector registry (Salesforce, SAP, Oracle adapters, all with [planned] status in FUTURE-STATE.md).

This diagram is the ceiling. Everything before it is the demo. Everything after it is the product. Do not attempt the federation work until the demo has passed and the database split (Phase 1 of the future state) has been applied.

## 12. The invariants that shape every diagram

These are non-negotiable. Every diagram in this document assumes them. If a diagram suggests a change to them, the diagram is wrong, not the invariant.

* Never silently downgrade to a smaller model. A request for the RPC cluster's model that finds the cluster unreachable either goes to another engine with the same model or a fallback that the administrator has allowed (Dynamo, the cluster with the computers that are left, marketplace), or fails loudly with HTTP 503. Local single-node llama.cpp is not a failover tier.

* Fail loudly, not quietly. ClusterRecovering propagates straight to the client and does not open the circuit breaker.

* Odoo is the single source of truth for *business* entities, only when the Odoo connector is enabled. `nettrades_infra` holds operational telemetry **and** platform entities (node, cluster, session, person, agent run) — those are not business entities and are owned by the Coordinator (ADR-002, ADR-020, ADR-028). `checkpoints` holds LangGraph execution state.

* Administrators control every fallback that could leak data. allow_external_api_fallback is False by default and opt-in per cluster and per model.

* Session affinity preserves KV cache locality. The next turn of a conversation prefers the engine that answered the last one. It may move to another engine with the same model, never to another model (ADR-045, decision 4).

* The administrator has the last word on the model. A [rule](model-rules.md) holds for every request, on every way in, and no preference, `auto` included, goes past it.

* Every externally facing endpoint requires authentication. No anonymous control-plane endpoints.

* No manual steps in the build. Every artifact the installer depends on is produced by a script that runs as part of the build.

Full text in README.md §Invariants and FAILOVER-HIERARCHY.md.

## 13. Ports, addresses, credentials

### LAN addresses

| Machine | Address | Assigned by |
|---|---|---|
| Router (ZYXEL EX5601-T0) | 192.168.1.1 | Static (factory) |
| Switch (ZYXEL XS1930) | 192.168.1.73 | DHCP |
| V100 server | 192.168.1.212 | DHCP |
| V100 iLO | 192.168.1.10 | Static (set this cycle; was 172.16.4.94 factory) |
| AMD mining rig | DHCP (check router) | DHCP |
| Windows dev PC | 192.168.1.217 | DHCP |
| Contabo | nettrades.ai (DNS) | External |

### V100 ports

| Service | Port | Notes |
|---|---|---|
| Odoo | 8069 | |
| LangGraph | 8000 | |
| odoo-proxy | 8090 |	The Launcher talks to this, not Odoo directly |
| llama.cpp | 8080 |	Single-node baseline (Claim 1) |
| vLLM | 8001 |	Override of vLLM's default 8000. Mandatory — 8000 is LangGraph. |
| RPC master | 8082 |	Internal network only. Runs an engine while an [RPC cluster](rpc-clusters.md) is started |
| Prometheus | 9090 |	 |
| Grafana | 3001 |	 |
| AI Chat UI | 3002 |	 |
| iLO | 443 |	On 192.168.1.10 |

### AMD rig ports

| Service | Port | Notes |
|---|---|---|
| rpc-server GPU 0 | 50052 | HIP_VISIBLE_DEVICES=0, HSA_OVERRIDE=10.3.0 |
| rpc-server GPU 1 | 50053 | Same |
| rpc-server GPU 2 | 50054 | |
| rpc-server GPU 3 | 50055 | |
| rpc-server GPU 4 | 50056 | |
| rpc-server GPU 5 | 50057 | |

### Credentials

| What | Where |
|---|---|
| V100 iLO | Administrator / password on the network setup tag on the front of the server |
| V100 Ubuntu | user account chosen at install (admin is typical) |
| V100 Odoo admin | ODOO_ADMIN_PASSWORD in deploy/docker/.env |
| V100 NETTRADES service user | NETTRADES_SERVICE_PASSWORD in .env |
| V100 LangGraph API key | LANGGRAPH_API_KEY in .env |
| V100 vLLM API key | DYNAMO_API_KEY in .env (printed by deploy-v100-vllm.sh) |
| V100 odoo-proxy API key | ODOO_API_KEY in .env (= PROXY_API_KEY) |
| AMD NODE registration token | One-time, printed by configure-hub-for-spokes.sh |

## 14. What is shipped, what is designed, what is planned

### Shipped (verified working on the current deployment)

| Item | Where | Verified by |
|---|---|---|
| Ubuntu Desktop 24.04 on V100 | 192.168.1.212 | `ip addr`, `nvidia-smi` (4Ã— V100) |
| iLO 4 | https://192.168.1.10 | Browsable, remote console operational |
| `src/core/odoo_proxy/auth.py` (with parameter list fix) | git log | `ast.parse` OK |
| `scripts/phase-scale.sh` (with `COMPOSE_ARGS` fix) | git log | `bash -n` OK |
| WSL Coordinator fully stopped | `docker ps -a` empty | — |
| OpenBao (Coordinator secrets, ADR-022) | `docker-compose.yaml`, `scripts/init-openbao.sh` | `verify-deployment.sh` |
| `db: nettrades_infra` (core tables, ADR-002) | `deploy/docker/migrations/nettrades_infra/` (applied by the `infra-migrate` service) | `verify-deployment.sh` Milestone 2 |
| `db: checkpoints` (ADR-003) | `app.py` checkpointer DSN | `verify-deployment.sh` Milestone 2 |
| `db: odoo` (business entities, GPU registry, LLM config) | Odoo container | `verify-deployment.sh` |

### Phase 3 tables (schema defined, runtime wiring pending)

| Item | Where | Status |
|---|---|---|
| `nettrades_saga_log` | `init-infra.sql` | Schema defined; no runtime writes yet |
| `nettrades_idempotency_keys` | `init-infra.sql` | Schema defined; no runtime reads/writes yet |
| `nettrades_tenants` / `nettrades_users` / `nettrades_api_keys` | Phase 3 (ADR-028) | Design decision accepted; implementation pending |

### Designed (code exists, integration tested on WSL, not on the demo hardware)

| Item | Where | Notes |
|---|---|---|
| Full Coordinator Docker stack | `scripts/nettrades-setup.sh sub-hub` | Has run on WSL; has not run on V100 |
| vLLM deployment | scripts/deploy-v100-vllm.sh | Has run on the Contabo V100 box (different hardware); has not run on this DL580 |
| AMD NODE installer | scripts/install-spoke.sh | Has run on the AMD rig once, but with an old binary name; the current RPC_BIN search will pick up ggml-rpc-server if rpc-server is missing |
| [RPC cluster](rpc-clusters.md) | llama-rpc-master + rpc-server | Has run with three GPU workers on a complete test installation, including computers that leave and come back; not on the demo hardware |
| [Failover hierarchy](FAILOVER-HIERARCHY.md) | supervisor.py::_instead_of_the_cluster | Tiers 1, 3 and 6 have run with real GPU workers on a complete test installation (`scripts/tests/failover/run-all.sh`). Tier 2 needs Dynamo workers; tiers 4 and 5 aren't connected yet |

### Planned (code does not exist, or exists as a model with no flow)

| Item | Planned in | Notes |
|---|---|---|
| Saga coordinator | odoo_proxy/main.py | No code |
| Idempotency keys | odoo_proxy/main.py | No code |
| Federation registry | FUTURE-STATE.md Phase 2 | No code |
| Marketplace booking | FUTURE-STATE.md Phase 2 | gpu.sharing.schedule model exists; no booking flow |
| External API adapters (OpenAI, Anthropic, Google) | ADR-045 | `allow_external_api_fallback` exists in the supervisor settings; the Odoo bridge route that carried it was removed (#259). Planned: keys in OpenBao on the Coordinator per NODE group, or on chosen computers where the administrator allows it; rules by workspace, NODE group, task and data class, set in the admin screens |
| Provider registry: Dynamo and other data-centre engines | ADR-045, #180, #250 | Built: `inference_providers.py` registers Dynamo, vLLM, SGLang and OpenAI-compatible endpoints behind a gateway that must check keys, and the [AI Router](ai-router.md) places requests on them by model, data class, measured speed and load, with failover (#250, #435), within the administrator's [rule for the models](model-rules.md) (#437). Still planned: keys per NODE group, quotas and budgets |
| Application keys and workspaces | ADR-044, #178, #179 | NODE application keys built (#178, `internal/appkeys`); Coordinator keys, workspaces and quotas not started (#179) |
| NODE fleet: discovery, pairing codes, fleet tokens, model cache | ADR-048 | Enrolment with single-use tokens is built (#167), and the organisation's model source is in review (#310); discovery, pairing codes, fleet tokens and the model cache are not |
| Host safety modes and settings | ADR-046, #173 to #175 | Always-on limits merged (#176); modes not built |
| Salesforce / SAP / Oracle connectors | ADR-043: Connector Gateway | The [gateway](connector-architecture.md) is built, with an adapter for Odoo. Others need an adapter each |
| Multi-tenant Odoo | — | Dropped: Odoo leaves the platform (ADR-043) |
| Expert loop stage A: review queue, `reviewer` role, Review API | ADR-039, roadmap M3 | Prototype in Odoo (`nettrades_ask_someone`, `nettrades_good_answer`); Coordinator version not started |
| Expert loop stages B–C: datasets, LoRA fine-tuning, evaluation gate, versioned promotion | ADR-039, roadmap M4 | Prototype in Odoo (`nettrades_self_improving`, `nettrades_data_collection`, `ft.*` models) with no evaluation gate |
| Expert marketplace on the HUB (stage D) | ADR-037, ADR-039, roadmap M6 | Prototype in Odoo with Stripe escrow; HUB not started |
| SOC 2 / ISO 27001 / GDPR certifications | FUTURE-STATE.md Phase 5 | Not started |

## 15. Demo wording — what to say and what not to say

The four claims (§4) are what the demo proves. Everything else is supporting evidence or context.

### Say

* "This is the baseline. One machine, CPU only. It works today." (Claim 1)

* "The model is being served across six GPUs in a pipeline. Watch the worker GPUs." (Claim 2, with rocm-smi --showuse running)

* "The data-centre tier. The full model, entirely in VRAM, tensor-parallel across four NVLink-connected GPUs." (Claim 3)

* "When a NODE fails, the platform evaluates the failover hierarchy. It starts the same model again on the computers that are left, routes to the data-centre tier, or fails loudly with HTTP 503. It never silently downgrades to a smaller model." (Claim 4, with the code visible)

* "Tiers 1, 3 and 6 of the failover hierarchy have run with real GPU workers. The script that shows it is `scripts/tests/failover/run-all.sh`."

### Do not say

* "All six tiers work." Tiers 4 and 5 aren't connected yet, and tier 2 needs Dynamo workers.

* "The marketplace is up." It is not built. Say "documented as future work."

* "Federation is supported." It is not built. Say "documented as future work."

* "We have multi-tenancy." The demo is single-tenant. Say "single-tenant for this demo; multi-tenant is the next phase."

* "The platform scales to thousands of nodes." The demo has six GPUs on one NODE. Say "the architecture supports it; the demo is a two-machine proof of concept."

* Any specific dollar figure for the company's valuation. Those are internal.

### What to show on the screen

* The Launcher's Dashboard — shows the active track (`dynamo` or `local`, depending on which claim was just run) and the node count.

* The Launcher's Routing tab — shows the routing event ring buffer. After Claim 4, it will show `preflight_fail` then `failover_tier2` or `failover_tier6`. This is the live proof that the failover hierarchy fired.

* `rocm-smi --showuse` on the AMD rig — shows all six GPUs at >0% during Claim 2.

* `docker compose ps` on the V100 — shows 15 containers, all Up.

* `/nodes` curl output — shows the AMD rig's six GPUs with `vram_total_mb=73728` and six `host:port` strings.

## 16. Working with this document

* Read the sections that your issue touches. Do not read the whole codebase before acting.

* Do not decide architecture while you work on an issue. A new decision is a proposal for an ADR, and the maintainer accepts it.

* When a diagram is now wrong, correct it in the same pull request as the code it describes. If only a part of a page is still right, say so in a status note at its top.

* When in doubt, ask in the issue. Do not guess.


## Updated flowchart TB — current code plus future enhancements

```mermaid
flowchart TB
    %% ========================================================================
    %% HUB — cross-tenant services. One per platform.
    %% These are the components a tenant does NOT run. They are shared
    %% infrastructure provided by the platform operator (nettrades.ai).
    %% ========================================================================
    subgraph HUB["HUB — nettrades.ai — cross-tenant shared services"]
        direction LR
        FEDREG["Federation registry [planned]<br/>gossip discovery — signed invites<br/>(mTLS + WireGuard)"]
        MKT["Marketplace [planned]<br/>listing — booking — settlement<br/>(credits — fiat — token)"]
        XCKPT[("Cross-tenant checkpoint sync [planned]<br/>thread recovery across Coordinators")]
        HBRAIN["Hub inference pool [planned]<br/>Dynamo + vLLM (H200 target)<br/>(Contabo llama.cpp :8080 today)"]
        HWATCH["Federation health watchdog [planned]<br/>cross-tenant node inventory"]
        COMPLY["Compliance [planned Phase 5]<br/>SOC2 — ISO27001 — GDPR — QFC"]
    end

    %% ========================================================================
    %% COORDINATOR — one instance per tenant, — N.
    %% Every Coordinator is self-contained. It functions without the hub.
    %% The — N annotation is the multi-tenant story: this box repeats.
    %% ========================================================================
    subgraph SUB["COORDINATOR — one per tenant — × N"]

        %% -------------------------------------------------------------------
        %% LAYER 4 — User interfaces (entry points)
        %% -------------------------------------------------------------------
        subgraph L4["L4 — User Interfaces — entry points"]
            LAUNCH["NETTRADES Launcher<br/>Electron — installer/"]
            ODOOUI["Odoo Web UI<br/>:8069"]
            CHAT["AI Chat UI<br/>FastAPI :3002<br/>nettrades-ui"]
            REDIR["Redirector<br/>nginx :80 ? 443"]
            FEDUI["Federation Dashboard [planned]"]
        end

        %% -------------------------------------------------------------------
        %% LAYER 3 — Orchestration and gateway
        %% -------------------------------------------------------------------
        subgraph L3["L3 — Orchestration & Enterprise Gateway"]
            direction TB

            subgraph SUP["Supervisor (src/core/)"]
                GRAPH["LangGraph :8000<br/>app.py<br/>bridge → classify → screen → route → post"]
                HM["NodeHealthMonitor<br/>node_health.py<br/>push + pull probes<br/>/nodes — /nodes/heartbeat"]
                ROUTER["AI Router: placement.py<br/>model rule, engines, order<br/>failover T1–T6 in supervisor.py"]
                HWDET["HealthMonitor / manifest<br/>from gpu.node + hub-manifest.json"]
                EVENTS["RoutingEvent ring buffer<br/>200-entry deque — _pin_recorded guard<br/>/routing/events"]
                SCHED["RPCScheduler<br/>rpc_scheduler.py"]
                LLMFAC["LLMFactory<br/>tools/llm_factory.py"]
                SI["SelfImprovingService<br/>self_improving_integration.py"]
            end

            subgraph GATE["Enterprise Gateway (odoo-proxy :8090)"]
                PROXY["odoo-proxy<br/>main.py<br/>JSON-RPC + JSON-2 API"]
                WHITELIST["Model whitelist<br/>BUG-001 fix<br/>res.users blocked"]
                AUTHSVC["Auth<br/>auth.py<br/>Valkey sessions — HAS_REDIS fallback<br/>(2026-10-20 fix)"]
                CONN["Connector Registry<br/>[partial — Odoo only]<br/>src/connectors/"]
                SAGA["Saga Coordinator [planned Phase 1]"]
                IDEM["Idempotency Keys [planned Phase 1]"]
            end
        end

        %% -------------------------------------------------------------------
        %% LAYER 2 — Business systems
        %% -------------------------------------------------------------------
        subgraph L2["L2 — Business Systems (per tenant)"]
            ODOO["Odoo CE 19 (current)<br/>? CE 20 (target)<br/>7 nettrades_* modules by default<br/>(5 parked on request, ADR-039)<br/>+ llm_openai (Apexive)"]
            POLICY["inference.model.policy<br/>per-model failover overrides"]
            CLUSTERCFG["gpu.cluster — gpu.node<br/>trust_mode — failover toggles<br/>registration tokens"]
            ADAPT["Salesforce — SAP — Oracle<br/>MCP adapters [planned Phase 3]"]
        end

        %% -------------------------------------------------------------------
        %% LAYER 2 — Storage
        %% -------------------------------------------------------------------
        subgraph STORE["L2 — Storage"]
            PGO[("postgres :5432<br/>db: odoo<br/>ORM — policy — clusters")]
            PGI[("postgres :5432<br/>db: nettrades_infra [Phase 1]<br/>heartbeats — saga — idem")]
            PGC[("postgres :5432<br/>db: checkpoints [Phase 1]<br/>LangGraph state (currently in odoo)")]
            VK[("Valkey :6379<br/>sessions — modes — rate limits")]
        end

        %% -------------------------------------------------------------------
        %% LAYER 1 — Inference fabric
        %% -------------------------------------------------------------------
        subgraph L1["L1 — Inference Fabric"]
            DYN["Dynamo track<br/>vLLM :8001/v1<br/>V100 NVLink — TP=4<br/>--dtype half — --enforce-eager<br/>(H200 target upgrade)"]
            RPCM["llama-rpc-master :8082<br/>pipeline parallel — --rpc"]
            RPCW["RPC NODEs — N GPUs<br/>NODE daemon<br/>rpc-server :50052..N"]
            LCPP["llama-cpp :8080<br/>single node — CPU or 1 GPU<br/>(baseline)"]
            VENDORS["Mixed vendor RPC (shipped)<br/>NVIDIA CUDA — AMD ROCm gfx1031<br/>+ HSA_OVERRIDE=10.3.0<br/>Intel SYCL (shipped)<br/>Apple Metal [planned]"]
            MKTGPU["Rented GPU [planned Phase 2]<br/>(marketplace tier)"]
            EXTAPI["External API client [planned Phase 3]<br/>OpenAI — Anthropic<br/>(opt-in only)"]
        end
    end

    %% ========================================================================
    %% CROSS-CUTTING — applies to every Coordinator
    %% ========================================================================
    subgraph XC["Cross-cutting"]
        WG["WireGuard<br/>admin :51821 — internal :51820<br/>(code present; not in demo)"]
        OBS["Observability<br/>Prometheus :9090 — Grafana :3001<br/>Loki — Tempo [planned via Grove]"]
        TLS["TLS<br/>Traefik + Let's Encrypt"]
        SECRETS["Secrets<br/>.env + API keys + registration tokens"]
        DOCKER["Docker daemon<br/>(compose project 'docker')"]
    end

    %% ========================================================================
    %% EDGES — hub to Coordinator
    %% ========================================================================
    FEDREG -.->|"signed invite"| FEDUI
    MKT -.->|"rent spare capacity"| MKTGPU
    MKT -.->|"settlement"| ODOO
    XCKPT -.->|"cross-tenant<br/>thread recovery"| PGC
    HBRAIN -.->|"track: remote<br/>(opt-in)"| GRAPH
    HWATCH -.->|"federation health"| HM
    COMPLY -.->|"audit + evidence<br/>(ODK/OCR + data residency)"| ODOO

    %% ========================================================================
    %% EDGES — L4 to L3 (entry points ? orchestration)
    %% ========================================================================
    LAUNCH -.->|"IPC ? docker compose"| DOCKER
    LAUNCH -->|"HTTP /rpc-clusters<br/>/nodes /routing"| GRAPH
    LAUNCH -->|"HTTP /auth /mode"| AUTHSVC
    ODOOUI -->|"HTTP"| ODOO
    CHAT -->|"POST /invoke"| GRAPH
    CHAT -.->|"direct fallback"| LCPP
    REDIR --> ODOOUI
    REDIR --> CHAT
    FEDUI --> FEDREG

    %% ========================================================================
    %% EDGES — L3 internal
    %% ========================================================================
    GRAPH --> HM
    GRAPH --> ROUTER
    ROUTER --> LLMFAC
    GRAPH --> SI
    ROUTER --> HWDET
    ROUTER --> EVENTS
    ROUTER --> SCHED
    SCHED -.->|"orders in rpc.env"| RPCM
    SCHED -.->|"_on_rpc_node_failure<br/>callback"| HM

    %% ========================================================================
    %% EDGES — L3 to L2 (all via the gateway)
    %% ========================================================================
    GRAPH -->|"tool calls<br/>(JSON-RPC)"| PROXY
    SCHED -->|"read/write<br/>cluster state"| PGI
    SI -->|"record episode"| PROXY
    HM -.->|"heartbeats [planned Phase 1]"| PGI
    PROXY --> WHITELIST
    PROXY --> AUTHSVC
    PROXY --> CONN
    PROXY --> SAGA
    PROXY --> IDEM
    CONN -->|"JSON-RPC"| ODOO
    CONN -.-> ADAPT

    %% ========================================================================
    %% EDGES — L2 to storage
    %% ========================================================================
    ODOO --> PGO
    POLICY --> PGO
    CLUSTERCFG --> PGO
    SAGA --> PGI
    IDEM --> PGI
    GRAPH -->|"checkpoints<br/>(in odoo today)"| PGC
    AUTHSVC --> VK

    %% ========================================================================
    %% EDGES — L3 to L1 (four tracks; session affinity preserves choice)
    %% ========================================================================
    GRAPH -->|"track: dynamo<br/>(session affinity)"| DYN
    GRAPH -->|"track: rpc<br/>(office pipeline)"| RPCM
    GRAPH -->|"track: local<br/>(single node)"| LCPP
    GRAPH -->|"track: remote_marketplace<br/>(Tier 4)"| MKTGPU
    GRAPH -->|"track: remote_external<br/>(Tier 5)"| EXTAPI

    %% ========================================================================
    %% EDGES — L1 internal (RPC topology + vendor support)
    %% ========================================================================
    RPCM -->|"rpc://50052..5005N"| RPCW
    RPCW --> VENDORS

    %% ========================================================================
    %% EDGES — NODE to hub (three endpoints, three purposes)
    %% ========================================================================
    RPCW -.->|"POST /api/v1/gpu/register<br/>(token auth)"| ODOO
    RPCW -.->|"POST /api/v1/gpu/heartbeat<br/>(durable)"| ODOO
    RPCW -.->|"POST /nodes/heartbeat<br/>(real-time)"| HM

    %% ========================================================================
    %% EDGES — cross-cutting
    %% ========================================================================
    WG -.->|"mesh"| SUB
    OBS -.->|scrape| GRAPH
    OBS -.->|scrape| ODOO
    OBS -.->|scrape| PGI
    TLS -.->|"certs"| REDIR
    SECRETS -.->|"injected"| PROXY
    SECRETS -.->|"injected"| GRAPH
    DOCKER -.->|"runs"| SUB

    %% ========================================================================
    %% STYLING
    %% ========================================================================
    classDef shipped fill:#d4edda,stroke:#28a745,color:#155724
    classDef partial fill:#fff3cd,stroke:#ffc107,color:#856404
    classDef planned fill:#f8d7da,stroke:#dc3545,color:#721c24
    classDef store fill:#cce5ff,stroke:#004085,color:#004085

    class LAUNCH,ODOOUI,CHAT,REDIR shipped
    class FEDUI,FEDREG,MKT,XCKPT,HBRAIN,HWATCH,COMPLY,SAGA,IDEM,ADAPT,MKTGPU,EXTAPI planned
    class CONN partial
    class GRAPH,HM,ROUTER,HWDET,EVENTS,SCHED,LLMFAC,SI shipped
    class PROXY,WHITELIST,AUTHSVC shipped
    class ODOO,POLICY,CLUSTERCFG,DYN,RPCM,RPCW,LCPP,VENDORS shipped
    class PGO,VK shipped
    class PGI,PGC store
    class WG,OBS,TLS,SECRETS,DOCKER shipped

```

The diagram is designed to be understood in five reads:

* Top band ? entry points. The Launcher, the Odoo web UI, and the AI Chat UI are what a user sees. Everything below exists to serve them.

* Second band ? governance. The supervisor graph, the health monitor, the track router, and the scheduler are the platform's decision-making core. The gateway enforces the model whitelist so business data can never be read by a tool call that isn't supposed to.

* Third band ? business. Odoo holds the tenant's data. gpu.cluster and inference.model.policy hold the failover configuration. Splitting db: nettrades_infra out (planned) makes the ERP swappable.

* Fourth band ? inference. Four tracks, all served from this Coordinator's own hardware or from the NODE fabric: dynamo (vLLM), rpc (the pipeline across N NODEs), local (single-node fallback), remote_marketplace / remote_external (opt-in). Failover is enforced at the router; local single-node is never a failover tier.

* Bottom band ? NODEs. Every contributing machine runs rpc-server (one per GPU) and a lightweight heartbeat agent. The six AMD GPUs on the demo rig contribute to the pipeline via six processes on ports 50052–50057, each pinned with HIP_VISIBLE_DEVICES and given the correct HSA_OVERRIDE_GFX_VERSION.

The band above the middle (HUB) is what the platform operator runs once for all tenants. The band below (COORDINATOR) is what each tenant runs. The bottom band (NODEs) is what each tenant's network contributes. The hub holds no tenant business data; the Coordinator holds no cross-tenant state; the NODEs hold no governance state.

Every component is colour-coded: green shipped, yellow partial, red planned. When a red box turns green, the roadmap phase that produced it is complete. When all six hub boxes are green, the platform has reached the final state described in FUTURE-STATE.md



**Design question behind the section below.** NODEs announce themselves while they run, and the Coordinator picks them up. If a machine is switched off during token generation, the tokens in flight are lost and the user has to ask again; the checkpoints do not cover that case. Windows already holds a shutdown while it installs updates. The NODE could do the same: detect that its machine is being switched off, tell the Coordinator, and hold the shutdown for up to a minute while the Coordinator moves the work to other machines, so that failover does not break a generation in the middle. The section below is that design.


# Architecture diagram — complete explanation and graceful shutdown extension

This document has three parts:

* What the diagram means, band by band, so a fresh context window can read it without the surrounding conversation.

* What has to change to reach the final state, phase by phase, with the specific file and the specific gap.

* The graceful shutdown extension — research into how Windows and Ubuntu handle shutdown, what the existing NETTRADES code already does, and what would need to be added so that a machine powering off mid-generation does not lose tokens.

## Part 1 — Reading the diagram

The diagram is a single-tenant slice of the final platform. The — N annotations on the Coordinator and the NODE band are not decoration: every box marked — N is repeated once per tenant or once per machine. The hub is the only band that is not repeated. That is the entire multi-tenant story in one picture.

### The four bands, top to bottom

#### Band 1 — HUB. Six shared services. This is what the platform operator (nettrades.ai) runs once, for all tenants. None of it exists in the current codebase. It is the destination, not the starting point. The six services:

| Service | Purpose | Phase  |
|---|---|---|
| Federation registry | Decides which Coordinators trust each other, issues signed invites | Phase 5 (federation) |
| Marketplace | Listing, booking, settlement | Phase 6 (marketplace) |
| Cross-tenant checkpoint sync | Thread recovery when a conversation moves between Coordinators | Phase 5 (the hardest problem) |
| Hub inference pool | The H200 dynamo pool that any Coordinator can overflow to | Phase 3+ (currently Contabo llama.cpp is the stand-in) |
| Federation health watchdog | Cross-tenant node inventory and alerting | Phase 5 |
| Compliance | SOC 2, ISO 27001, GDPR, QFC alignment | Phase 7 (deferred) |

The hub holds no tenant business data. It holds federation metadata, marketplace settlement records, and (once built) cross-tenant checkpoint state. The last of those is the reason the problem is hard: the hub is holding a copy of a tenant's conversation, which is a jurisdictional question as much as a technical one.

#### Band 2 — COORDINATOR. Four layers, entry points at the top. This is what a client runs inside their own network. The layers are stacked vertically because that is the direction of dependency:

* L4 — entry points. The Launcher (desktop app), Odoo Web UI, AI Chat UI, Redirector, and the Federation Dashboard [planned]. A user arriving at the system starts here.

* L3 — orchestration and gateway. The supervisor graph (bridge → classify → screen → route → post), the health monitor, the track router, the scheduler, and the odoo-proxy gateway. The gateway is the only path from L3 to L2 — no supervisor component reads business data except through it, which is where the model whitelist is enforced.

* L2 — business systems and storage. Odoo holds business entities; gpu.cluster, gpu.node, and inference.model.policy hold the failover configuration. db: odoo is the current single database. db: nettrades_infra and db: checkpoints are the planned splits.

* L1 — inference fabric on the Coordinator. Four tracks the Coordinator can serve from its own hardware: dynamo (vLLM on :8001), rpc (the RPC master on :8082, which connects to the NODEs), local (llama.cpp on :8080), and the external API client [planned].

#### Band 3 — NODEs. Every machine that contributes compute. Each GPU worker runs the NODE daemon (enrolment and heartbeat), which starts one rpc-server per GPU. No Odoo, no LangGraph, no database. The NODEs are the only band that does work rather than governing it.

The vendor sub-bands are not cosmetic. Each vendor's cards are chosen in a different way:

| Vendor | Env var | Override | Status |
|---|---|---|---|
| NVIDIA | CUDA_VISIBLE_DEVICES | none | shipped |
| AMD | HIP_VISIBLE_DEVICES | HSA_OVERRIDE_GFX_VERSION (10.3.0 for gfx1031, 11.0.0 for RDNA3) | shipped |
| Intel | ONEAPI_DEVICE_SELECTOR=level_zero:N | none | shipped (not yet exercised) |
| CPU | none | none | shipped |
| Apple | none (Metal) | none | [planned] — detection exists, installer has no -DGGML_METAL=ON path |
| Marketplace rented | same as vendor | same as vendor | [planned] |

#### Band 4 — Cross-cutting. Five components that apply to every band. WireGuard (present in code, not in the demo), Prometheus/Grafana (running today), Traefik and Let's Encrypt (running today), .env + API keys (the substrate), and the Docker daemon (everything runs in containers).

The edges that matter

Only three edges cross a band boundary. Everything else is inside a band.

HUB ? SUB (dashed, all [planned]): federation invite, marketplace booking and settlement, remote-track fallback, cross-tenant thread recovery, federation health. Each dashed edge corresponds to one of the six hub services. When all six are solid, the hub is built.

Coordinator → NODE: the RPC master's --rpc connections to the NODE workers, on ports 50052..N. One line per vendor for clarity; in reality there are six connections to the six AMD GPUs on the demo rig.

NODE → Coordinator (consolidated dashed): the register + heartbeat path. Three endpoints, three purposes:

| Endpoint | Purpose | Durability |
|---|---|---|
| POST /api/v1/gpu/register | Creates the gpu.node record; called once at agent start | durable |
| POST /api/v1/gpu/heartbeat (Odoo) | Updates last_seen, gpu_utilisation_pct, status | durable |
| POST /nodes/heartbeat (LangGraph) | Updates the in-memory NodeHealth that the supervisor reads | real-time only |

The three-endpoint split is the reason a NODE can appear "registered" in Odoo but "unhealthy" in LangGraph, or vice versa. Both signals must agree for the supervisor to route to the NODE.
What is shipped vs. planned

The colour coding is load-bearing:

* Green (shipped): the code exists, the deployment scripts exist, and at least the component has been observed to work. Not every green box has been exercised end to end; [Capabilities and use cases](capabilities-and-use-cases.md) says what works today.

* Yellow (partial): the code exists but is incomplete. The Connector Registry is the only yellow box: AbstractConnector and OdooConnector are real, salesforce.py and sap.py are stubs.

* Red (planned): no code, or code exists as a model with no flow. The [roadmap](STRATEGIC-ROADMAP.md) says when each is due.

The single most important reading rule: a red box turning green is the definition of progress. When all six hub boxes are green, the platform has reached the final state. When the red boxes inside the Coordinator turn green, the tenant-side platform is complete. When the [planned] NODE boxes turn green, the fabric is complete.

## Part 2 — What has to change to complete the solution

The [Strategic roadmap](STRATEGIC-ROADMAP.md) has the milestones, in the order they build on each other, each with its exit criteria. The [Odoo exit plan](odoo-exit-plan.md) has the steps by which the platform's core leaves Odoo.

## Part 3 — Graceful shutdown

A GPU worker that stops tells the Coordinator first, gets no new work, and has 30 seconds to finish what it has begun. [Installing a GPU worker](gpu-worker.md#stopping-a-worker) describes it. An answer that isn't finished by then is lost, because llama.cpp can't move a running answer to another computer.
