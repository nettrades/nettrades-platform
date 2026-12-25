# Diagrams of the first design

> **Status (ADR-043).** This page keeps the diagrams that `README.md` had until
> December 2026. They show the platform as it was first drawn, with Odoo at the
> core and NVIDIA Dynamo in front of every engine, together with the workflows
> planned for Ask Someone, Good Answer and the GPU marketplace. The current
> design is in [Architecture](architecture.md); what works today is in
> [Capabilities and use cases](capabilities-and-use-cases.md).

#### INFERENCE ARCHITECTURE:
* Primary: NVIDIA Dynamo (GPU-accelerated, distributed, includes vLLM)
* Fallback: llama.cpp (CPU, zero-dependency)
* **The Coordinator** provides governance and GPU resource management. **Odoo is an optional connector** — the Coordinator runs fully without it (ADR-030).

##### [Universal Enterprise AI Fabric (UEAF)](nvidia-dynamo-integration.md)

NetTrades leverages NVIDIA Dynamo as the central orchestrator, vLLM for homogeneous GPU clusters (NVIDIA/AMD), and llama.cpp for CPU/mixed environments. 


```
+-------------------------------------------------------+
|              NetTrades Core (LangGraph Agents)        |
|                  Odoo ERP & Business Logic            |
+---------------------------+---------------------------+
                            | (HTTP/REST, localhost:8000)
                            ▼
+-------------------------------------------------------+
|           NVIDIA Dynamo Global Coordinator            |
|  - OpenAI-compatible API gateway                      |
|  - KV-cache aware smart router                        |
|  - Global request queue & load balancing              |
|  - Node health monitoring & failover                  |
+---------------------------+---------------------------+
                            |
       (WireGuard VPN Mesh – encrypted overlay)
                            |
    +-----------+-----------+-----------+
    |           |           |           |
    ▼           ▼           ▼           ▼
+--------+  +--------+  +--------+  +--------+
| NVIDIA |  |  AMD   |  | Intel  |  |  CPU   |
|  Node  |  |  Node  |  |  Node  |  |  Mesh  |
|(vLLM)  |  |(vLLM)  |  |(vLLM)  |  |(llama) |
+--------+  +--------+  +--------+  +--------+


```

### Architecture Overview And Future Enhancements

### System Architecture

```mermaid

graph TB
    subgraph Frontend["Frontend Layer"]
        Web["Odoo Website / Portal"]
        PWA["Mobile PWA"]
        NettradesUI["Nettrades-UI (Talks to Odoo for Authentication via Odoo-Proxy) / AI Chat"]
        Llamacpp["Llama.CPP-UI / AI Chat"]
        VSCode["VS Code Extension"]
        Launcher["NETTRADES Launcher (Electron)"]
    end

    subgraph Integration["Integration & Orchestration Layer"]
        Supervisor["LangGraph Supervisor Agent"]
        Agents["Specialised Sub-Agents"]
        MCP["Odoo-Proxy Bridge"]
        Connector["connector-gateway (retired nettrades_bridge)"]
    end

    subgraph AI["AI Inference & Training Layer"]
        Router["Provider Router Logic"]
        Dynamo["NVIDIA Dynamo Server(s)"]
        vLLM["vLLM Workers (GPU)"]
        llama_cpp["llama.cpp (CPU)"]
        llama_cppfallback["llama.cpp (CPU Fallback)"]
        FineTune["Fine-Tuning Jobs (Unsloth/Axolotl)"]
        External["External LLM APIs (OpenAI, Anthropic)"]
    end

    subgraph Core["Odoo Layer (Optional Connector)"]
        Odoo["Odoo 19 CE Instance"]
        Modules["Custom NETTRADES Modules"]
        Fairness["nettrades_fairness"]
        SelfImproving["Self-Improving Modules"]
    end

    subgraph Data["Data Layer"]
        PG["PostgreSQL 16 + pgvector"]
        Valkey["Valkey 8"]
        S3["MinIO / S3 (Models & Backups)"]
    end

    subgraph Security["Security & Network Layer"]
        WG["WireGuard Mesh/Coordinator"]
        gVisor["gVisor Container Runtime (CPU Services)"]
        TEE["TEE / Confidential Computing"]
    end

    Frontend --> Core
    Frontend -->|Direct API Call| Integration
    Integration --> MCP --> Core
    Integration --> Router --> AI
    AI --> Dynamo --> vLLM
    AI --> Dynamo --> llama_cpp
    AI --> llama_cppfallback
    AI --> FineTune
    AI --> External
    Core --> Data
    Core -. Orchestrates .-> Security
    Security -. Secures .-> AI
    Fairness --> Data
    SelfImproving --> Data

```



Detailed architecture diagrams are available in the [docs/developer/](index.md) folder.

### NETTRADES AI Hub Architecture

```mermaid

graph TB
    subgraph External["External Access"]
        Users["Users"]
        DNS["GeoDNS"]
    end

    subgraph Hub["NETTRADES Hub (nettrades.ai)"]
        subgraph Edge["Edge Layer"]
            Traefik["Traefik Cluster"]
            MetalLB["MetalLB"]
        end

        subgraph Control["Control Plane"]
            K8s["Kubernetes API"]
            KAI["KAI Scheduler (GPU-aware)"]
            Argo["Argo CD"]
        end

        subgraph App["Application Layer"]
            Odoo["Odoo 19 CE (3+ replicas)"]
            LangGraph["LangGraph (3+ replicas)"]
            Proxy["Odoo Proxy"]
        end

        subgraph GPU["GPU Worker Pool"]
            Dynamo["NVIDIA Dynamo Controller"]
            Prefill["Prefill Workers"]
            Decode["Decode Workers"]
            Llama["llama.cpp Workers"]
            gVisor["gVisor Runtime (CPU services)"]
        end

        subgraph Data["Data Layer"]
            PG["PostgreSQL + pgvector<br/>(CloudNativePG)"]
            Valkey["Valkey Cluster"]
            MinIO["MinIO / S3"]
            Longhorn["Longhorn Storage"]
        end

        subgraph Observability["Observability Layer"]
            Prom["Prometheus"]
            Loki["Loki"]
            Tempo["Tempo"]
            Grove["Grove (Unified Observability)"]
        end
    end

    subgraph Node["Client Company (Node)"]
        NodeApp["Local Odoo/LangGraph"]
        NodeGPU["Local GPU Pool"]
        NodeVPN["WireGuard Tunnel"]
    end

    Users --> DNS --> Traefik
    Traefik --> Odoo
    Traefik --> LangGraph
    LangGraph --> Dynamo
    Dynamo --> Prefill
    Dynamo --> Decode
    Dynamo --> Llama
    KAI --> Prefill
    KAI --> Decode
    KAI --> Llama
    Prom --> Grove
    Loki --> Grove
    Tempo --> Grove
    NodeVPN -->|"Encrypted Tunnel"| Hub
    NodeGPU -->|"Distributed Inference"| Dynamo

```



```text
┌───────────────────────────────────────────────────────────────────────────────────────┐
│                              NETTRADES HUB (nettrades.ai)                             │
│                                                                                       │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  │
│  │   ODOO      │  │  LANGGRAPH  │  │   DYNAMO    │  │  LLAMA.CPP  │  │  POSTGRES   │  │
│  │  Governance │  │  Agents     │  │  NVIDIA     │  │  Fallback   │  │  + pgvector │  │
│  │  Marketplace│  │  Orchestr.  │  │  Inference  │  │  CPU        │  │  RAG        │  │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  │
│                                                                                       │
│  ┌─────────────────────────────────────────────────────────────────────────────────┐  │
│  │                         GPU Marketplace & Training                              │  │
│  └─────────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                       │
└───────────────────────────────────────────────────────────────────────────────────────┘
                                          │                                     │
                                    WireGuard VPN                               │
                                          │                                     │
                                          ▼                                     │
┌───────────────────────────────────────────────────────────────────────┐       │
│                          CLIENT COMPANY (Coordinator)                       │       │
│                                                                       │       │
│ ┌───────────┐ ┌───────────┐ ┌───────────┐ ┌───────────┐ ┌───────────┐ │       │
│ │   ODOO    │ │ LANGGRAPH │ │ DYNAMO    │ │ LLAMA.CPP │ │ POSTGRES  │ │       │
│ │  Company  │ │ Local     │ │ Local     │ │ Fallback  │ │ + pgvector│ │       │
│ │  Admin    │ │ Agents    │ │ Inference │ │ CPU       │ │ RAG       │ │       │
│ └───────────┘ └───────────┘ └───────────┘ └───────────┘ └───────────┘ │       │
│                                                                       │       │
│  ┌─────────────────────────────────────────────────────────────────┐  │       │
│  │            Company GPUs for Local Inference & Training          │  │       │
│  └─────────────────────────────────────────────────────────────────┘  │       │
│                                                                       │       │
│  ┌─────────────────────────────────────────────────────────────────┐  │       │
│  │                  NETTRADES LAUNCHER (Employees)                 │  │       │
│  │            Chat, Models, GPU Management, Marketplace            │  │       │
│  └─────────────────────────────────────────────────────────────────┘  │       │
│                                                                       │       │
└───────────────────────────────────────────────────────────────────────┘       │
                                                                                │
                                                                          WireGuard VPN
                                                                                │
                                                                                ▼
┌───────────────────────────────────────────────────────────────────────────────────────┐
│                          OR HOME USER (Node)                                    │
│                                                                                       │
│  ┌────────────────────────────────────────────────────────────────────────────────┐   │
│  │                         NETTRADES LAUNCHER                                     │   │
│  │                    Chat, Models, GPU Sharing, Distributed Inference            │   │
│  └────────────────────────────────────────────────────────────────────────────────┘   │
│                                                                                       │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                   │
│  │  LLAMA.CPP  │  │   DYNAMO    │  │  WIREGUARD  │  │  VALKEY     │                   │
│  │  CPU        │  │  Local      │  │  VPN        │  │  Cache      │                   │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘                   │
│                                                                                       │
└───────────────────────────────────────────────────────────────────────────────────────┘
```


### NETTRADES LAUNCHER

```text
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                              NETTRADES LAUNCHER (Electron)                              │
│                          Primary Interface – Steam-like Experience                      │
├─────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                         │
│  ┌─────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────┐   │
│  │    HOME     │  │   CHAT       │  │  MODELS      │  │   NETWORK    │  │   MARKET  │   │
│  │  Dashboard  │  │  AI Chat     │  │  Library     │  │  Nodes/VPN   │  │  GPUs     │   │
│  └─────────────┘  └──────────────┘  └──────────────┘  └──────────────┘  └───────────┘   │
│                                                                                         │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────┐  │
│  │    TRAIN     │  │    AGENTS    │  │   QUEUE      │  │   MONITOR    │  │   SETUP   │  │
│  │  Fine-Tune   │  │    Manage    │  │   Tasks      │  │  Health      │  │  Deploy   │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘  └───────────┘  │
│                                                                                         │
└─────────────────────────────────────────────────────────────────────────────────────────┘
                                          │
                                          ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              BACKEND SERVICES                                          │
├────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐   │
│  │   ODOO      │  │  LANGGRAPH  │  │   DYNAMO    │  │  LLAMA.CPP  │  │  POSTGRES   │   │
│  │  19 CE      │  │  Agents     │  │  NVIDIA     │  │  Fallback   │  │  + pgvector │   │
│  │  Governance │  │  Orchestr.  │  │  Inference  │  │  CPU        │  │  RAG        │   │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘   │
│                                                                                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐   │
│  │  VALKEY     │  │  TRAEFIK    │  │  PROMETHEUS │  │  GRAFANA    │  │  WIREGUARD  │   │
│  │  Cache      │  │  Proxy/SSL  │  │  Metrics    │  │  Dashboards │  │  VPN Mesh   │   │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘   │
│                                                                                        │
└────────────────────────────────────────────────────────────────────────────────────────┘
```


### Hub, Coordinator With User Roles

```text
┌───────────────────────────────────────────────────────────────────┐
│             NETTRADES PLATFORM ECOSYSTEM (nettrades.ai)           │
├───────────────────────────────────────────────────────────────────┤
│                                                                   │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │                         GLOBAL HUB                          │  │
│  │  • Central registry                                         │  │
│  │  • Discovery coordination                                   │  │
│  │  • Marketplace listings                                     │  │
│  └─────────────────────────────────────────────────────────────┘  │
│                                    │                              │
│                                    ▼                              │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │               COMPANIES/ORGANISATIONS COORDINATORS              │  │
│  │                                                             │  │
│  │  • Full NETTRADES stack (Odoo, Dynamo, etc.)                │  │
│  │  • Admin manages with root/sudo                             │  │
│  │  • WireGuard VPN server for secure internal communication   │  │
│  │  • GPU node discovery and management                        │  │
│  │  • User accounts (admin + regular users)                    │  │
│  └─────────────────────────────────────────────────────────────┘  │
│         │                    │                    │               │
│         ▼                    ▼                    ▼               │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐            │
│  │  Admin User │    │  Regular    │    │  GPU Node   │            │
│  │  (Full      │    │  User       │    │  (Headless) │            │
│  │  Access)    │    │  (Browser/  │    │             │            │
│  └─────────────┘    │  Launcher)  │    │             │            │
│                     └─────────────┘    └─────────────┘            │
└───────────────────────────────────────────────────────────────────┘
```



### Scaling Architecture

```mermaid

graph TB
    subgraph Global["Global Edge & DNS"]
        DNS["Global DNS
        ━━━━━━━━━━━━━━━━
        • GeoDNS / Route53
        • Latency-based Routing
        • Health Checks"]
        WAF["Global WAF & DDoS
        ━━━━━━━━━━━━━━━━
        • Rate Limiting
        • Bot Mitigation"]
        CDN["CDN Edge
        ━━━━━━━━━━━━━━━━
        • Static Asset Caching
        • Image Optimization"]
    end

    subgraph Region1["Region 1: Primary"]
        subgraph R1_Edge["Edge Layer"]
            R1_Traefik["Traefik Fleet
            ━━━━━━━━━━━━━━━━
            • 3+ Replicas
            • HPA: CPU > 70%"]
        end
        subgraph R1_App["Application Layer"]
            R1_Odoo["Odoo Fleet
            ━━━━━━━━━━━━━━━━
            • 5+ Replicas
            • HPA: CPU > 65%"]
            R1_LangGraph["LangGraph Fleet
            ━━━━━━━━━━━━━━━━
            • 5+ Replicas
            • HPA: CPU > 60%"]
            R1_Dynamo["NVIDIA Dynamo Fleet
            ━━━━━━━━━━━━━━━━
            • 3+ Replicas
            • GPU: 4x A100 each
            • Model Sharding"]
        end
        subgraph R1_Data["Data Layer"]
            R1_Postgres["PostgreSQL Cluster
            ━━━━━━━━━━━━━━━━
            • Primary + 2 Standbys
            • CloudNativePG"]
            R1_Valkey["Valkey Cluster
            ━━━━━━━━━━━━━━━━
            • 6 Nodes (3+3)
            • Sharded Cache"]
            R1_Longhorn["Longhorn Storage
            ━━━━━━━━━━━━━━━━
            • 5+ Replicas
            • Distributed Block"]
            R1_S3["S3-Compatible Storage
            ━━━━━━━━━━━━━━━━
            • MinIO / AWS S3
            • Multi-region Replication"]
        end
        subgraph R1_ML["ML Pipeline"]
            R1_DataJuicer["Data-Juicer Workers
            ━━━━━━━━━━━━━━━━
            • 3+ Replicas
            • Queue-based"]
            R1_Trainer["Training Cluster
            ━━━━━━━━━━━━━━━━
            • 4x GPU Nodes
            • Multi-GPU Training"]
        end
    end

    subgraph Region2["Region 2: Active-Active"]
        R2_Edge["Edge Layer
        ━━━━━━━━━━━━━━━━
        • Traefik Fleet"]
        R2_App["Application Layer
        ━━━━━━━━━━━━━━━━
        • Odoo: 5+ Replicas
        • LangGraph: 5+ Replicas
        • NVIDIA Dynamo: 3+ Replicas"]
        R2_Data["Data Layer
        ━━━━━━━━━━━━━━━━
        • PostgreSQL (Replica)
        • Valkey Cluster
        • S3 Replication"]
    end

    CDN --> R1_Traefik
    CDN --> R2_Edge
    R1_Traefik --> R1_Odoo
    R1_Traefik --> R1_LangGraph
    R1_Traefik --> R1_Dynamo
    R1_Odoo --> R1_Postgres
    R1_Odoo --> R1_Valkey
    R1_LangGraph --> R1_Postgres
    R1_LangGraph --> R1_Dynamo
    R1_Dynamo --> R1_Longhorn

```

### Scaling Dimensions


| Dimension | Single VM | Small K8s (3-5) | Medium K8s (10-20) | Large K8s (50+) | Global |
|---------|-------------|---------|-------------|---------|-------------|
| Nodes | 1 | 3-5 | 10-20 | 50+ | 150+ |
| GPUs | 1-4 | 4-16 | 16-64 | 64-256 | 256-1000+ |
| Users | 100 | 100-500 | 500-5,000 | 5,000-50,000 | 50,000+ |
| Odoo Replicas | 1 | 3 | 5 | 10 | 15+ |
| LangGraph Replicas | 1 | 3 | 5 | 10 | 15+ |
| GPU Scheduling | None | KAI Scheduler | KAI Scheduler | KAI Scheduler | KAI Scheduler |
| Observability | Prometheus/Grafana | +Grove | +Grove | +Grove | +Grove |
| Availability | 99.0% | 99.5% | 99.9% | 99.95% | 99.99% |



### Self-Improving AI Loop

The platform continuously learns from user interactions and improves its models. This closed-loop system is the engine of NETTRADES’ self-improvement capability.

> **The expert loop is core to NETTRADES** (ADR-039).
> 1. An AI answer can be reviewed by an expert, or the question handed to a
>    human (Ask Someone).
> 2. The experts' corrections and answers become your organisation's own
>    training and evaluation data.
> 3. Your model improves, but only after passing an **evaluation gate**: it
>    must beat the current version on your experts' held-out answers without
>    regressing elsewhere.
>
> Each improvement is a new named model version that can be rolled back.
> Your data trains only your models unless you opt in. The diagram below
> shows the current **Odoo prototype**. The loop is being rebuilt on the
> Coordinator:
> - **M3:** review;
> - **M4:** fine-tuning and the evaluation gate;
> - **M6:** outside experts through the HUB.
>
> See [docs/developer/architecture.md §10a](architecture.md#10a-the-expert-loop-adr-039).

```mermaid

graph TD
    subgraph Monitor["1. MONITOR (nettrades_data_collection)"]
        A1["User Interactions"] --> A2["LangGraph Agents"]
        A2 --> A3["data.episode"]
        A3 --> A4["Quality Score"]
        A3 --> A5["Edge Case Detection"]
    end

    subgraph Analyze["2. ANALYZE (nettrades_trigger)"]
        B1["Trigger Evaluation"] --> B2{"Quality Drop?"}
        B2 -->|Yes| B3["Trigger Fired"]
        B2 -->|No| B4{"Data Volume?"}
        B4 -->|Yes| B3
        B4 -->|No| B5["Wait"]
    end

    subgraph Plan["3. PLAN (nettrades_loop)"]
        C1["Create Training Job"] --> C2["llm_training.dataset"]
        C2 --> C3["llm_training.job"]
        C3 --> C4["NVIDIA Dynamo Training"]
    end

    subgraph Execute["4. EXECUTE (nettrades_loop)"]
        D1["Model Validation"] --> D2["A/B Test"]
        D2 -->|Pass| D3["Deploy Model"]
        D2 -->|Fail| D4["Rollback"]
        D3 --> D5["Update LangGraph Agents"]
        D5 --> D6["Monitor Performance"]
    end

    Monitor --> Analyze --> Plan --> Execute
    Execute -->|"Feedback Loop"| Monitor

```

### LangGraph Agent State Machine (Simplified)

For Agentic AI, NETTRADES uses LangGraph. For regulated fields like Medical or Legal the Agents take extra care. The LangGraph supervisor orchestrates all sub-agents, incorporating bridge routing and self-improvement hooks. 

```mermaid

graph TD
    START([Start]) --> CLASSIFY["classify\n━━━━━━━━━━━━━━━━\nIntent Classification"]
    CLASSIFY --> MEDICAL["medical_screening\n━━━━━━━━━━━━━━━━\nClinical/Legal Screening"]
    MEDICAL -->|"screening_done = True"| CONNECTOR["connector-gateway\n━━━━━━━━━━━━━━━━\nOdoo / external systems"]
    BRIDGE -->|"inference track chosen"| ROUTE
    ROUTE["route\n━━━━━━━━━━━━━━━━\nIntent Router"] --> POST["post_process\n━━━━━━━━━━━━━━━━\nSelf-Improving Loop"]
    POST --> END([End])
    MEDICAL -->|"screening_done = False"| MEDICAL

```

### CI/CD Pipeline

The platform uses Forgejo Actions for CI and Argo CD for GitOps deployment on Kubernetes.

```mermaid

flowchart LR
    subgraph Dev["Developer Workstation"]
        Code["Write Code"]
        Commit["git commit & push"]
    end

    subgraph Forgejo["Forgejo (Self-Hosted Git)"]
        Repo["Repository"]
        Actions["Forgejo Actions"]
    end

    subgraph Registry["Container Registry"]
        Images["Stored Images"]
    end

    subgraph GitOps["GitOps (Argo CD)"]
        Manifests["K8s Manifests"]
        ArgoCD["Argo CD"]
    end

    subgraph K8s["Kubernetes Cluster"]
        Pods["Running Pods"]
    end

    Code --> Commit
    Commit -->|"git push"| Repo
    Repo -->|"Triggers"| Actions
    Actions -->|"Build & Push"| Registry
    Repo -->|"Stores"| Manifests
    ArgoCD -->|"Pulls"| Manifests
    ArgoCD -->|"Pulls"| Registry
    ArgoCD -->|"Deploys"| Pods

```

## User Workflow: NETTRADES Platform




### 1. Detailed Ask Someone Workflow

```mermaid
graph TD
    START([User Requests Help]) --> A[Ask Someone Module]

    A --> B[Select Professional Field]
    B --> C[Describe Question / Problem]
    C --> D[Set Budget / Timeframe]

    D --> E[Search Experts]
    E --> F{Expert Available?}

    F -->|Yes| G[Display Expert Profiles]
    F -->|No| H[Route to Hub]
    H --> I[Search Global Experts]
    I --> G

    G --> J[User Selects Expert]
    J --> K[Create Escrow Hold]
    K --> L[Payment Processing]
    L --> M[Payment Confirmed]

    M --> N[Start Consultation Session]
    N --> O[Chat / Video / Document Sharing]
    O --> P[Expert Provides Answer]

    P --> Q{User Satisfied?}
    Q -->|Yes| R[Release Payment to Expert]
    Q -->|No| S[Dispute Resolution]

    R --> T[Session Complete]
    T --> U[User Rates Expert]
    U --> V[Expert Reputation Updated]
    V --> W[Good Answer Vote?]

    W -->|Yes| X[Vote Recorded in nettrades_good_answer]
    W -->|No| Y[Session Ends]

    X --> Z[Reputation Decay Applied]
    Z --> AA[Karma Updated]
    AA --> AB{Qualification Threshold?}
    AB -->|Yes| AC[User Qualified as Expert]
    AB -->|No| AD[Continue]

    S --> AE[Admin Review]
    AE --> AF{Resolved?}
    AF -->|Yes| AG[Payment Released/Refunded]
    AF -->|No| AH[Escalated]

    AC --> AI[Expert Marketplace Expanded]

```

### 2. Good Answer Voting Workflow

```mermaid
graph TD
    START([User Receives Answer]) --> A[Review Answer Quality]

    A --> B{Good Answer?}
    B -->|Yes| C[Click Good Answer Button]
    B -->|No| D[Skip / Report]

    C --> E[Vote Recorded]
    E --> F[Answer Score Updated]
    F --> G[Answerer Karma Increased]

    G --> H{Threshold Met?}
    H -->|Yes| I[Answerer Qualified]
    H -->|No| J[Continue]

    I --> K[Autonomous Administration Check]
    K --> L[Reputation Decay Applied]
    L --> M[Vote Processed for AI Training]

    M --> N[data.episode Created]
    N --> O[data.annotation Created]
    O --> P[Quality Score Calculated]

    P --> Q{Score > Threshold?}
    Q -->|Yes| R[Episode Marked as Qualified]
    Q -->|No| S[Episode Rejected]

    R --> T[Dataset Prepared]
    T --> U[Fine-Tuning Pipeline Triggered]
    U --> V[Unsloth/Axolotl Training]
    V --> W[Model Improved]

    W --> X[Deploy to LangGraph Agents]
    X --> Y[Self-Improving Loop Continues]

    Y --> Z[Monitor Performance]
    Z --> AA[Edge Case Detection]
    AA --> AB[New Triggers Identified]
    AB --> AC[New Cycle]
```

### 3. Distributed GPU Functionality Workflow

```mermaid
graph TD
    START([GPU Request]) --> A{Request Type?}

    A -->|Inference| B[NVIDIA Dynamo Inference Request]
    A -->|Training| C[Fine-Tuning Job]
    A -->|GPU Sharing| D[GPU Marketplace]

    B --> E{Local GPU Available?}
    C --> E

    E -->|Yes| F[Process Locally]
    E -->|No| G[Check GPU Overflow]
    G --> H{Overflow Enabled?}

    H -->|Yes| I[Route to Hub]
    H -->|No| J[Queue Request]
    I --> K[Global GPU Marketplace]

    K --> L[Allocate GPU Resources]
    L --> M[Run Inference/Training]
    M --> N[Return Results]

    D --> O[User Shares GPU]
    O --> P[GPU Registered]
    P --> Q[GPU Health Watchdog]
    Q --> R[GPU Available for Others]

    R --> S[User Earns Tokens]
    S --> T[Token Balance Updated]
    T --> U[Spend Tokens on Inference/Training]

    F --> V[GPU Utilisation Updated]
    V --> W[Autonomous Administration]
    W --> X[Utilisation Alerts]
    X --> Y[Scaling Recommendations]

    Y --> Z[GPU Cluster Management]
    Z --> AA[Add/Remove Nodes]
    AA --> AB[Cluster Scaled]
```

### 4. Self-Improving Loop with GPU Integration

```mermaid
graph TD
    subgraph Monitor["1. MONITOR (nettrades_data_collection)"]
        A1["User Interactions"] --> A2["Good Answer Votes"]
        A1 --> A3["Ask Someone Sessions"]
        A1 --> A4["LangGraph Agent Interactions"]
        A2 --> A5["data.episode"]
        A3 --> A5
        A4 --> A5
        A5 --> A6["Quality Score"]
        A5 --> A7["Edge Case Detection"]
    end

    subgraph Analyze["2. ANALYZE (nettrades_trigger)"]
        B1["Trigger Evaluation"] --> B2{"Quality Drop?"}
        B2 -->|Yes| B3["Trigger Fired"]
        B2 -->|No| B4{"Data Volume?"}
        B4 -->|Yes| B3
        B4 -->|No| B5["Wait"]
        B3 --> B6["Create Training Job"]
    end

    subgraph Plan["3. PLAN (nettrades_loop)"]
        C1["llm_training.dataset"] --> C2["llm_training.job"]
        C2 --> C3{"Local GPU Available?"}
        C3 -->|Yes| C4["Local NVIDIA Dynamo Training"]
        C3 -->|No| C5["Route to Hub"]
        C5 --> C6["Global GPU Marketplace"]
        C6 --> C7["Distributed Training"]
        C4 --> C8["Unsloth/Axolotl"]
        C7 --> C8
        C8 --> C9["Model Fine-Tuned"]
    end

    subgraph Execute["4. EXECUTE (nettrades_loop)"]
        D1["Model Validation"] --> D2["A/B Test"]
        D2 -->|Pass| D3["Deploy Model"]
        D2 -->|Fail| D4["Rollback"]
        D3 --> D5["Update LangGraph Agents"]
        D5 --> D6["Monitor Performance"]
        D6 --> D7["GPU Utilisation"]
        D7 --> D8["Autonomous Scaling"]
    end

    Monitor --> Analyze --> Plan --> Execute
    Execute -->|"Feedback Loop"| Monitor
```

### 5. Complete System Workflow with All Components

```mermaid
graph TB
    subgraph UserLayer["User Layer"]
        U1["Company / Employer"]
        U3["Expert / Professional"]
        U5["System Administrator"]
    end

    subgraph FrontendLayer["Frontend Layer"]
        F1["Odoo CE Admin / Portal"]
        F2["NETTRADES Launcher"]
        F3["AI Chatbot UI"]
        F4["VS Code Extension"]
        F5["REST API / GraphQL"]
    end

    subgraph OrchestrationLayer["Orchestration Layer (LangGraph)"]
        O1["Supervisor Agent"]
        O5["GPU Management Agent"]
        O6["Vision Agent"]
        O7["Action Agent"]
        O8["MCP-Odoo Bridge"]
    end

    subgraph BridgeLayer["Bridge Layer"]
        Connector["connector-gateway (retired nettrades_bridge)"]
        B2["Local Brain Routing"]
        B3["Remote Brain Routing"]
        B4["GPU Overflow Detection"]
    end

    subgraph CoreModules["Core Odoo Modules"]
        C1["nettrades_core"]
        C2["nettrades_good_answer"]
        C3["nettrades_ask_someone"]
        C4["nettrades_gpu_admin"]
        C5["nettrades_NVIDIA Dynamo_adapter"]
        C6["nettrades_queue"]
        C7["nettrades_notifications"]
        C10["nettrades_chatbot"]
    end

    subgraph SelfImprovingModules["Self-Improving Modules"]
        S1["nettrades_data_collection"]
        S2["nettrades_trigger"]
        S3["nettrades_loop"]
        S4["nettrades_self_improving_config"]
    end

    subgraph TrainingLayer["Training & Inference Layer"]
        T1["NVIDIA Dynamo"]
        T2["GPU Workers (vLLM)"]
        T3["GPU Workers (llama.cpp)"]
        T4["Unsloth / Axolotl"]
        T5["llm_training"]
        T6["External LLM APIs"]
    end

    subgraph DataLayer["Data Layer"]
        D1["PostgreSQL + pgvector"]
        D2["Valkey 8"]
        D3["MinIO / S3"]
    end

    subgraph Infrastructure["Infrastructure Layer"]
        I1["Kubernetes (Talos Linux)"]
        I2["Cilium CNI"]
        I3["Longhorn Storage"]
        I4["MetalLB"]
        I5["cert-manager"]
        I6["CloudNativePG"]
        I7["NVIDIA GPU Operator"]
        I8["KubeRay"]
    end

    subgraph GitOpsLayer["GitOps Layer"]
        G1["Forgejo"]
        G2["Argo CD"]
    end

    subgraph MonitoringLayer["Monitoring Layer"]
        M1["Prometheus"]
        M2["Grafana"]
    end

    UserLayer --> FrontendLayer
    FrontendLayer --> OrchestrationLayer
    OrchestrationLayer --> BridgeLayer
    BridgeLayer --> CoreModules
    OrchestrationLayer --> SelfImprovingModules
    SelfImprovingModules --> TrainingLayer
    TrainingLayer --> CoreModules
    CoreModules --> DataLayer
    Infrastructure --> CoreModules
    Infrastructure --> DataLayer
    GitOpsLayer --> Infrastructure
    MonitoringLayer --> Infrastructure
    MonitoringLayer --> TrainingLayer
```

### 6. Key Workflow Sequences
#### 6.1 Ask Someone Flow

```mermaid
sequenceDiagram
    participant User
    participant Portal as Odoo Portal
    participant Ask as nettrades_ask_someone
    participant Connector as connector-gateway
    participant Expert
    participant Payment
    participant NVIDIA Dynamo

    User->>Portal: Request help
    Portal->>Ask: Create consultation request
    Ask->>Bridge: Route request
    Bridge->>Expert: Search local experts
    alt Expert Found
        Expert-->>Bridge: Available
        Bridge-->>Ask: Expert found
    else No Expert
        Bridge->>Hub: Search global experts
        Hub-->>Bridge: Expert found
        Bridge-->>Ask: Expert found
    end
    Ask->>Payment: Create escrow hold
    Payment-->>Ask: Hold confirmed
    Ask->>Expert: Notify assignment
    Expert-->>User: Start session
    User-->>Expert: Provide details
    Expert-->>User: Provide answer
    User->>Ask: Rate answer
    Ask->>Payment: Release payment
    Ask->>NVIDIA Dynamo: Record for training
```


#### 6.2 GPU Sharing & Inference Flow

```mermaid
sequenceDiagram
    participant User
    participant Portal as Odoo Portal
    participant GPU as nettrades_gpu_admin
    participant Adapter as nettrades_gpustack_adapter
    participant Connector as connector-gateway
    participant NVIDIA Dynamo
    participant Token

    User->>Portal: Share GPU
    Portal->>GPU: Register GPU
    GPU->>Adapter: Sync with NVIDIA Dynamo
    Adapter->>NVIDIA Dynamo: Register node
    NVIDIA Dynamo-->>Adapter: Node registered
    Adapter-->>GPU: Node confirmed
    GPU->>Token: Earn tokens
    Token-->>User: Tokens added

    User->>Portal: Request inference
    Portal->>Bridge: Route request
    Bridge->>GPU: Check local capacity
    alt Local Capacity Available
        GPU->>Adapter: Run inference
        Adapter->>NVIDIA Dynamo: Execute
        NVIDIA Dynamo-->>Adapter: Result
    else No Capacity
        Bridge->>NVIDIA Dynamo: Route to hub
        NVIDIA Dynamo-->>Bridge: Result
    end
    Bridge-->>User: Return result
```

#### 6.3 Good Answer Flow

```mermaid
sequenceDiagram
    participant User
    participant Portal
    participant Vote
    participant Core
    participant Data
    participant Trigger
    participant Trainer
    participant GPU

    User->>Portal: Views answer
    Portal->>User: Displays answer
    User->>Portal: Clicks "Good Answer"
    Portal->>Vote: Submit vote
    Vote->>Vote: Validate & record
    Vote->>Core: Update Karma
    Core-->>Vote: Karma updated
    Vote->>Data: Create episode
    Data->>Data: Calculate quality
    Data->>Trigger: Check triggers
    Trigger->>Trigger: Evaluate quality
    Trigger->>Data: Mark episode
    Trigger->>Trainer: Start improvement
    Trainer->>GPU: Submit training
    GPU-->>Trainer: Training done
    Trainer->>Portal: Deploy new model
```

```mermaid

graph TB
    START([User views answer]) --> A[Portal displays answer]
    A --> B[User clicks Good Answer button]
    B --> C[Portal submits vote]

    C --> D[Vote Module validates user]
    D --> E[Vote Module checks for duplicates]
    E --> F[Vote Module records vote]

    F --> G[Update Karma in Core Module]
    G --> H[Core Module recalculates reputation]
    H --> I[Karma updated]

    I --> J[Create data.episode in Data Module]
    J --> K[Data Module calculates quality_score]

    K --> L[Trigger Module checks triggers]
    L --> M{Trigger Module evaluates quality}

    M -->|Quality Good| N[Mark episode as qualified]
    M -->|Quality Poor| O[Mark episode as rejected]

    N --> P[Trigger Module starts self-improvement loop]
    P --> Q[Loop Module prepares training dataset]
    Q --> R[Loop Module submits fine-tuning job]

    R --> S[NVIDIA Dynamo allocates GPU resources]
    S --> T[NVIDIA Dynamo runs Unsloth/Axolotl training]
    T --> U[NVIDIA Dynamo validates model]

    U --> V[Loop Module A/B tests new model]
    V --> W{Model improved?}

    W -->|Yes| X[Loop Module deploys improved model]
    W -->|No| Y[Loop Module rolls back]

    X --> Z[Portal displays improved responses]
    O --> END1([End - Rejected])
    Y --> END2([End - Rollback])

    style START fill:#4CAF50,color:white
    style END1 fill:#f44336,color:white
    style END2 fill:#ff9800,color:black
    style M fill:#2196F3,color:white
    style W fill:#2196F3,color:white

```

## 7. File Locations Summary

| Component | File Path |
|---------|-------------|
| Supervisor Agent | src/core/supervisor.py |
| Self-Improving Integration | src/core/self_improving_integration.py |
| Recruitment Agent | src/core/agents/recruitment_agent.py |
| Freelance Agent | src/core/agents/freelance_agent.py |
| Lead Gen Agent | src/core/agents/lead_gen_agent.py |
| GPU Management Agent | src/core/agents/gpu_management_agent.py |
| Vision Agent | src/core/agents/vision_agent.py |
| Action Agent | src/core/agents/action_agent.py |
| Ask Someone | odoo-modules/nettrades_ask_someone/models/ |
| Good Answer | odoo-modules/nettrades_good_answer/models/ |
| GPU Admin | odoo-modules/nettrades_gpu_admin/models/ |
| NVIDIA Dynamo Adapter | odoo-modules/nettrades_NVIDIA Dynamo_adapter/models/ |
| Data Collection | odoo-modules/nettrades_data_collection/models/ |
| Trigger | odoo-modules/nettrades_trigger/models/ |
| Loop | odoo-modules/nettrades_loop/models/ |
| Self-Improving Config | odoo-modules/nettrades_self_improving_config/models/ |
| Retired bridge | odoo-modules/nettrades_bridge/models/ (retired — not current) |

## 8. Summary of Workflows

| Workflow | Key Modules  | Key Features |
|---------|----------|-------------|
| `Ask Someone` | `nettrades_ask_someone, Stripe` | Expert consultation, escrow payments, reputation |
| `Good Answer Voting` | `nettrades_good_answer, nettrades_core, nettrades_data_collection` | User feedback, karma, qualification |
| `GPU Sharing` | `nettrades_gpu_admin, nettrades_gpustack_adapter, NVIDIA Dynamo` | GPU marketplace, token economy |
| `Self-Improving Loop` | `nettrades_data_collection, nettrades_trigger, nettrades_loop` | Continuous learning, fine-tuning, deployment |
| `Agent Routing` | `connector-gateway (odoo-proxy + MCP), LangGraph Agents` | Odoo / external-system routing; Coordinator-owned failover |





#### Step-by-Step flow

| Step | From | To | Description |
|---------|--------|---------|-------------|
| 1 | User | Traefik | User request enters via browser, mobile, chat, VS Code, or API. |
| 2 | Traefik | Coordinator (LangGraph / FastAPI) | Traefik routes requests to the Coordinator with SSL termination. If Odoo is deployed as an optional connector, it is reached via `odoo-proxy`, not directly. |
| 3 | Odoo | Custom Odoo Modules | Odoo processes business logic via custom modules. |
| 4 | Odoo | OCA queue_job | Long-running tasks are queued. |
| 5 | Odoo | OCA payment_stripe | Payment processing for expert consultations. |
| 6 | Odoo | MCP-Odoo Bridge | Odoo communicates with LangGraph via the bridge. |
| 7 | MCP-Odoo Bridge | Supervisor Agent | The bridge forwards to the supervisor for intent classification. |
| 8 | Supervisor | Sub-Agents | Supervisor routes to specialised sub-agents (Recruitment, Freelance, GPU Management, Vision, Action). |
| 9 | Sub-Agents | Coordinator routing | Sub-agents use Coordinator routing for local vs remote. |
| 10 | Coordinator | Local Brain | If local processing is chosen, the request is processed by local LangGraph agents. |
| 11 | Coordinator | Remote Brain | If remote processing is chosen, the request is forwarded to NETTRADES.AI. |
| 12 | Coordinator | NVIDIA Dynamo | If local GPU capacity is exceeded, requests overflow to NVIDIA Dynamo. |
| 13 | Odoo | nettrades_data_collection | All interactions are recorded as data episodes. |
| 14 | data_collection | nettrades_trigger | Trigger module evaluates quality scores and data volume. |
| 15 | nettrades_trigger | nettrades_loop | If triggers fire, the loop initiates self-improvement. |
| 16 | nettrades_loop | llm_training | Training jobs are prepared and submitted. |
| 17 | llm_training | NVIDIA Dynamo | Training jobs are executed on NVIDIA Dynamo. |
| 18 | NVIDIA Dynamo | GPU Workers (vLLM) | Inference workloads run on vLLM. |
| 19 | NVIDIA Dynamo | Fine-Tune (Unsloth/Axolotl) | Fine-tuning runs on Unsloth/Axolotl. |
| 20 | NVIDIA Dynamo | External LLM APIs | Optionally route to external providers. |
| 21 | Odoo | PostgreSQL + pgvector | All transaction data and embeddings are persisted. |
| 22 | Odoo | Valkey 8 | Session caching and rate limiting. |
| 23 | Odoo | MinIO / S3 | File attachments and model artifacts are stored. |
| 24 | NVIDIA Dynamo | PostgreSQL + pgvector | Embeddings and training metadata are stored. |
| 25 | Kubernetes | All Services | All services run as Kubernetes pods. |
| 26 | Cilium | Kubernetes | Cilium provides eBPF networking. |
| 27 | Longhorn | PostgreSQL | Longhorn provides persistent block storage. |
| 28 | MetalLB | Traefik | MetalLB provides load balancing for Traefik. |
| 29 | cert-manager | Traefik | Automates TLS certificate provisioning. |
| 30 | CloudNativePG | PostgreSQL | Manages PostgreSQL clustering and failover. |
| 31 | NVIDIA GPU Operator | NVIDIA Dynamo | Provisions and manages GPU resources. |
| 32 | KubeRay | NVIDIA Dynamo | Enables distributed training via Ray. |
| 33 | Forgejo | Argo CD | Git repository triggers Argo CD for GitOps. |
| 34 | Argo CD | Kubernetes | Argo CD syncs manifests and applies changes. |
| 35 | Prometheus | Odoo, NVIDIA Dynamo, PostgreSQL | Scrapes metrics from all services. |
| 36 | Grafana | Prometheus | Visualises metrics on dashboards. |
| 37 | WireGuard | Kubernetes | Provides secure VPN access. |
| 38 | gVisor | Containers | Sandboxes containers for enhanced security. |



#### Summary of Flow Paths


| Path | Steps | Description |
|---------|-------------|-------------|
|` User → Local Processing` |	1-3, 6-10 |	User request → Odoo → LangGraph → Local Brain |
|` User → Remote Processing` |	1-3, 6-9, 11 |	User request → Odoo → LangGraph → Remote Brain |
|` Self-Improving Loop` | 13-17, 19 |	User interaction → data_episode → trigger → loop → fine-tuning |
|` GPU Inference` | 12, 18, 20 |	Bridge → NVIDIA Dynamo → vLLM / External APIs |
|` Data Persistence` | 21-24 |	Odoo → PostgreSQL, Valkey, MinIO; NVIDIA Dynamo → PostgreSQL |
