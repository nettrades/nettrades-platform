# NETTRADES Architecture — Authoritative Reference

**Status:** This is the canonical architecture document. It shows the system as it is, and marks what is planned.

**Last updated:** 2026-12-26

**Audience:** Anyone, a person or an AI agent, who needs to know in one document what the system looks like and what it is meant to become.

---

## 0. Decisions behind it

The decisions are in [`DECISIONS.md`](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md), and the reasoning is in `architecture-review-2026-12.md` and `use-case-large-organisation.md`.

**Names** (ADR-031): the **Coordinator** was called "hub" or "Sub Hub", and the **NODE** "spoke". A GPU worker is a NODE role. Some file and option names, such as `HUB_BIND_IP`, keep their old names until they are renamed.

| ADR | What it decides |
|---|---|
| ADR-043 Odoo exit | The platform keeps its own data and needs no Odoo. An organisation's Odoo is one of the systems that the [Connector Gateway](connector-architecture.md) asks |
| ADR-044 Application access | Programs use [application keys](application-keys.md) with limited rights. Departments are workspaces on one Coordinator |
| ADR-045 Providers and placement | §6 and §7: the operational mode (100% Sovereign AI, Hybrid Mode, Cloud) is a hard limit, set only by the administrator, 100% Sovereign AI by default, enforced where requests leave the Coordinator. Within it, the administrator's rule says which models may answer ([Which model answers](model-rules.md)), and the administrator's preferences for cost, quality and speed choose the provider; the fixed track order becomes the default order. Dynamo is a registered provider behind an authenticating gateway. Model identity, priority classes, per-turn affinity, quotas, budgets, overflow and external AI providers. |
| ADR-046 Host safety | NODEs on desktops people use: modes, quiet hours, no record of anyone's activity. |
| ADR-047 One NODE daemon | §9: the GPU worker is a role of the Go NODE daemon |
| ADR-048 NODE fleet | §9: NODEs find their Coordinator and enrol by pairing code or fleet token. Machine-wide model store, and a model cache on the Coordinator. |
| ADR-009 WireGuard | Between networks, traffic goes through WireGuard. GPU workers in the same local network may do without it, behind a firewall rule that admits only the Coordinator |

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

Rule: the planes degrade independently. The data plane runs with no Coordinator, no PostgreSQL and no Docker.


| Plane	| Owner	| What it contains	| Install tier |
|---|---|---|---|
| Surface | Launcher + local web UI + Agent Studio | Electron supervisor, local chat, model catalog, approval UI | Node (default) |
| Governance | Coordinator role | Identity, API keys + scopes, budgets/metering, append-only audit, tenant isolation | Coordinator |
| Control | Coordinator role | Node registry, heartbeat, model-aware routing, failover policy, replication planner | Coordinator |
| Data | Each Node | llama.cpp / RPC, MLX, vLLM, models, VRAM, local OpenAI-compatible API | Node (standalone) |
| Integration (optional) | [Connector Gateway](connector-architecture.md) | One adapter for each kind of business system; Odoo is the first. Also the services that search the web for a [chat of its own](../user/web-search.md) | Coordinator |


---

## 3. Product tiers


| Tier | Product name | Install	Dependencies |
|---|---|---|---|
| Node | NETTRADES (the Node agent) | Signed .exe/.dmg/.deb/AppImage; winget/brew | None. SQLite + OS keychain. Bundled llama.cpp (CUDA/Metal/Vulkan). |
| Coordinator | NETTRADES AI Fabric (Coordinator role) | One server, Docker Compose | Docker. PostgreSQL, Valkey, OpenBao and Keycloak come with it |
| Enterprise | NETTRADES AI Fabric (Enterprise) | Kubernetes, high availability (planned, ADR-036) | The same services |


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
    GATEWAY["Connector Gateway"]
    ERP["The organisation's ERP or CRM"]
    GATEWAY --> ERP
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
  class GATEWAY,ERP,STUDIO opt
```

### Compatibility with HUB / Coordinator / NODE (formerly Hub / Sub-Hub / Spoke)

| Existing topology	| New vocabulary	| What it maps to |
|---|---|---|
| Hub (nettrades.ai)	| Hub (unchanged)	| Cross-tenant services: federation registry, marketplace, cross-tenant checkpoint sync. Still one per platform. |
| Formerly Sub-Hub (one per client)	| Coordinator role	| Governance (identity, keys, budgets, audit, tenancy) + Control (registry, routing, failover). Runs on any Node. Still one per tenant/network. |
| Formerly Spoke (per computer)	| Node	| The machine running the NETTRADES Node agent. Still one per computer. |

The four-plane model (Surface / Governance / Control / Data) lives inside each Coordinator. The HUB is still the cross-tenant layer above it. The NODE is still the data plane below it. Nothing about the topology changes.

One caution: the Hub should still hold no tenant business data. The cross-tenant checkpoint sync remains the hard jurisdictional problem, and the Node/Coordinator split does not solve it — it only makes the tenant-side boundary cleaner.


### A NODE alone, and with a Coordinator

```mermaid
sequenceDiagram
    participant U as Person
    participant N as NODE
    participant C as Coordinator
    participant G as Connector Gateway
    U->>N: Install and open
    N->>N: Load a model and answer (no Coordinator)
    U->>N: Join an organisation (address and one-time token)
    N->>C: Enrol, then signed heartbeats
    C-->>N: Operational mode and NODE policy
    U->>C: Ask an agent
    C->>G: "Which leads are open?", if a system is connected
    G-->>C: The records, only what the administrator allows
    C-->>U: A proposal
```

### When an engine fails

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


## 4. Business systems are connected, not built in

The Coordinator keeps the platform's own data: people, workspaces, keys, computers, clusters, questions to experts, files, settings. An ERP or CRM is optional. An administrator [connects it on the screen](../user/business-systems.md), and chooses what may be asked and by whom.

- The [Connector Gateway](connector-architecture.md) is a service of its own, and the only one that can read the credentials of these systems.
- A chat that [searches the web](../user/web-search.md) goes through the same gateway. It is a chat of its own, without documents, memory, projects, files or agents, so what is inside and what comes from the web never meet (`src/core/web_search.py`).
- The Coordinator asks by what it needs (`leads`, `contacts`, `positions`), never by a system's own model names. So one system can take the place of another.
- It reads. Writing comes with approvals, undo and a record of each step (ADR-029, ADR-049, #293).
- A NETTRADES ID is never the ID of a connected system (ADR-028).

## 5. Diagram 3 — Supervisor graph (internal)

The LangGraph supervisor is a four-node graph. Every request traverses it in order (a medical or legal question that lacks something ends after `medical_screening`, with a question back to the person). The model and its engine are looked up first, so a request whose model nobody can serve now is told at once. Every later question to a model, by the graph or by an agent, goes through the [AI Router](ai-router.md) (`placement.ask()`), under the administrator's [rule](model-rules.md).

```mermaid
flowchart TB
    START(["Incoming request<br/>POST /invoke<br/>body: messages, config, thread_id"])

    BRIDGE["bridge_route<br/>hardware query + track selection"]
    CLASSIFY["classify<br/>intent detection"]
    SCREEN["medical_screening<br/>asks back before a medical/legal answer"]
    ROUTE["route<br/>dispatch to sub-agent"]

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
    SCREEN -->|"screening_done=false<br/>(a question back)"| INVOKE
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
    ROUTE --> INVOKE

    classDef node fill:#cce5ff,stroke:#004085,color:#004085
    classDef sub fill:#e2e3e5,stroke:#6c757d,color:#383d41
    class CLASSIFY,SCREEN,BRIDGE,ROUTE node
    class SUB_RECRUIT,SUB_FREELANCE,SUB_LEAD,SUB_GPU,SUB_MKT,SUB_VISION,SUB_ACTION,SUB_ASK,SUB_GOOD,SUB_LLM sub
```

Node responsibilities:

| Node | File | What it does |
|---|---|---|
| bridge_route | supervisor.py::bridge_route | Asks the AI Router which model answers, and where (`_select_inference_track`), and sets state["inference_track"], the name of that decision. Raises ClusterRecovering if Tier 6 fires. |
| classify | supervisor.py::classify | Extracts the last user message. Runs a keyword override table first, then asks the model. Produces state["intent"]. |
| medical_screening | supervisor.py::medical_screening | For medical/legal intents: asks the person for what the answer depends on. That question is the answer of the turn; the reply comes with the next one. Not after MAX_FOLLOWUP_ROUNDS=3 answers. When the check can't be made, the question isn't answered: the person is told to try again, or to ask somebody qualified. |
| route | supervisor.py::route | Dispatches to the sub-agent named by state["intent"]. A general question goes to `placement.answer()`; the agents ask with `placement.ask()`. Both use the same model, rule and engines. |

The sub-agent dispatch is inside route, not a graph node. The sub-agents are separate compiled graphs; route calls await sub_agent.ainvoke(state). The dispatch order in supervisor.py::route has one documented quirk — the gpu_marketplace check must come before the gpu_management check, or marketplace requests get routed to the GPU manager. This is fixed in the current code (see the comment in route).

Where the fail-loud policy lives. `ClusterRecovering` comes from the AI Router (`placement.py`): only the RPC cluster has the model of the request, and it is away. bridge_route raises it before anything was asked, once the cluster's failover settings have nothing to offer; the later nodes pass it on when the cluster breaks during an answer. `/invoke`, `/runs` and `/threads/{id}/runs` answer with HTTP 503, the reason and Retry-After: 30, as they do when no model may answer at all (`NoPlacement`). An agent that breaks off is a 500 with "the agents could not finish it"; the reason is in the log. Nothing else in the graph blocks, retries, or downgrades on failover. See [Failover hierarchy](FAILOVER-HIERARCHY.md).

### 5a. Workflows that people build

Agents are written in code. A [workflow](workflows.md) is built by people, and the same LangGraph runs it: no second engine, and no second place for its data.

```mermaid
flowchart LR
    P["A person builds it in a picture<br/>and begins a run"] --> W["Launcher, admin console<br/>or the page /workflows"]
    W -->|as this person| API["routes/workflows.py"]
    API --> Q["Background job<br/>workflows.run"]
    Q --> G["LangGraph<br/>one node for each step"]
    G -->|ask| R["AI Router"]
    G -->|documents| D["Search in documents"]
    G -->|system| C["Connector Gateway<br/>only reads"]
    G -->|what each step gave, encrypted| DB[("nettrades_infra")]
    G -->|how far it is| CK[("checkpoints")]
```

Every step has the rights of the person who began the run. The page is our own ([how it is made](workflows.md#the-page)), and the server tells it which kinds of steps there are.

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
* The expected time comes from what the router measures now, and from the engine's [usual speed](ai-router.md#what-is-measured) in the last days, which is in `nettrades_infra`.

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

NODEs and GPU workers use the same way: they join once with a one-time token, then send a signed heartbeat.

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

## 10. Diagram 8 — Who keeps which data

```mermaid
flowchart LR
    API["langgraph-server<br/>API, router, agents, jobs"]
    UI["nettrades-ui<br/>web pages"]
    KC["keycloak<br/>sign-in"]
    GW["connector-gateway"]

    subgraph PG["PostgreSQL 16"]
        INFRA[("nettrades_infra<br/>the platform's data")]
        CKPT[("checkpoints<br/>conversations with agents")]
        KDB[("keycloak<br/>accounts and passwords")]
    end
    BAO[("OpenBao<br/>secrets")]
    FILES[("File store<br/>encrypted files")]
    VK[("Valkey<br/>web sessions")]
    ERP["ERP or CRM<br/>its own data stays there"]

    API --> INFRA
    API --> CKPT
    API --> BAO
    API --> FILES
    UI --> VK
    UI -->|as the person| API
    KC --> KDB
    API -->|by capability| GW
    GW --> BAO
    GW -->|reads| ERP
```

- **`nettrades_infra`** is the record of everything the platform knows. [Database schema](database-schema.md) has its tables, the roles and the rules for changes.
- **`checkpoints`** holds the state of the agents' runs, so that one goes on after a restart. [What is removed when](conversation-rules.md#what-agents-remember).
- **`keycloak`** is read and changed by Keycloak only.
- **OpenBao** holds the secrets of other systems. Each service has a token of its own and reads only its own part.
- **The file store** is a volume. What is on it can only be opened with a key from OpenBao ([Files](files.md)).
- **Valkey** holds what may be lost: web sessions.

Several replicas of `langgraph-server` can share these stores. What only one of them may do at a time is a [background job](background-jobs.md).

## 10a. The expert loop (ADR-039)

The loop that sets NETTRADES apart:
1. an AI answer goes to an expert to review (or the question goes to a
   human);
2. the experts' corrections and answers become the organisation's own
   training and evaluation data;
3. its model improves, but only through an evaluation gate.

It runs on the **Coordinator**, in its own tables (applied by the
`infra-migrate` service, ADR-041). Outside, paid experts come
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
- **What exists today:** stage A: a person asks a colleague who knows the subject, answers can be rated and found again ([Questions to experts](expert-review.md)). Stage B: where who asked allows it, the answers of experts become examples, and a model learns from them (§10b). Of stage C the gate: experts compare the new model with the one in use without knowing which is which, and only a better one can be put among the models ([how it is decided](good-answer-fine-tuning-loop.md#compared-before-people-get-it)). An administrator then chooses it. Giving it a part of the questions first is [#972](https://github.com/nettrades/nettrades-platform/issues/972). An administrator can let training and comparing happen by themselves ([how](good-answer-fine-tuning-loop.md#by-itself)); choosing the model stays with a person. Each trained model has a [record](good-answer-fine-tuning-loop.md#the-record-of-a-model) of what it came from. Stage D isn't built.

## 10b. How a model is trained

Training is optional, and nothing of it is on a server before an administrator adds it. It uses what is there: the examples and the orders are in `nettrades_infra`, the model goes to the same store as every other, and the engines that answer people are the ones of §6. [Training on the server](training-on-the-server.md) has the details.

```mermaid
flowchart LR
    ADMIN(["Administrator"]) -->|"examples, Train"| C["Coordinator<br/>src/core/training.py"]
    C --- DB[("nettrades_infra<br/>examples, orders, state")]
    subgraph SERVER["The server"]
        CON["training-console.py<br/>each minute: fetches one order,<br/>says how far it is"]
        T["Training container<br/>deploy/training<br/>no network"]
        DIR[("training-data<br/>base models, trainings")]
    end
    STORE[("The server's models")]
    ENG["llama.cpp: one computer,<br/>or a cluster (§8)"]
    DC["NVIDIA Dynamo, vLLM, SGLang<br/>in a data centre"]

    CON -->|"asks for an order"| C
    CON -->|"starts"| T
    T --- DIR
    DIR -->|"Put it among the models"| STORE
    STORE --> ENG
    DIR -.->|"as a folder that a<br/>person takes there"| DC
```

- **The Coordinator has no way to the server.** The server's own program comes for an order, as for updates and backups. An order names a model of the list and a training, never an address or a command.
- **What trains has no network.** Base models are fetched and checked before.
- **Nobody gets a new model by itself.** It answers only after an administrator chose it, and only the people who may know its examples.
- **Our own program,** on PyTorch. Training on several different computers together is [#945](https://github.com/nettrades/nettrades-platform/issues/945).

## 11. Diagram 9 — Future federation (post-demo roadmap)

The future state is multi-tenant, federated, with a marketplace. This diagram shows the shape; nothing in it exists today.

```mermaid
flowchart TB
    subgraph HUB["HUB — nettrades.ai"]
        HG["LangGraph :8000<br/>cross-tenant ops"]
        HD["Dynamo + vLLM<br/>(H200 or successor)"]
        HF["Federation registry<br/>[planned]<br/>gossip + signed invites"]
        HPG[("HUB database<br/>(metadata)")]
        HPGC[("checkpoints<br/>(central threads)")]
        HMKT["Marketplace<br/>[planned]<br/>bookings — settlement"]
    end

    subgraph SUBA["COORDINATOR A"]
        AG["LangGraph :8000<br/>tenant A"]
        AR["RPC master<br/>(local office cluster)"]
        APGC[("checkpoints A")]
        AINF[("nettrades_infra A")]
        ASPOKES["Local NODEs<br/>N servers / PCs"]
    end

    subgraph SUBB["COORDINATOR B"]
        BG["LangGraph :8000<br/>tenant B"]
        BD["Dynamo + vLLM<br/>(local GPU pool)"]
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
    class AG,BG,AR,BD current
    class HF,HMKT planned
```

Design invariants that must hold in the future state:

* Data stays within the tenant by default. Cross-tenant traffic happens only through the marketplace (renting capacity) or through explicit, admin-configurable federation (signed invites).

* Every NODE belongs to exactly one Coordinator. A NODE can migrate (via registration token reissuance), but it never serves two Coordinators simultaneously.

* The hub does not hold tenant business data. Its database holds federation metadata and marketplace settlement records, not the tenants' data.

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

The [Strategic roadmap](STRATEGIC-ROADMAP.md) says when each is due.

## 12. The invariants that shape every diagram

These are non-negotiable. Every diagram in this document assumes them. If a diagram suggests a change to them, the diagram is wrong, not the invariant.

* Never silently downgrade to a smaller model. A request for the RPC cluster's model that finds the cluster unreachable either goes to another engine with the same model or a fallback that the administrator has allowed (Dynamo, the cluster with the computers that are left, marketplace), or fails loudly with HTTP 503. Local single-node llama.cpp is not a failover tier.

* Fail loudly, not quietly. ClusterRecovering propagates straight to the client and does not open the circuit breaker.

* The Coordinator owns the platform's data (`nettrades_infra`), and LangGraph's state is in `checkpoints`. A connected ERP or CRM owns its business data; the platform keeps no copy of it (ADR-002, ADR-020, ADR-028, ADR-043).

* Administrators control every fallback that could leak data. allow_external_api_fallback is False by default and opt-in per cluster and per model.

* Session affinity preserves KV cache locality. The next turn of a conversation prefers the engine that answered the last one. It may move to another engine with the same model, never to another model (ADR-045, decision 4).

* The administrator has the last word on the model. A [rule](model-rules.md) holds for every request, on every way in, and no preference, `auto` included, goes past it.

* Every externally facing endpoint requires authentication. No anonymous control-plane endpoints.

* No manual steps in the build. Every artifact the installer depends on is produced by a script that runs as part of the build.

Full text in README.md §Invariants and FAILOVER-HIERARCHY.md.

## 13. Ports, and where the rest is

| Question | Page |
|---|---|
| Which services run, on which ports | [Coordinator on one server](single-vm-deployment.md) |
| Which settings and passwords there are | [Environment variables](environment-variables.md) |
| How a computer joins, and its ports | [Adding computers](gpu-node-deployment.md), [GPU worker](gpu-worker.md) |
| What works today, and what is planned | [Capabilities and use cases](capabilities-and-use-cases.md), [Strategic roadmap](STRATEGIC-ROADMAP.md) |

## 14. Shutting down without losing work

A GPU worker that stops tells the Coordinator first, gets no new work, and has 30 seconds to finish what it has begun. [Installing a GPU worker](gpu-worker.md#stopping-a-worker) describes it. An answer that isn't finished by then is lost, because llama.cpp can't move a running answer to another computer.

## 15. Working with this document

* Read the sections that your issue touches. Do not read the whole codebase before acting.

* Do not decide architecture while you work on an issue. A new decision is a proposal for an ADR, and the maintainer accepts it.

* When a diagram is now wrong, correct it in the same pull request as the code it describes. If only a part of a page is still right, say so in a status note at its top.

* When in doubt, ask in the issue. Do not guess.
