# Logical Solution Architecture Diagram

> **Status (ADR-043).** This page describes an earlier design, with Odoo in the middle. The
> platform's core is leaving Odoo: the Coordinator keeps its own data, and Odoo
> becomes one of the business systems it can connect to. The current design is
> in [Architecture](architecture.md); the steps are in the
> [Odoo exit plan](odoo-exit-plan.md).

## 1. Overview

The NETTRADES platform is a self-improving, agentic AI system built on Odoo 19 CE, LangGraph, and NVIDIA dynamo. It connects companies, freelancers, job-seekers, researchers, partners, and customers through a three-tier Coordinator/NODE architecture with a unique GPU marketplace and closed-loop self-improvement.

The platform is designed for **autonomous enterprise operations** where AI agents handle recruitment, freelancing, GPU management, and business operations, continuously learning and improving from user interactions.

```mermaid

flowchart TD
    %% ========================================================================
    %% 1. EXTERNAL CLIENTS & ACCESS LAYER
    %% ========================================================================
    subgraph AccessLayer["🌐 External Access & Clients"]
        Browser["Web Browser (PWA)
        ━━━━━━━━━━━━━━━
        • Odoo Website / Discuss / Chat
        • Service Worker (offline support)
        • Progressive Web App manifest"]
        APIClient["External API Client
        ━━━━━━━━━━━━━━━
        • REST / JSON-RPC consumers
        • Third-party job board scrapers
        • Partner integrations"]
        RoboticClient["Robotic / Edge Client
        ━━━━━━━━━━━━━━━
        • ROS 2 nodes
        • MCP-Robotics bridge
        • IoT sensor data ingestion"]
        MobileApp["Mobile App
        ━━━━━━━━━━━━━━━
        • React Native / Flutter
        • Push notifications
        • Offline-first sync"]
    end

    %% ========================================================================
    %% 2. API GATEWAY & EDGE SECURITY
    %% ========================================================================
    subgraph Gateway["🔒 API Gateway & Edge (Traefik)"]
        TLSTerm["TLS Termination
        ━━━━━━━━━━━━━━━
        • Let's Encrypt Auto-Cert
        • HTTP/2 & WebSocket support
        • mTLS for internal services"]
        AuthZ["Authentication / Authorization
        ━━━━━━━━━━━━━━━
        • JWT Bearer token validation
        • OAuth2 / OpenID Connect proxy
        • API key management"]
        RateLimit["Rate Limiting & Routing
        ━━━━━━━━━━━━━━━
        • Path-based routing
        • Request throttling per tenant
        • Circuit breaker patterns"]
        WAF["Web Application Firewall
        ━━━━━━━━━━━━━━━
        • SQL injection prevention
        • XSS protection
        • DDoS mitigation"]
    end

    %% ========================================================================
    %% 3. APPLICATION SERVICES LAYER (BACKEND LOGIC)
    %% ========================================================================
    subgraph ApplicationLayer["⚙️ Application Services Layer"]
        direction TB

        subgraph OdooServer["Odoo 19 CE Application Server (Python)"]
            WebController["Web Controllers
            ━━━━━━━━━━━━━━━
            • /website, /forum, /shop
            • /ask_someone, /jobs
            • /freelance, /research"]
            APIController["JSON-RPC API Controllers
            ━━━━━━━━━━━━━━━
            • /api/v1/gpu/register
            • /api/v1/dataset/export
            • /api/v1/chatbot/invoke
            • /api/v1/bridge/route"]
            subgraph OdooModels["Odoo ORM Models (Business Logic)"]
                CoreModel["nettrades.core
                ━━━━━━━━━━━━━━━
                • Field qualification rules
                • Voting weight config
                • Auto-qualification by karma
                • Worker agent configuration"]
                GoodAnswer["nettrades.good_answer
                ━━━━━━━━━━━━━━━
                • Vote collection
                • Reputation decay (1% daily)
                • FT dataset eligibility
                • Quality scoring"]
                GPUAdmin["nettrades.gpu_admin
                ━━━━━━━━━━━━━━━
                • GPU node registry
                • TEE/Edge device metadata
                • Pool assignment (public/internal)
                • Utilisation monitoring"]
                JobMatching["nettrades.job_matching
                ━━━━━━━━━━━━━━━
                • CV parsing & scoring
                • Candidate shortlist generation
                • Skill extraction"]
                Proposals["nettrades.proposals
                ━━━━━━━━━━━━━━━
                • Freelancer skills matching
                • Rate suggestions
                • Proposal lifecycle"]
                LeadScoring["nettrades.lead_scoring
                ━━━━━━━━━━━━━━━
                • Lead generation from external feeds
                • Quality scoring
                • Conversion tracking"]
                AskSomeone["nettrades.ask_someone
                ━━━━━━━━━━━━━━━
                • Expert consultation sessions
                • Stripe escrow management
                • Session billing"]
                Chatbot["nettrades.chatbot
                ━━━━━━━━━━━━━━━
                • Conversation session state
                • AI response generation
                • Context management"]
                ConnectorModel["connector-gateway
                ━━━━━━━━━━━━━━━
                • Coordinator/NODE routing
                • Local ↔ Remote brain routing
                • GPU overflow detection
                • Intent-based routing
                • Usage logging"]
                DataCollectionModel["nettrades.data_collection
                ━━━━━━━━━━━━━━━
                • data.episode (interaction records)
                • data.annotation (human feedback)
                • data.dataset (training datasets)
                • Edge case detection"]
                TriggerModel["nettrades.trigger
                ━━━━━━━━━━━━━━━
                • trigger.config (conditions)
                • Quality score triggers
                • Data volume triggers
                • Cron evaluation"]
                LoopModel["nettrades.loop
                ━━━━━━━━━━━━━━━
                • self_improving.loop (cycles)
                • Training orchestration
                • Model deployment tracking
                • Performance metrics"]
                SelfImprovingConfigModel["nettrades.self_improving_config
                ━━━━━━━━━━━━━━━
                • Loop enable/disable
                • Quality threshold configuration
                • A/B testing settings
                • Auto-deploy/rollback settings"]
                FairnessModel["nettrades.fairness
                ━━━━━━━━━━━━━━━
                • AI fairness monitoring
                • Bias detection
                • Rationality checks"]
                NotificationsModel["nettrades.notifications
                ━━━━━━━━━━━━━━━
                • Real-time alerts
                • Email notifications
                • In-app notifications"]
            end
        end

        subgraph LangGraphLayer["🤖 LangGraph Agent Orchestration"]
            Supervisor["Supervisor Agent
            ━━━━━━━━━━━━━━━
            • Intent classification (LLM)
            • Medical/Legal screening (multi-turn)
            • Connector routing (odoo-proxy + MCP)
            • Self-improving loop integration
            • Error handling & retry"]
            subgraph SubAgents["Sub-Agents"]
                RecruitmentAgent["Recruitment Agent
                ━━━━━━━━━━━━━━━
                • fetch_job()
                • search_candidates()
                • rank_candidates()
                • create_leads()"]
                FreelanceAgent["Freelance Agent
                ━━━━━━━━━━━━━━━
                • fetch_project()
                • search_freelancers()
                • rank_freelancers()
                • create_matches()"]
                LeadGenAgent["Lead Generation Agent
                ━━━━━━━━━━━━━━━
                • fetch_source()
                • generate_leads()
                • create_leads()"]
                GPUManagementAgent["GPU Management Agent
                ━━━━━━━━━━━━━━━
                • fetch_cluster()
                • check_health()
                • generate_recommendations()"]
                VisionAgent["Vision Agent
                ━━━━━━━━━━━━━━━
                • load_image()
                • process_vlm()
                • detect_edge_case()
                • record_for_training()"]
                ActionAgent["Action Agent
                ━━━━━━━━━━━━━━━
                • plan_action()
                • dispatch_action()
                • ROS 2 integration"]
            end
            MCPBridge["MCP-Odoo Bridge
            ━━━━━━━━━━━━━━━
            • Tool execution
            • Data access
            • Odoo ORM integration
            • Authentication"]
        end
    end

    %% ========================================================================
    %% 4. SELF-IMPROVING SYSTEM LAYER
    %% ========================================================================
    subgraph SelfImprovingLayer["🔄 Self-Improving System Layer"]
        direction TB

        subgraph MonitorPhase["Monitor Phase (nettrades_data_collection)"]
            EpisodeCollector["Episode Collector
            ━━━━━━━━━━━━━━━
            • Collects LangGraph agent interactions
            • Stores input → output → feedback
            • Edge case detection"]
            FeedbackAggregator["Feedback Aggregator
            ━━━━━━━━━━━━━━━
            • Aggregates 'Good Answer' votes
            • Integrates expert annotations
            • Quality scoring"]
        end

        subgraph AnalyzePhase["Analyze Phase (nettrades_trigger)"]
            TriggerEvaluator["Trigger Evaluator
            ━━━━━━━━━━━━━━━
            • Evaluates quality thresholds
            • Detects performance degradation
            • Identifies data volume triggers"]
        end

        subgraph PlanExecutePhase["Plan + Execute Phases (nettrades_loop)"]
            TrainingOrchestrator["Training Orchestrator
            ━━━━━━━━━━━━━━━
            • Creates llm_training jobs
            • Submits to NVIDIA dynamo
            • Monitors training progress"]
            DeploymentManager["Deployment Manager
            ━━━━━━━━━━━━━━━
            • Deploys fine-tuned models
            • A/B testing
            • Automatic rollback"]
        end

        subgraph ConfigLayer["Configuration Layer (nettrades_self_improving_config)"]
            AdminSettings["Administration Settings
            ━━━━━━━━━━━━━━━
            • Loop enable/disable
            • Quality thresholds
            • A/B traffic split
            • Auto-deploy settings"]
        end

        MonitorPhase --> AnalyzePhase --> PlanExecutePhase --> ConfigLayer
        ConfigLayer --> MonitorPhase
    end

    %% ========================================================================
    %% 5. AI INFERENCE & TRAINING LAYER
    %% ========================================================================
    subgraph TrainingLayer["🧠 AI Inference & Training Layer"]
        NVIDIAdynamo["NVIDIA dynamo Server
        ━━━━━━━━━━━━━━━
        • Cluster management
        • Resource scheduling
        • Health monitoring
        • OpenAI-compatible API"]
        Workers["GPU Workers
        ━━━━━━━━━━━━━━━
        • vLLM (high-throughput inference)
        • llama.cpp (local models)
        • SGLang (structured generation)
        • Ascend MindIE"]
        FineTune["Fine-Tuning Jobs
        ━━━━━━━━━━━━━━━
        • Unsloth (2x faster, 70% less memory)
        • Axolotl (configurable training)
        • Dataset management
        • Job orchestration"]
        External["External LLM APIs
        ━━━━━━━━━━━━━━━
        • OpenAI (GPT-4, GPT-4o)
        • Anthropic (Claude 3.5/3.7)
        • Ollama (Local deployment)
        • Replicate"]
        TrainingMgmt["llm_training
        ━━━━━━━━━━━━━━━
        • Dataset management
        • Training job orchestration
        • Model lifecycle
        • Cost tracking"]
    end

    %% ========================================================================
    %% 6. DATA LAYER
    %% ========================================================================
    subgraph DataLayer["💾 Data Layer"]
        PG["PostgreSQL 16 + pgvector
        ━━━━━━━━━━━━━━━
        • Structured data (Odoo ORM)
        • Vector embeddings (pgvector)
        • LangGraph checkpoints
        • Full-text search"]
        PGR["PostgreSQL Read Replicas
        ━━━━━━━━━━━━━━━
        • Reporting queries
        • Analytics workloads
        • Read scaling"]
        Valkey["Valkey 8 (Redis-compatible)
        ━━━━━━━━━━━━━━━
        • Session cache
        • Rate limiting
        • Pub/Sub (real-time events)
        • Job queue backend"]
        S3["MinIO / S3
        ━━━━━━━━━━━━━━━
        • File storage (attachments)
        • Dataset storage
        • Model artifacts
        • Training logs"]
    end

    %% ========================================================================
    %% 7. SECURITY LAYER
    %% ========================================================================
    subgraph SecurityLayer["🛡️ Security Layer"]
        WG["WireGuard VPN
        ━━━━━━━━━━━━━━━
        • Site-to-site encryption
        • Secure remote access"]
        gVisor["gVisor Sandbox
        ━━━━━━━━━━━━━━━
        • Container isolation
        • System call interception"]
        TEE["TEE / Confidential Computing
        ━━━━━━━━━━━━━━━
        • Intel SGX / AMD SEV
        • Encrypted memory
        • Attestation"]
        RBAC["RBAC / Access Control
        ━━━━━━━━━━━━━━━
        • Role-based permissions
        • Fine-grained policies
        • Audit logging"]
    end

    %% ========================================================================
    %% 8. CONNECTIONS & DATA FLOW
    %% ========================================================================
    AccessLayer --> Gateway
    Gateway --> ApplicationLayer
    Gateway --> TrainingLayer

    ApplicationLayer --> LangGraphLayer
    ApplicationLayer --> OdooServer
    ApplicationLayer --> SelfImprovingLayer

    LangGraphLayer --> TrainingLayer
    LangGraphLayer --> DataLayer

    SelfImprovingLayer --> TrainingLayer
    SelfImprovingLayer --> DataLayer

    TrainingLayer --> DataLayer

    OdooServer --> DataLayer

    SecurityLayer --> Gateway
    SecurityLayer --> ApplicationLayer
    SecurityLayer --> TrainingLayer
    SecurityLayer --> DataLayer

    %% ========================================================================
    %% 9. STYLING
    %% ========================================================================
    classDef access fill:#e3f2fd,stroke:#1565c0,color:#000;
    classDef gateway fill:#fff3e0,stroke:#e65100,color:#000;
    classDef app fill:#f3e5f5,stroke:#6a1b9a,color:#000;
    classDef selfimproving fill:#e8f5e9,stroke:#2e7d32,color:#000;
    classDef training fill:#fce4ec,stroke:#c62828,color:#000;
    classDef data fill:#ede7f6,stroke:#4527a0,color:#000;
    classDef security fill:#ffebee,stroke:#b71c1c,color:#000;

    class AccessLayer access;
    class Gateway gateway;
    class ApplicationLayer app;
    class SelfImprovingLayer selfimproving;
    class TrainingLayer training;
    class DataLayer data;
    class SecurityLayer security;
    
```

| Section | Components Included |
|-----------|----------|	
| `External Access & Clients` | Web Browser (PWA), External API Client, Robotic/Edge Client, Mobile App |
| `API Gateway & Edge Security` | TLS Termination, Authentication/Authorization, Rate Limiting & Routing, Web Application Firewall |
| `Application Services` | Odoo 19 CE (Web Controllers, API Controllers, Odoo ORM Models), LangGraph Agent Orchestration (Supervisor, Sub-Agents, MCP-Odoo Bridge) |
| `Self-Improving System` | Monitor Phase (Episode Collector, Feedback Aggregator), Analyze Phase (Trigger Evaluator), Plan + Execute Phases (Training Orchestrator, Deployment Manager), Configuration Layer (Administration Settings) |
| `AI Inference & Training` | NVIDIA dynamo Server, GPU Workers, Fine-Tuning Jobs, External LLM APIs, llm_training |
| `Data Layer` | PostgreSQL 16 + pgvector, PostgreSQL Read Replicas, Valkey 8, MinIO / S3 |
| `Security Layer` | WireGuard VPN, gVisor Sandbox, TEE / Confidential Computing, RBAC / Access Control |




## 2. High-Level Architecture Diagram

```mermaid

graph TB
    subgraph Frontend["Frontend Layer"]
        Web["Odoo Website / Portal"]
        PWA["Mobile PWA"]
        ChatWidget["AI Chatbot Widget"]
        VSCode["VS Code Extension"]
        API["REST API / GraphQL"]
    end

    subgraph Ingress["Ingress / Reverse Proxy"]
        Traefik["Traefik\n━━━━━━━━━━━━━━━━\n• SSL Termination\n• Path-based routing\n• Load balancing"]
    end

    subgraph Integration["Orchestration Layer (LangGraph)"]
        Supervisor["Supervisor Agent\n━━━━━━━━━━━━━━━━\n• Intent classification\n• Medical/legal screening\n• Multi-agent coordination"]
        Agents["Sub-Agents\n━━━━━━━━━━━━━━━━\n• Recruitment\n• Freelance\n• Lead Gen\n• GPU Management\n• Vision\n• Action"]
        MCP["MCP-Odoo Bridge\n━━━━━━━━━━━━━━━━\n• Tool execution\n• Data access\n• Odoo integration"]
        Connector["connector-gateway\n━━━━━━━━━━━━━━━━\n• odoo-proxy\n• MCP adapters\n• Allow-listed routing"]
    end

    subgraph Persistence["Persistence Layer"]
        LangGraphCheckpoint["LangGraph Checkpoint\n━━━━━━━━━━━━━━━━\n• PostgresSaver\n• State persistence\n• Workflow recovery"]
    end

    subgraph SelfImproving["Self-Improving System Layer"]
        DataCollection["nettrades_data_collection\nMonitor Phase"]
        Trigger["nettrades_trigger\nAnalyze Phase"]
        Loop["nettrades_loop\nPlan + Execute Phases"]
        Config["nettrades_self_improving_config\nAdministration UI"]
    end

    subgraph Training["AI Inference & Training Layer"]
        NVIDIAdynamo["NVIDIAdynamo\n━━━━━━━━━━━━━━━━\n• Cluster management\n• Resource scheduling\n• Health monitoring"]
        Workers["GPU Workers\n━━━━━━━━━━━━━━━━\n• vLLM\n• llama.cpp\n• SGLang"]
        FineTune["Fine-Tuning Jobs\n━━━━━━━━━━━━━━━━\n• Unsloth\n• Axolotl"]
        External["External LLM APIs\n━━━━━━━━━━━━━━━━\n• OpenAI\n• Anthropic\n• Ollama (Local)"]
        TrainingMgmt["llm_training\n━━━━━━━━━━━━━━━━\n• Dataset management\n• Training job orchestration"]
    end

    subgraph Core["Core Layer (Odoo 19 CE)"]
        Odoo["Odoo 19 CE\n━━━━━━━━━━━━━━━━\n• Business logic\n• ORM\n• Security\n• Multi-worker"]
        CoreModules["nettrades_core\n━━━━━━━━━━━━━━━━\n• Users & companies\n• Karma & reputation"]
        GPUAdmin["nettrades_gpu_admin\n━━━━━━━━━━━━━━━━\n• GPU node registry\n• Utilisation monitoring"]
        GoodAnswer["nettrades_good_answer\n━━━━━━━━━━━━━━━━\n• Vote collection\n• Reputation decay"]
        AskSomeone["nettrades_ask_someone\n━━━━━━━━━━━━━━━━\n• Expert sessions\n• Stripe escrow"]
        Queue["OCA queue_job\n━━━━━━━━━━━━━━━━\n• Async job queue\n• Batch processing"]
        Payments["OCA payment_stripe\n━━━━━━━━━━━━━━━━\n• Stripe integration\n• Escrow management"]
    end

    subgraph Data["Data Layer"]
        PG["PostgreSQL + pgvector\n━━━━━━━━━━━━━━━━\n• Structured data\n• Vector embeddings\n• LangGraph checkpoints"]
        Valkey["Valkey 8\n━━━━━━━━━━━━━━━━\n• Session cache\n• Rate limiting\n• Pub/Sub"]
        S3["MinIO / S3\n━━━━━━━━━━━━━━━━\n• File storage\n• Dataset storage\n• Model artifacts"]
    end

    subgraph Security["Security Layer"]
        WireGuard["WireGuard VPN"]
        gVisor["gVisor Sandbox"]
        TEE["TEE / Confidential Computing"]
        RBAC["RBAC / Access Control"]
    end

    subgraph K8s["Kubernetes Cluster (Talos Linux)"]
        Networking["Cilium CNI"]
        Storage["Longhorn Storage"]
        LoadBalancer["MetalLB"]
        Certs["cert-manager"]
        DatabaseOp["CloudNativePG"]
        GPUOp["NVIDIA GPU Operator"]
        Ray["KubeRay"]
    end

    subgraph GitOps["GitOps"]
        Forgejo["Forgejo\n━━━━━━━━━━━━━━━━\n• Git repository\n• CI/CD (Forgejo Actions)"]
        ArgoCD["Argo CD\n━━━━━━━━━━━━━━━━\n• GitOps continuous delivery\n• Auto-sync"]
    end

    subgraph Monitoring["Monitoring & Observability"]
        Prometheus["Prometheus"]
        Grafana["Grafana"]
    end

    Frontend --> Traefik --> Core
    Integration --> LangGraphCheckpoint --> PG
    SelfImproving --> Training
    Training --> NVIDIAdynamo --> Workers
    Training --> FineTune
    Core --> Data
    Core --> Security
    Core --> Queue
    Core --> Payments
    K8s --> Core
    K8s --> Data
    K8s --> Security
    GitOps --> K8s
    Monitoring --> K8s
    Monitoring --> Core
    
```
    
    
## 3. Odoo ORM Models (Detailed)

### Core Models

```mermaid
graph LR
    subgraph CoreModels["nettrades_core Models"]
        ResPartner["res.partner (Extended)\n━━━━━━━━━━━━━━━━\n• field_ids\n• skill_ids\n• experience_ids\n• karma\n• reputation_score\n• is_qualified\n• worker_agent\n• worker_context"]
        NettradesField["nettrades.field\n━━━━━━━━━━━━━━━━\n• name\n• description\n• qualification_rules"]
        NettradesSkill["nettrades.skill\n━━━━━━━━━━━━━━━━\n• name\n• category\n• proficiency_level"]
        NettradesExperience["nettrades.experience\n━━━━━━━━━━━━━━━━\n• partner_id\n• role\n• company\n• duration"]
        NettradesReview["nettrades.review\n━━━━━━━━━━━━━━━━\n• partner_id\n• rating\n• comment\n• reviewer_id"]
        UserMatch["nettrades.user_match\n━━━━━━━━━━━━━━━━\n• user_id\n• matched_user_id\n• score\n• status"]
    end
```

### Good Answer Models

```mermaid
graph LR
    subgraph GoodAnswerModels["nettrades_good_answer Models"]
        GoodAnswerVote["good.answer.vote\n━━━━━━━━━━━━━━━━\n• user_id\n• field_id\n• answer_text\n• score\n• points\n• processed_for_ai"]
        FieldReputation["user.field.reputation\n━━━━━━━━━━━━━━━━\n• user_id\n• field_id\n• reputation_score\n• vote_count"]
        FTDataset["ft.dataset\n━━━━━━━━━━━━━━━━\n• name\n• field_id\n• status\n• record_count"]
        FTContribution["ft.dataset.contribution\n━━━━━━━━━━━━━━━━\n• dataset_id\n• vote_id\n• included\n• weight"]
        FTTrainingJob["ft.training.job\n━━━━━━━━━━━━━━━━\n• dataset_id\n• status\n• started_at\n• completed_at"]
    end
```

### GPU Admin Models

```mermaid
graph LR
    subgraph GPUAdminModels["nettrades_gpu_admin Models"]
        GPUNode["gpu.node\n━━━━━━━━━━━━━━━━\n• name\n• partner_id\n• cluster_id\n• gpu_count\n• gpu_model\n• vram_gb\n• status\n• gpu_utilisation"]
        GPUCluster["gpu.cluster\n━━━━━━━━━━━━━━━━\n• name\n• partner_id\n• available_vram_gb\n• total_vram_gb"]
        GPUTest["gpu.test\n━━━━━━━━━━━━━━━━\n• node_id\n• status\n• results"]
        NVIDIAdynamoSync["NVIDIAdynamo.sync\n━━━━━━━━━━━━━━━━\n• last_sync\n• status\n• sync_log"]
    end
```

### Self-Improving System Models

```mermaid
graph LR
    subgraph DataCollectionModels["nettrades_data_collection Models"]
        DataEpisode["data.episode\n━━━━━━━━━━━━━━━━\n• partner_id\n• field_id\n• input_text\n• output_text\n• quality_score\n• vote_count\n• is_qualified\n• processed"]
        DataAnnotation["data.annotation\n━━━━━━━━━━━━━━━━\n• episode_id\n• annotator_id\n• labels\n• quality_score\n• source"]
        SimulationDataset["simulation.dataset\n━━━━━━━━━━━━━━━━\n• name\n• version\n• parent_id\n• num_episodes\n• num_frames\n• data_format\n• storage_path"]
    end

    subgraph TriggerModels["nettrades_trigger Models"]
        TriggerConfig["self_improving.trigger\n━━━━━━━━━━━━━━━━\n• name\n• trigger_type\n• threshold_value\n• comparison_operator\n• time_window_hours\n• field_id\n• action_template"]
    end

    subgraph LoopModels["nettrades_loop Models"]
        SelfImprovingLoop["self_improving.loop\n━━━━━━━━━━━━━━━━\n• name\n• trigger_id\n• status\n• dataset_id\n• training_job_id\n• model_version\n• metrics\n• quality_before\n• quality_after"]
    end

    subgraph ConfigModels["nettrades_self_improving_config Models"]
        SelfImprovingConfig["self_improving.config\n━━━━━━━━━━━━━━━━\n• loop_enabled\n• loop_interval\n• min_quality_score\n• min_votes_for_training\n• max_samples_per_dataset\n• ab_testing_enabled\n• ab_traffic_split\n• promotion_threshold\n• auto_deploy\n• auto_rollback"]
    end

    DataEpisode --> DataAnnotation
    DataEpisode --> SimulationDataset
    TriggerConfig --> SelfImprovingLoop
    SelfImprovingLoop --> SimulationDataset
    SelfImprovingLoop --> ConfigModels
```

### Retired bridge models

The old `nettrades_bridge` models (`nettrades.bridge.config`,
`nettrades.bridge.company.config`, `nettrades.bridge.usage.log`,
`nettrades.bridge.routing`) are retired and are not part of the current
connector path. They are kept in old databases for audit only.
