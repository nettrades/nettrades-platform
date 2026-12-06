
## Connector Architecture



# Connector Architecture

**Status:** This document replaces `bridge-architecture.md`. It supersedes
the previous guidance that recommended retiring `odoo-proxy` in favour of MCP.

The "Bridge" is now called the **Connector layer**. It is the boundary between
NETTRADES and any external business system (Odoo, SAP, Salesforce, n8n).

---

## Performance constraint — why odoo-proxy exists

The 2026-11 pilot tested replacing `odoo-proxy` with a direct MCP-to-Odoo
bridge. The result was unacceptable:

| Path | p50 latency per tool call | Notes |
| :--- | :--- | :--- |
| `odoo-proxy` (JSON-2, pooled) | baseline | Direct HTTP, connection reuse, model-whitelisted |
| MCP → Odoo | **measurably worse per call** | Protocol overhead, per-request schema, serialization |

In agent workflows that make 10–20 tool calls per turn, that overhead compounds.
`odoo-proxy` was built specifically to eliminate it: a pooled JSON-2 HTTP client
speaking Odoo's native API, with per-request model whitelisting and structured
error handling.

**Decision:** `odoo-proxy` is **not** retired. It remains the preferred Odoo
connector. The previous "Phase 4: retire odoo-proxy" is cancelled.

---

## Hybrid Connector Layer

| Connector | Transport | Use case |
| :--- | :--- | :--- |
| `odoo-proxy` | JSON-2 over HTTP (pooled) | **Preferred for Odoo.** Low latency, model-whitelisted. |
| MCP Gateway → Odoo | MCP (stdio/SSE) | Only if operator explicitly opts in (e.g. MCP-first environments) |
| MCP Gateway → SAP | MCP | No optimized proxy exists; MCP is the only option |
| MCP Gateway → Salesforce | MCP | No optimized proxy exists |
| MCP Gateway → n8n | MCP | No optimized proxy exists |

Both Odoo paths can be enabled simultaneously. The Coordinator picks a default
per tenant; workflows can override at the tool-call level.

---

## Why MCP still matters

MCP is the emerging standard, and we ship it because:
- **Standardization:** SAP, Salesforce, and n8n teams publish MCP servers; we
  cannot build optimised proxies for every system.
- **Decoupling:** external systems evolve on their own cadence; the Coordinator
  only needs to speak MCP to consume them.
- **Optionality:** operators who want a single MCP surface can choose the Odoo
  MCP adapter even though it is slower than `odoo-proxy`.

---

## Revised Phase 4 (Strategic Roadmap)

Original Phase 4: "MCP Server & Odoo Retirement" — **cancelled**.

Revised Phase 4: **Universal Connector Layer**
1. Ship NETTRADES MCP Gateway for SAP / Salesforce / n8n.
2. Ship an Odoo MCP Adapter (`ai_oca_mcp_odoo` or equivalent) for operators
   who prefer a single MCP surface.
3. **Keep `odoo-proxy` in the default Coordinator stack.** Document when to
   choose each connector. `odoo-proxy` remains the default for Odoo.
4. Ship the OCA `ai_oca_native_generate_nettrades` connector (independent of
   connector choice) for the free-distribution channel.

Acceptance criterion: a Coordinator can route an agent tool call to Odoo via
`odoo-proxy` (default) **or** MCP (opt-in), and to Salesforce via MCP, with
sub-second p50 latency on the Odoo default path.




# MCP Gateway Architecture

**Status:** This document replaces the legacy `bridge-architecture.md` and `odoo-proxy` JSON-RPC design.

In Phase 4 of the Strategic Roadmap, the custom `odoo-proxy` service will be retired. 

Inbound and outbound ERP traffic (Odoo, Salesforce, SAP, n8n) will be handled entirely by the **NETTRADES MCP Gateway**.

## Why MCP?
- **Standardization:** MCP is the emerging industry standard for AI-to-System tool calling.
- **Decoupling:** Odoo becomes just one of many external MCP servers, rather than a hardcoded dependency.
- **Security:** MCP servers enforce their own OAuth/RBAC, reducing the attack surface of the Coordinator.

OLD:

The `nettrades_bridge` module is the core of the NETTRADES Sovereign AI Router. It provides configurable routing between local and remote AI infrastructure.

### Overview

```mermaid
graph TB
    subgraph External["External"]
        User["End User"]
    end

    subgraph Client["Client Company"]
        subgraph Presentation["Presentation Layer"]
            WebUI["Odoo Web UI"]
            Launcher["NETTRADES Launcher"]
            API["API Gateway"]
            NETTRADESUI["NETTRADES UI (Talks to Odoo for Authentication via Odoo-Proxy)"]
        end

        subgraph Bridge["Bridge Layer (nettrades_bridge)"]
            Config["Bridge Config (Global & Company)"]
            Router["Routing Engine (5 Modes)"]
            Logger["Usage Logger"]
            Discovery["mDNS Discovery"]
        end

        subgraph Local["Local AI"]
            LangGraph["LangGraph Supervisor"]
            Dynamo["NVIDIA Dynamo"]
            vLLM["vLLM (GPU)"]
            llama_cpp["llama.cpp (CPU)"]
            Agents["Sub-Agents"]
        end
    end

    subgraph Cloud["NETTRADES.AI (The Hub)"]
        GlobalAPI["Global API"]
        GlobalAgents["Global LangGraph Agents"]
        GlobalGPU["Global GPU Marketplace"]
        TalentPool["Global Talent Pool"]
        SelfImproving["Self-Improving Loop"]
    end

    User --> WebUI
    User --> Launcher
    User --> API
    User --> NETTRADESUI
    WebUI --> Bridge
    Launcher --> Bridge
    API --> Bridge
    NETTRADESUI --> Bridge

    Bridge -->|"Local (default)"| LangGraph
    Bridge -->|"Remote (when needed)"| GlobalAPI
    Bridge -->|"GPU Overflow"| GlobalGPU
    Bridge -->|"Discovery"| Discovery

    LangGraph --> Dynamo
    Dynamo --> vLLM
    Dynamo --> llama_cpp
    LangGraph --> Agents

    GlobalAPI --> GlobalAgents
    GlobalAgents --> TalentPool
    GlobalAgents --> GlobalGPU
    GlobalAPI --> SelfImproving
    SelfImproving -->|"Model Updates"| GlobalAgents

    Logger --> Config
    Config --> Router

```


### Routing Modes


The bridge supports five routing modes, configurable per company:

| Mode | Description | Use Case |
|------|--------|----------|
| **Local Only** | ll requests stay on local infrastructure | Sovereign AI � full data sovereignty |
| **Remote Only** | All requests go to external providers | Testing, no local GPUs available |
| **Hybrid (Local First)** | Try local, fallback to remote if unavailable | High availability, maximise local usage |
| **Hybrid (Remote First)** | Try remote, fallback to local if unavailable | Cost optimisation, use external when cheaper |
| **Auto** | AI agent decides based on context | Dynamic routing based on workload |


### Request Type Routing


Different request types can have different routing modes:

| Request Type | Description | Default | 
|------|--------|----------|
| **Inference** | LLM inference requests | Local |
| **Training** | Model training jobs | Local |
| **Fine-Tuning** | Model fine-tuning jobs | Local |
| **Embedding** | Vector embedding generation | Local |


### Route Decision Engine


```mermaid
graph TD
    Request["Incoming Request"] --> GetRoute["get_route_for_request()"]
    
    GetRoute --> CheckMode["Check Routing Mode"]
    
    CheckMode -->|local_only| Local["Route to Local"]
    CheckMode -->|remote_only| Remote["Route to Remote"]
    CheckMode -->|hybrid| Hybrid["Try Local, Fallback Remote"]
    CheckMode -->|hybrid_remote_first| HybridRemote["Try Remote, Fallback Local"]
    CheckMode -->|auto| Auto["AI Agent Decides"]
    
    Local --> DynamoCheck["Is Dynamo Healthy?"]
    DynamoCheck -->|Yes| DynamoLB["Dynamo Load Balancing"]
    DynamoCheck -->|No| Llama["llama.cpp (CPU)"]
    
    DynamoLB --> RoundRobin["Round Robin"]
    DynamoLB --> Weighted["Weighted"]
    DynamoLB --> Random["Random"]
    DynamoLB --> Priority["Priority"]
    
    Remote --> Marketplace["GPU Marketplace"]
    Remote --> External["External API (OpenAI/Anthropic)"]
    
    Hybrid --> LocalCheck["Is Local Available?"]
    LocalCheck -->|Yes| Local
    LocalCheck -->|No| Remote
    
    HybridRemote --> RemoteCheck["Is Remote Available?"]
    RemoteCheck -->|Yes| Remote
    RemoteCheck -->|No| Local
    
    Auto --> AgentDecision["LangGraph Agent Decides"]
    AgentDecision --> Local
    AgentDecision --> Remote

```


### Load Balancing Strategies


The bridge provides load balancing for NVIDIA Dynamo nodes:


| Strategy | Description | Use Case |
|------|--------|----------|
| **Round Robin** | Distributes requests evenly across healthy nodes | Simple, even distribution |
| **Weighted** | Distributes based on node weight | Prioritise faster nodes |
| **Random** | Random distribution | Simple, no state tracking |
| **Priority** | Highest priority node first | Primary/backup configuration |


### Health Checking

The bridge continuously monitors the health of all routes:

```mermaid
graph LR
    HealthCheck["Health Check Cron"] --> CheckRoute["For Each Route"]
    CheckRoute --> Endpoint["GET /health"]
    Endpoint -->|200| Healthy["Status: Healthy"]
    Endpoint -->|Timeout/Error| Unhealthy["Status: Unhealthy"]
    Healthy --> Update["Update last_health_check"]
    Unhealthy --> Update
    Update --> Store["Store in Database"]
```    


Health Check Configuration:

| Setting | Default | Description |
|------|--------|----------|
| `health_check_enabled` | True | Enable/disable health checking |
| `health_check_endpoint` | `/health` | Health check endpoint URL |
| `health_check_interval` | 30s | How often to check |
| `health_check_timeout` | 5s | Timeout for each check |



## mDNS Discovery


The bridge uses mDNS/Avahi for automatic node discovery:


```mermaid
graph TB
    subgraph NodeA["Node A (NETTRADES)"]
        AvahiA["Avahi daemon"]
        ServiceA["_nettrades._tcp service"]
    end
    
    subgraph NodeB["Node B (NETTRADES)"]
        AvahiB["Avahi daemon"]
        ServiceB["_nettrades._tcp service"]
    end
    
    ServiceA -->|"mDNS multicast"| AvahiB
    ServiceB -->|"mDNS multicast"| AvahiA
    AvahiA -->|"Discover Node B"| DiscoveryA["Discovery Service"]
    AvahiB -->|"Discover Node A"| DiscoveryB["Discovery Service"]
    DiscoveryA -->|"Register Node B"| BridgeA["nettrades_bridge"]
    DiscoveryB -->|"Register Node A"| BridgeB["nettrades_bridge"]

```



## TXT Records Advertised:


| Field | Description |
|------|--------|
| `version` | Platform version |
| `gpus` | Number of available GPUs |
| `models` | Number of available models |
| `capabilities` | JSON of capabilities |

## GPU Marketplace Integration

The bridge can route requests to the GPU marketplace:

```mermaid
graph TB
    Request["Inference Request"] --> Bridge["nettrades_bridge"]
    Bridge --> CheckMode["Check Routing Mode"]
    CheckMode -->|"Marketplace"| Marketplace["GPU Marketplace"]
    Marketplace --> Filter["Filter by Rating & Price"]
    Filter --> Select["Select Best Node"]
    Select --> Route["Route to Node"]
    Route --> Response["Return Response"]

```



### Marketplace Settings:

| Setting | Description |
|------|--------|
| `marketplace_min_rating` | Minimum GPU rating (0-5) |
| `marketplace_max_price` | Maximum price per hour ($) |
| `marketplace_preferred_nodes` | Preferred node IDs (comma-separated) |



## External API Integration

The bridge can route requests to external APIs:

| Provider | API URL | Model Format |
|------|--------|----------|
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4`, `gpt-3.5-turbo` |
| **Anthropic** | `https://api.anthropic.com/v1` | `claude-3-opus`, `claude-3-sonnet` |
| **Custom** | User-defined | User-defined |



## API Endpoints
		

| Endpoint | Method | Description |
|------|--------|----------|
| `/api/bridge/route/decide` | POST | Get a route decision for a request |
| `/api/bridge/config` | GET | Get effective configuration |
| `/api/bridge/usage` | GET | Get usage logs |
| `/api/bridge/discovery/peers` | GET | Get discovered mDNS peers |
| `/api/bridge/discovery/status` | GET | Get discovery service status |



## Valkey as Configuration Cache

The bridge routing engine reads operational mode settings from Valkey cache:

```mermaid
graph LR
    Admin["Admin Updates Mode"] --> Odoo["Odoo"]
    Odoo -->|"Writes JSON"| Valkey["Valkey Cache"]
    Valkey -->|"Microsecond read"| Router["LangGraph Router"]
    Router -->|"Apply routing"| Dynamo["NVIDIA Dynamo"]
```



## Next Steps

[Building Agents](building-agents.md) � Create custom LangGraph agents

[Building Odoo Modules](building-odoo-modules.md) � Extend the bridge

[API Reference](api-reference.md) � API documentation

[Troubleshooting](troubleshooting.md) � Common issues and solutions