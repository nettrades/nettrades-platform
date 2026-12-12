# NETTRADES Odoo Connector — Current State and Migration Path

**Status as of 2026-12-07:** This document records **what exists today**
(`nettrades_bridge`, a Hub-and-Spoke Odoo addon) and the **target**
(`odoo-proxy` for fast Odoo calls + MCP for SAP/Salesforce/n8n, defined in
[`connector-architecture.md`](connector-architecture.md)).

The `nettrades_bridge` module is on the **retirement path** per
[DECISIONS.md](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md) ADR-021 and ADR-027. Do not add new
features to it. Any new integration work targets the proxy or MCP.

---

## Reading order for developers

1. **You are here** — what exists today
2. **[`connector-architecture.md`](connector-architecture.md)** — what the target is
3. **Migration Path** (below) — what needs to change and in what order

If you only have time to read one section, read the **Capability Map** table.

---

## Part 1 — What exists today: `nettrades_bridge`

The `nettrades_bridge` module is the current "switchboard" for the NETTRADES
platform. It enables the hub-and-spoke pattern where client companies run
`nettrades.com` software locally while seamlessly calling `NETTRADES.AI` for
external services.

### Architecture

```mermaid
graph TB
    subgraph Client["Client Company (nettrades.com)"]
        Odoo["Odoo 19 CE"]
        LocalAgents["Local LangGraph Agents"]
        Bridge["nettrades_bridge"]
    end

    subgraph Cloud["NETTRADES.AI (The Hub)"]
        CentralAgents["Global LangGraph Agents"]
        GPU["Global GPU Marketplace"]
        Talent["Global Talent Pool"]
    end

    Odoo --> Bridge
    Bridge -->|"Internal (default)"| LocalAgents
    Bridge -->|"Remote (when needed)"| CentralAgents
    CentralAgents --> Talent
    CentralAgents --> GPU
```

### Configuration — Global (Singleton)

Navigate to `Settings → Technical → Bridge → Global Configuration`.

| Setting | Description | Default |
|---|---|---|
| `bridge_mode` | local, remote, or hybrid | local |
| `remote_brain_url` | URL of the remote brain | https://api.nettrades.ai |
| `remote_brain_api_key` | API key for authentication | (required) |
| `enable_remote_recruitment` | Route recruitment queries remotely | False |
| `enable_remote_freelance` | Route freelance queries remotely | False |
| `enable_remote_gpu` | Route GPU queries remotely | False |
| `enable_remote_vision` | Route vision queries remotely | False |
| `enable_remote_action` | Route action queries remotely | False |
| `gpu_overflow_enabled` | Enable GPU overflow routing | False |
| `gpu_overflow_threshold` | GPU utilisation threshold (%) | 80.0 |
| `request_timeout` | Remote request timeout (seconds) | 30 |
| `max_retries` | Maximum retry attempts | 3 |
| `retry_delay` | Initial retry delay (seconds) | 1 |
| `fallback_to_local` | Fallback to local on remote failure | True |

### Configuration — Per Company

Navigate to `Settings → Technical → Bridge → Company Configuration`.

Each company can override global settings:

- **Bridge Mode Override:** use company-specific mode
- **Feature Flags Override:** enable/disable remote routing per intent
- **GPU Overflow Override:** customise overflow threshold
- **Remote Connection Override:** use company-specific URL and API key

### API endpoints (Odoo controllers)

| Endpoint | Method | Description |
|---|---|---|
| `/api/bridge/health` | GET | Health check |
| `/api/bridge/route` | POST | Route a request |
| `/api/bridge/config` | GET | Get effective configuration |
| `/api/bridge/usage` | GET | Get usage logs |

**Route request example:**

```json
POST /api/bridge/route
{
    "intent": "recruitment",
    "data": {
        "query": "Find me a Python developer",
        "context": {}
    },
    "company_id": 1
}
```

**Response:**

```json
{
    "status": "success",
    "data": {
        "source": "remote",
        "intent": "recruitment",
        "analysis": "I found 5 candidates...",
        "rankings": []
    }
}
```

### Integration with LangGraph

The bridge intercepts requests before they reach the LangGraph supervisor.
`src/core/supervisor.py` includes a `_call_bridge` method that checks the
bridge configuration before routing locally.

### Database tables

| Table | Description |
|---|---|
| `nettrades_bridge_config` | Global configuration (singleton) |
| `nettrades_bridge_company_config` | Per-company overrides |
| `nettrades_bridge_usage_log` | Usage logs for billing |
| `nettrades_bridge_route` | Route definitions with load balancing |
| `nettrades_bridge_discovery` | mDNS discovered peers |

### Security

- API keys are required for all bridge requests; API keys are stored
  encrypted (`password=True` in Odoo fields)
- Access controlled via `group_bridge_admin` and `group_bridge_user`
- Company isolation ensures data separation
- Audit logging for all routing decisions; usage logs track all requests
- gVisor isolation for untrusted workloads

---

## Part 2 — What the target is: `odoo-proxy` + MCP

The current bridge lives inside Odoo. It is coupled to Odoo's ORM, Odoo's
release cycle, and Odoo's session model. The target separates these concerns
into two layers:

1. **`odoo-proxy`** — the fast path for Odoo. Stays a first-class component
   per [ADR-027](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md#adr-027). Uses JSON-2 on Odoo 19+ and
   JSON-RPC on Odoo 8–18. Detects the server version once and caches it.
2. **MCP Gateway** — the standard path for SAP, Salesforce, and n8n. Optional
   for Odoo itself (single-protocol customers can use the Odoo MCP adapter).

Full decision record in [`connector-architecture.md`](connector-architecture.md).

### Capability map — current vs target

| Capability | `nettrades_bridge` (today) | Target |
|---|---|---|
| **Location** | Odoo addon (`odoo-modules/nettrades_bridge/`) | `odoo-proxy` container + optional `src/mcp/` |
| **Auth** | Per-company API key stored in Odoo fields | `ODOO_SERVICE_API_KEY` — scoped `nettrades-service` user; JSON-2 bearer token |
| **Routing decision** | `bridge_mode` field on company record | `odoo-proxy` gateway policy + `ConnectorRegistry` |
| **Protocol to Odoo** | Odoo controller, in-process ORM | JSON-2 (`/json/2/{model}/{method}`) on Odoo 19+; JSON-RPC on 8–18 |
| **Long-tail systems** | Not supported — bridge only talks to Odoo | MCP servers (SAP, Salesforce, n8n) |
| **Endpoint surface** | `/api/bridge/*` (Odoo controllers) | `/jsonrpc` + `/json/2/*` on the proxy; `/mcp/*` on the MCP gateway |
| **Config location** | Odoo Settings UI (stored in `ir.config_parameter`) | `.env` bootstrap + OpenBao for operator secrets |
| **Tenant isolation** | `company_id` on bridge config | `external_refs` JSON on Coordinator records + per-profile connector registry |
| **Discovery** | `nettrades_bridge_discovery` via mDNS | Hub manifest + Coordinator registry (ADR-018) |
| **Audit** | `nettrades_bridge_usage_log` in Odoo DB | `nettrades_infra.nettrades_admin_audit` + `nettrades_egress_audit` |
| **Session handling** | Odoo session via bridge | Valkey-backed sessions in `odoo-proxy` (BUG-002 fix) |
| **Failover** | `fallback_to_local` boolean | 6-tier failover (see [ADR-007](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md#adr-007)) — not the proxy's job; proxy just returns errors, supervisor decides |

---

## Part 3 — Migration path

The bridge does not disappear in one commit. It is retired incrementally,
with each phase leaving the platform runnable.

### Phase A — Freeze

* **Do not add new features to `nettrades_bridge`.** All new Odoo integration
  work goes into `odoo-proxy` (see `src/core/odoo_proxy/main.py`).
* **Do not add new `/api/bridge/*` endpoints.** New endpoints go in the proxy.
* Existing behaviour continues to work — this phase is a policy, not a code
  change.

### Phase B — Parallel coexistence

* Both the bridge (inside Odoo) and the proxy (external container) run side
  by side. The proxy becomes the default path for all new LangGraph agent
  calls.
* The bridge stays running for existing workflows that call its
  `/api/bridge/route` endpoint directly.
* Data migration for `nettrades_bridge_config`:
  - `bridge_mode`, `remote_brain_url`, `remote_brain_api_key` → OpenBao
    (`secret/nettrades/providers/remote_brain`)
  - `enable_remote_*` flags → coordinator-level policy in `nettrades_infra`

### Phase C — Retire bridge endpoints

* Move the last workflows off `/api/bridge/route` and `/api/bridge/usage`.
* Once nothing calls the bridge, remove it from
  `odoo-modules/nettrades_bridge/__manifest__.py`'s `data` list and leave the
  module installed but unloaded.
* The `nettrades_bridge_*` tables stay in the database for one release cycle
  so historical audit data survives. Then drop via a migration script.

### Phase D — Remove module

* Delete `odoo-modules/nettrades_bridge/` entirely (files remain in git
  history).
* Update `HANDOFF.md` and `STRATEGIC-ROADMAP.md` to reflect the removal.
* Any existing customer on `bridge_mode = remote` is migrated to the MCP
  gateway path or the proxy's tenant routing in the same commit.

### What does NOT change during migration

- The `nettrades_bridge` **name** stays attached to the historical data in
  `nettrades_bridge_*` tables until Phase D drops them.
- The bridge's `nettrades_bridge_usage_log` data is **not** thrown away — it
  is joined to `nettrades_infra.nettrades_admin_audit` during Phase B so
  historical billing records survive.

---

## Part 4 — For new code

If you are writing code today and need to talk to Odoo:

- **From `src/core/` (LangGraph agents, scheduler, supervisor):** use
  `src/core/odoo_proxy/` client code. Do not call Odoo directly. Do not use
  `nettrades_bridge`.
- **From a new Odoo addon:** the addon should call the proxy via HTTP, not
  in-process. In-process ORM calls are the coupling the migration exists to
  remove.
- **From a non-Odoo system (SAP, Salesforce, n8n):** write an MCP server.
  Reference `src/mcp/` for the pattern.
- **From the Launcher or `nettrades-ui`:** talk to `odoo-proxy` on
  port 8090, not to Odoo on 8069.

---

## Cross-references

- [`connector-architecture.md`](connector-architecture.md) — the target
  architecture, benchmark data, and version-negotiation design
- [DECISIONS.md](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md) ADR-021, ADR-027 — the decision records
- [DECISIONS.md](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md) ADR-012 — version-aware Odoo connector
  (superseded by ADR-021; historical context)
- [`self-improving.md`](self-improving.md) — how bridge routing feeds the
  self-improving loop
- [`Architecture.md`](Architecture.md) — top-level system architecture