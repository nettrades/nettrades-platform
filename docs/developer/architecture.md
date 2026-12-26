## `docs/developer/architecture.md`

# NETTRADES Architecture —  Authoritative Reference

**Status:** This is the canonical architecture document. It supersedes `ARCHITECTURE-AND-PLAN.md` and any `architecture.txt` / `Target Architecture.txt` files in the repository.

**Last updated:** 2026-12-17 (section 0; the rest as of 2026-12-05)

**Audience:** A fresh LLM session or human developer who needs to know, in one document, what the system is meant to look like, what it currently looks like, and what the next milestone is.

---

## 0. Changes since 2026-12-05

The diagrams below describe the system as it was on 2026-12-05. Since then:

- **Names** (ADR-031): "hub" or "Sub Hub" is now the **Coordinator**, and "spoke" is now the **NODE**. A GPU worker is a NODE role. File and service names such as `spoke-agent.py`, `hub-manifest.json` and `nettrades-spoke` keep their old names until they are renamed in their own pull requests.
- **Merged:**
  - NODE enrolment with per-NODE credentials on the Coordinator (#167), replacing the shared registration token for new code;
  - the GPU worker's `rpc-server` under its own account, with llama.cpp built from a pinned release (#163);
  - NODE engine safety limits that are always on: GPU memory reserve through `--fit`, low priority, a memory cap (#176).
- **Proposed decisions** (`DECISIONS.md`, waiting for the maintainer; the reasoning is in `architecture-review-2026-12.md` and `use-case-large-organisation.md`, PR #177):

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

Read this document **first**, then the current handoff. Then the specific file named for the work item you are tackling. Do not read the whole codebase before acting.

**Reading order in every session:**

1. **This document** — the target shape, the current shape, and what the diagrams mean.
2. **`HANDOFF-YYYY-MM-DD.md`** at the repository root — the most recent session's summary, current state, and specific next actions.
3. **`docs/developer/CURRENT-STATE.md`** — the honest inventory of what exists today.
4. **`docs/developer/TRANSITIONS.md`** — the checklist for the current transition (T1 = Current?Demo).
5. **`docs/developer/FAILOVER-HIERARCHY.md`** — the detailed semantics of the six failover tiers, when you are touching `supervisor.py`, `rpc_scheduler.py`, or `node_health.py`.
6. **`docs/developer/ROLES.md`** — the deployment roles and their installers, when you are deploying a machine.
7. **`docs/developer/FUTURE-STATE.md`** — the roadmap beyond the demo, when you have completed the demo and are starting the next phase.
8. **`docs/developer/STRATEGIC-ROADMAP.md`**
9. **`README-AGENT.md`**

**Do not read the whole codebase before acting.** The documents above name the specific files for each work item.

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

## 9. Diagram 7 — NODE registration and heartbeat paths

> **Being replaced.** This section shows the old `spoke-agent.py` registration. New NODEs enrol with a single-use token and a per-NODE key pair, and sign their heartbeats (ADR-034 decision 9, #167). ADR-047 and ADR-048 move the GPU worker into the NODE daemon, and add discovery, pairing codes and fleet tokens.

A NODE talks to three different endpoints with three different purposes. Confusing them is a common source of "the NODE registered but the platform doesn't see it" bugs.

```mermaid
flowchart TB
    subgraph AMD["AMD rig (spoke-agent.py)"]
        DETECT["Detect GPUs<br/>(sysfs, rocminfo, lspci)"]
        REGISTER["register()<br/>(once, on start)"]
        HB["heartbeat()<br/>(every 10s)"]
        LOOP["run_heartbeat_loop()<br/>(rediscovery on failure)"]
    end

    subgraph V100["V100 (Coordinator)"]
        ODOO_REG["Odoo :8069<br/>POST /api/v1/gpu/register"]
        ODOO_HB["Odoo :8069<br/>POST /api/v1/gpu/heartbeat"]
        LG_HB["LangGraph :8000<br/>POST /nodes/heartbeat"]
        HEALTH["NodeHealthMonitor<br/>(in-memory)"]
        PG[("gpu.node<br/>(durable record)")]
    end

    subgraph MDNS["mDNS (avahi)"]
        AVAHI["_nettrades._tcp<br/>(hub advertises)"]
    end

    DETECT --> REGISTER
    REGISTER -->|"Bearer token<br/>(from install-spoke)"| ODOO_REG
    ODOO_REG -->|"create gpu.node<br/>return node_id + cluster_id"| PG

    LOOP --> HB
    HB -->|"node_id + telemetry<br/>Bearer token"| ODOO_HB
    HB -->|"node_id + vram + gpu_count<br/>+ rpc_backends + model_cached"| LG_HB

    ODOO_HB -->|"update last_seen<br/>gpu_utilisation_pct<br/>status"| PG
    LG_HB -->|"record_heartbeat()"| HEALTH

    HEALTH -->|"supervisor reads<br/>_get_available_hardware()"| HEALTH

    LOOP -.->|"3 consecutive failures:<br/>discover_hub_via_mdns()"| AVAHI
    AVAHI -.->|"return hub IP"| LOOP

    classDef spoke fill:#d4edda,stroke:#28a745,color:#155724
    classDef hub fill:#cce5ff,stroke:#004085,color:#004085
    class DETECT,REGISTER,HB,LOOP spoke
    class ODOO_REG,ODOO_HB,LG_HB,HEALTH hub
```

The three paths:

| Path | Endpoint | Purpose |
|---|---|---|---|
| Register | `POST http://<hub>:8069/api/v1/gpu/register` | Creates a `gpu.node` record. Called once at agent start. Returns `node_id` (used by all subsequent heartbeats) and `cluster_id`. | If the token is expired, register returns 401 and the agent exits. |
| Odoo heartbeat | `POST http://<hub>:8069/api/v1/gpu/heartbeat` | Updates `gpu.node.last_seen`, `gpu_utilisation_pct`, `status`. The durable record. | If it fails, the node stays `state=active` in Odoo but its `last_seen` gets stale. _cron_health_watchdog will eventually mark it offline. |
| LangGraph heartbeat | `POST http://<hub>:8000/nodes/heartbeat` | Updates the in-memory `NodeHealth` in `NodeHealthMonitor`. The real-time signal the supervisor reads. | If it fails, the health monitor's pull probe (TCP to rpc_backends) is the fallback health signal. |

Why both Odoo and LangGraph heartbeats. They serve different concerns. Odoo is the durable record — it survives a LangGraph restart, and it's what the operator sees in the Odoo UI. LangGraph is the real-time signal — it feeds the supervisor's _get_available_hardware(), which sets rpc_vram_mb. If only Odoo heartbeat worked, the supervisor would see the cluster as empty on the next routing decision. If only LangGraph heartbeat worked, a LangGraph restart would lose the node until its next heartbeat.

Why the register path sends subnet_ip rather than public_key. The demo topology uses LAN mode (use_wireguard=false). The NODE registers with its LAN IP; the RPC master connects over plain TCP. WireGuard is present in the code and tested, but it is not part of the demo. See DEMO-STATE.md §1.

Why the mDNS rediscovery path is a risk. If the NODE's heartbeat to the V100 fails three times in a row, _rediscover_hub() calls avahi-browse _nettrades._tcp and returns the first Coordinator it finds. If both the V100 and the WSL dev PC are advertising at that moment, the NODE might find WSL first and register with the wrong Coordinator. This is why the WSL stack must be stopped before the demo (see [ROLES.md, "Retiring the WSL Coordinator"](ROLES.md#retiring-the-wsl-coordinator-windows-10-pc)).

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

* Verify with test-swap-erp.sh.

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
| Salesforce / SAP / Oracle connectors | ADR-043: Connector Gateway | ConnectorRegistry exists; only Odoo is wired. The adapters are rebuilt in `nettrades-connectors/` |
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

## 16. For future context windows — how to use this document

When you start a new session:

* Read this document in full. It is designed to be read linearly.

* Read the current handoff (`HANDOFF-YYYY-MM-DD.md` at the repository root). That tells you the specific work item for this session.

* Read the file named for that work item. Do not read the whole codebase before acting.

* Do not make architectural decisions in this session that are not already in the handoff. If the handoff says "deploy the Coordinator on the V100", deploy the Coordinator on the V100. Do not decide, mid-session, to also build the marketplace.

* Update this document if and only if a diagram is now wrong. Diagrams get updated when the code they describe changes, in the same commit. Never let a diagram drift from the code.

When in doubt: ask the developer. Do not guess. The developer's time is the constraint.

When this document disagrees with `HANDOFF-YYYY-MM-DD.md`: the handoff wins, because it is more recent. Then update this document to match.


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

#### Band 3 — NODEs. Every machine that contributes compute. Each NODE runs rpc-server (one process per GPU) and spoke-agent.py (heartbeat and registration). No Odoo, no LangGraph, no database. The NODEs are the only band that does work rather than governing it.

The vendor sub-bands are not cosmetic. spoke-agent.py distinguishes vendors because each requires a different pinning mechanism:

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

* Green (shipped): the code exists, the deployment scripts exist, and at least the component has been observed to work. Not every green box has been exercised end to end on the demo hardware — that distinction is in CURRENT-STATE.md.

* Yellow (partial): the code exists but is incomplete. The Connector Registry is the only yellow box: AbstractConnector and OdooConnector are real, salesforce.py and sap.py are stubs.

* Red (planned): no code, or code exists as a model with no flow. Every red box has a phase number in FUTURE-STATE.md.

The single most important reading rule: a red box turning green is the definition of progress. When all six hub boxes are green, the platform has reached the final state. When the red boxes inside the Coordinator turn green, the tenant-side platform is complete. When the [planned] NODE boxes turn green, the fabric is complete.

## Part 2 — What has to change to complete the solution

The phases below are the dependency-ordered path from the current code to the final state. Each phase has a specific gap, a specific file, and a specific verification. This is the same sequence as TRANSITIONS.md but stated here so a reader of the diagram can see which red box each phase turns green.

### Phase 0 — Demo stabilisation (current milestone)

The demo runs. The four claims in `DEMO-STATE.md` §4 pass. /invoke returns a real answer, the AMD rig registers six GPUs, the failover hierarchy fires at Tier 2 or Tier 6. No red box turns green in this phase. This phase proves the green boxes already work.

Verification: `scripts/rehearse-demo.sh` exits 0.

### Phase 1 — Database separation

Red boxes turned green: `PGI` (`db: nettrades_infra`), PGC (`db: checkpoints`), `SAGA`, `IDEM`.

Gaps:

* `init-infra.sql` exists but has never been applied. It defines four tables: `nettrades_rpc_cluster`, `nettrades_rpc_node`, `nettrades_session_binding`, `nettrades_failure_log`.

* Two more tables need to be created: nettrades_saga_log, `nettrades_idempotency_keys`.

* `src/core/app.py` holds one connection (DB_URI). It needs three: odoo, `nettrades_infra`, checkpoints.

* `src/core/node_health.py` writes heartbeats to memory only. It needs to write to nettrades_infra (the durable copy is currently in Odoo, but that will move).

* `src/core/rpc_scheduler.py` reads cluster state from Odoo via the proxy. It needs to read from `nettrades_infra` instead, so the ERP is swappable.

* The checkpointer is instantiated against `db: odoo`. It needs to point at `db: checkpoints`.

Verification: `scripts/test-swap-erp.sh` runs the demo against Odoo, then against a mock ERP, and gets identical output for the mock's responses.

Why this is first: the "swap Odoo for Salesforce" story is the platform's differentiator. If business state and execution state share a database, the swap is a migration. Three databases make it a connection-string change.

### Phase 2 — Odoo 20 readiness

No red box turns green. This phase keeps the green boxes green when Odoo upgrades.

Gaps:

* Six `_sql_constraints` blocks need to move to `models.Constraint` (Odoo 20 API).

* `type='json'` ? `type='jsonrpc'` across every controller.

* `nettrades_core/security/nettrades_secrets_security.xml` needs to be removed or rewritten.

* Dead files listed in the handoff §7.2 need to be deleted.

* version in every `__manifest__.py` needs to be bumped.

Verification: `./scripts/nettrades-setup.sh all --force` succeeds against an Odoo 20 base image.

### Phase 3 — Inference fabric extensions

Red boxes turned green: `EXTAPI`, `AP_RPC`.

Gaps:

* External API adapter (Tier 5). `allow_external_api_fallback` is a config flag. No code implements the adapter. The adapter needs to be a new module (`src/core/agents/external_api_agent.py` or similar) that speaks OpenAI-compatible and Anthropic-compatible protocols, and the supervisor's Tier 5 branch in `_select_inference_track` needs to call it.

* Apple Silicon NODE. `scripts/spoke-agent.py::_detect_apple_gpus()` exists and reports the GPU's unified memory budget. `install-spoke.sh` has no Metal build path. Apple Silicon NODE. spoke-agent.py::_detect_apple_gpus()` exists. `install-spoke.sh` has no Metal build path. The gap is the installer: add `-DGGML_METAL=ON` when `HAS_APPLE` is true, and add a `SK_AP` vendor branch to the installer's detection.

* Hub inference pool (H200). The `dynamo` track currently points at the V100 vLLM on the same host. The H200 target is an upgrade of the same track: the same `LLM_BASE_URL` env var points at the H200 pool instead. No code change; a deployment change.

Verification: Tier 5 fires when `allow_external_api_fallback=True` and all local tracks are unavailable. An Apple NODE registers and appears in `/nodes` with `vendor='apple'`.

### Phase 4 — ERP adapters

Red boxes turned green: `ADAPT` (and `CONN` goes from yellow to green).

Gaps:

* `src/connectors/salesforce.py` needs a full implementation: OAuth 2.0, SOQL, the same method surface as `OdooConnector`.

* `src/connectors/sap.py` needs a full implementation.

* A new `src/connectors/oracle.py` needs to be written.

* `ConnectorRegistry` needs to resolve these by name, and the odoo-proxy needs to route by connector type instead of assuming Odoo.

Verification: a tenant configured with `enterpriseBackend='salesforce'` can run the demo against Salesforce instead of Odoo, with no code change in the supervisor.

### Phase 5 — Federation

Red boxes turned green: `FEDREG`, `FEDUI`, `XCKPT`, `HWATCH`.

Gaps:

* Federation registry. No code. Needs a gossip protocol (the developer mentioned OpenTela-style) and a signed-invite flow (mTLS + WireGuard). This is the largest single piece of new code in the roadmap.

* Federation dashboard. No code. Needs an Odoo view and a Launcher tab.

* Cross-tenant checkpoint sync. No code. This is the hardest problem in the roadmap, because it requires the hub to hold a copy of a tenant's conversation state, which is a data-residency question. The design question is jurisdictional before it is technical.

* Federation `health` watchdog. No code. A new service on the hub that polls every Coordinator's /health and raises alerts.

Verification: two Coordinators on the same network can see each other's marketplace listings and one can rent capacity from the other.

### Phase 6 — Marketplace

Red boxes turned green: `MKT`, `MKTGPU`.

Gaps:

* Listing lifecycle. `gpu.sharing.schedule` model exists. No listing creation, publication, or expiry flow.

* Booking flow. No booking record is created anywhere. Needs a `gpu.booking` model and a controller in the marketplace service.

* Settlement. `gpu.cluster.platform_fee_percent` exists (default 5%). No payment code. Needs three paths: internal credits (simplest, demo-first), fiat (Stripe), token (USDC on Solana).

* Routing. A booked node needs to appear in `/nodes` with `role='rpc_worker'` so the health monitor sees it. Today the health monitor only sees registered NODEs; a rented node is registered the same way, so this may be a code change in `_load_node_inventory_into_monitor` to also read marketplace bookings.

Verification: a booking from a fresh Coordinator serves a real inference request, and settlement is recorded.

### Phase 7 — Compliance

Red box turned green: `COMPLY`.

Gaps: not code. SOC 2 Type II, ISO 27001, GDPR/UK GDPR, and QFC regulatory alignment are evidence programs. They require the platform to be stable, which is why they are last.

Verification: an external auditor's report.

##### Summary table

| Phase | Red boxes turned green | Hardest item |
|---|---|---|
| 0 | none | The demo itself |
| 1 | `PGI`, `PGC`, `SAGA`, `IDEM` | Three connection pools in `app.py` |
| 2 | none | Odoo 20 `models.Constraint` migration |
| 3 | `EXTAPI`, `AP_RPC`, `HBRAIN` | External API adapter |
| 4 | `ADAPT`, `CONN` | Salesforce/SAP/Oracle connectors |
| 5 | `FEDREG`, `FEDUI`, `XCKPT`, `HWATCH` | Cross-tenant checkpoint sync |
| 6 | `MKT`, `MKTGPU` | Settlement |
| 7 | `COMPLY` | The evidence program |

## Part 3 — Graceful shutdown extension: research and design

This is the gap you identified: if a NODE is switched off mid-generation, the tokens generated so far are lost and the user has to re-ask. The checkpointer preserves the conversation up to the last checkpoint, but not the tokens generated since. The solution is to give the NODE time to notify the hub and finish or checkpoint its work before it powers off.

#### How Windows handles shutdown

Windows distinguishes between a GUI application and a service, and offers different notification paths for each.

GUI applications receive `WM_QUERYENDSESSION` when shutdown begins. The application can return FALSE to block the shutdown, but since Windows Vista the ability to block is severely restricted — the system will only wait about 5 seconds before forcing the shutdown, and the user always has the option to force it regardless. The recommended pattern is to return `TRUE` immediately (signalling "I am ready") and do the cleanup in the `WM_ENDSESSION` handler, which is called after the shutdown is committed. The cleanup window is about 5 seconds for a GUI app.

Services receive `SERVICE_CONTROL_SHUTDOWN` with a default grace period of about 20 seconds. The service can call `RequestAdditionalTime(milliseconds)` to request more, and the system honours the request up to a total of 125 seconds across all services. For a longer window, a service can declare `SERVICE_ACCEPT_PRESHUTDOWN` and receive `SERVICE_CONTROL_PRESHUTDOWN` earlier than other services, with its own configurable timeout via `SERVICE_CONFIG_PRESHUTDOWN_INFO`.

`ShutdownBlockReasonCreate` registers a string that appears on the "this app is preventing shutdown" screen. It does not reliably block the shutdown — the user can override — but it is the correct way to tell the user why the app needs a moment.

The constraint that matters for NETTRADES: a Windows service can get up to 125 seconds of additional time, which is enough for a 60-second drain plus margin. A GUI application cannot; it gets about 5 seconds. So the NODE agent on Windows must run as a service, not as a GUI process. The existing Go service `nettrades-netsvc` is already a Windows service and already has a `preshutdown` path (`SERVICE_ACCEPT_PRESHUTDOWN` is available in the Windows service framework). It can be extended to call the NODE agent's drain endpoint before the agent is killed.

#### How Ubuntu/systemd handles shutdown

systemd stops services in reverse dependency order. A service's shutdown behaviour is controlled by three unit-file directives:

* `ExecStop=` runs when the service is stopped, including on shutdown. If `ExecStop` is defined, systemd runs it instead of sending `SIGTERM` directly. This is the hook that lets a service do work before it dies.

* `TimeoutStopSec=` is how long systemd waits for ExecStop to finish (and for the process to exit). The default is 90 seconds on Ubuntu 24.04. If the timeout is exceeded, systemd sends `SIGTERM`, then `SIGKILL`.

* `Before=shutdown.target` and `Conflicts=shutdown.target` ensure the service is stopped before the shutdown proceeds. Without these, the service may be stopped late, after filesystems begin to unmount, and network calls may fail.

A oneshot service with `Before=shutdown.target` can deliberately delay the shutdown: the system will wait for the oneshot's `ExecStop` to complete before proceeding. The pattern is:

```ini

[Unit]
Description=NETTRADES NODE graceful drain
DefaultDependencies=no
Before=shutdown.target
Conflicts=shutdown.target

[Service]
Type=oneshot
ExecStart=/bin/true
RemainAfterExit=yes
ExecStop=/opt/nettrades/spoke/graceful-drain.sh
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
```


`graceful-drain.sh` does the work: notify the hub, wait for in-flight requests to finish (or checkpoint), then exit. The `TimeoutStopSec=90` gives the script 90 seconds, which is more than enough for a 60-second drain plus network calls.
What the existing NETTRADES code already does

`scripts/spoke-agent.py` already has a signal handler that fires on `SIGTERM` and `SIGINT`:

```python

def _shutdown(*_a):
    logger.info("shutting down")
    self.running = False
    self.rpc.stop_all()
    if self.use_wireguard:
        wg_down()

signal.signal(signal.SIGTERM, _shutdown)
signal.signal(signal.SIGINT, _shutdown)
```

On Linux, systemd sends `SIGTERM` when the service is stopped. The agent catches it, stops the RPC workers, and exits. The gap is that it does not tell the hub it is going away. The hub only notices when the next heartbeat fails, which is up to 10 seconds later, and by then the node is already gone.

On Windows, the agent runs as a plain Python process (started by the installer), not as a service. It receives neither `WM_ENDSESSION` nor `SERVICE_CONTROL_PRESHUTDOWN`. It is killed by the OS with no notification at all.
The proposed design

Three changes, in order of increasing scope. The first is a one-hour change; the third is a multi-day change.
Change 1 — Add a `draining` state to the heartbeat protocol (the critical fix)

What: Before the agent stops its RPC workers, it sends one final heartbeat with `"is_available": false` and `"draining": true`.

Where: `scripts/spoke-agent.py::_shutdown`. Add a `self.heartbeat(draining=True)` call before `self.rpc.stop_all()`.

How the hub reacts:

* `src/core/app.py::node_heartbeat` accepts an optional `draining: bool` field on `_HeartbeatRequest`. It passes it to `monitor.record_heartbeat(..., draining=True)`.

* `src/core/node_health.py::NodeHealth` gets a new field `draining: bool = False`. `record_heartbeat` sets it. `is_node_healthy` returns False if draining is true.

* src/core/supervisor.py::_get_available_hardware` already filters on `get_healthy_nodes_by_role('rpc_worker')`. A draining node is not healthy, so it drops out of `rpc_nodes` automatically. No supervisor change needed.

What this buys: the moment the NODE decides to shut down, the hub stops routing new requests to it. In-flight requests on that NODE still complete (the RPC master does not kill them), but new requests go elsewhere. The token generation that was already running is not interrupted.

What it does not buy: if the NODE is powered off without warning (power cut, forced reset), this change has no effect. That is why Changes 2 and 3 exist.

Verification: `systemctl stop nettrades-spoke` on the AMD rig, then immediately `curl http://localhost:8000/nodes` on the V100. The node should show `is_healthy: false` within one heartbeat interval (10 seconds), not 30 seconds.

Change 2 — Give the OS time to let the drain complete

On Ubuntu: add an `ExecStop` and `TimeoutStopSec` to the `nettrades-spoke.service` unit file that `install-spoke.sh` writes.

```ini

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/nettrades/spoke/spoke-agent.py --config /etc/nettrades/spoke/config.yaml
ExecStop=/opt/nettrades/spoke/graceful-drain.sh
TimeoutStopSec=90
Restart=always
RestartSec=10
```
graceful-drain.sh:

```bash

#!/bin/bash
set -euo pipefail

# 1. Tell the hub we are draining. The agent does this on SIGTERM, but
#    doing it again here guarantees it happens even if the agent is
#    already dead (e.g. crashed).
HUB="${HUB_HOST:-192.168.1.212}"
TOKEN="$(grep registration_token /etc/nettrades/spoke/config.yaml | cut -d: -f2- | tr -d ' ')"
curl -sf -X POST "http://${HUB}:8069/api/v1/gpu/heartbeat" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d '{"node_id": 0, "is_available": false, "draining": true}' || true

# 2. Give in-flight requests a moment to finish. The agent's own
#    SIGTERM handler stops the RPC workers; this sleep lets the
#    master finish the current generation before the workers die.
sleep 30

# 3. The agent's SIGTERM handler has already run. Exit cleanly.
exit 0

```

The `TimeoutStopSec=90` gives the script 90 seconds. The `sleep 30` is the grace window. If a generation is still running after 30 seconds, it is lost — but that is the trade-off, and 30 seconds is longer than most generations on the demo model.

On Windows: the NODE agent must run as a service. There are two paths:

Option A — extend the existing Go service (`nettrades-netsvc`). The Go service already runs as `LocalSystem` and already has a named-pipe server. It can be extended to:

* Register with `SERVICE_ACCEPT_PRESHUTDOWN`.

* On `SERVICE_CONTROL_PRESHUTDOWN`, send the drain heartbeat to the hub.

* Call `RequestAdditionalTime(60000)` to get 60 seconds.

* Wait for the Python NODE agent to exit (or kill it after 60 seconds).

This is the cleanest path on Windows, because the Go service is already the Windows-native component and is already trusted with `LocalSystem`. It is a one-day change to `nettrades-netsvc/main.go` plus a small addition to the pipe protocol (a `drain` command).

Option B — a PowerShell shutdown script registered via Group Policy. Windows allows shutdown scripts to run before services are stopped. A PowerShell script can send the drain heartbeat, wait 60 seconds, and exit. This is less reliable than Option A (Group Policy scripts can be disabled by the user, and the script runs after the user has already clicked "shut down"), but it requires no code changes.

For the demo and the near-term, Option B is sufficient. For the final state, Option A is the correct design.

Change 3 — Checkpoint mid-generation (the hardest fix)

Changes 1 and 2 protect against graceful shutdown. They do not protect against a power cut, a kernel panic, or a forced reset. For those, the only defence is to checkpoint more often than the model generates a full response.

What llama.cpp currently offers: in-memory context checkpoints. `-ctxcp` (default 32) and `-cms` (default 8192) control them. But they are in GPU memory; they do not survive a power loss. Disk-backed checkpoints (`--cache-disk`) are an open feature request (llama.cpp issue #20697) with no maintainer reply as of 2026-07-17.

What this means for NETTRADES: there is no way to resume a partial generation from disk today. The only defence against a power cut is to make the generation short enough that losing it is cheap. That is a prompt design choice, not a code change.

A future option: if llama.cpp adds disk-backed checkpoints, the supervisor could resume a generation from the last checkpoint after a failover. That would require:

* The NODE agent to periodically flush the checkpoint to disk.

* The hub to know where the checkpoint lives (a new field on `gpu.node`).

* The failover hierarchy to route to a node that can read the checkpoint.

None of that exists. It is a Phase 3+ enhancement, and it depends on an upstream feature that has not been implemented. Do not attempt this until the upstream issue is closed.

Summary of the graceful shutdown design

| Change | Effort | Protects against | Depends on |
|---|---|---|---|
| 1. `draining` heartbeat | one hour | Graceful stop (`systemctl stop`, normal shutdown) | none |
| 2. `ExecStop` + `TimeoutStopSec` (Ubuntu) | one hour | The drain completing before the OS kills the process | change 1 |
| 2. `PRESHUTDOWN` in the Go service (Windows) | one day | The drain completing on Windows | change 1 |
| 3. Disk-backed checkpoints | blocked on upstream | Power cut, forced reset | llama.cpp #20697 |

For tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover, Change 1 was the one that mattered. It make the failover hierarchy safe: when a NODE is stopped for the Claim 4 demonstration, the hub stops routing to it within one heartbeat, and the in-flight request either finishes on the NODE or fails over to Tier 2 without losing the conversation. The user experience is: "the NODE went away, the platform fell back, the conversation continued." That is the claim.

Changes 2 and 3 are for the production state, after the demo. They belong in `FUTURE-STATE.md` as an addendum to Phase 3 (inference fabric extensions), not in the current milestone.