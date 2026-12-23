# NETTRADES Odoo Connector — Retired Bridge and Current Connector Path

**Status:** The in-Odoo `nettrades_bridge` addon and the old local/remote routing
are **retired**. They are not the current Odoo integration and must not receive
new features. The current path is the **Connector layer**: `odoo-proxy` for Odoo,
and MCP for SAP, Salesforce and n8n.

This page replaces the earlier “current state” description that presented
`nettrades_bridge` as the platform switchboard.

## What exists now

| Concern | Current implementation |
|---|---|
| Odoo access | `odoo-proxy` — JSON-2 on Odoo 19+, JSON-RPC on Odoo 8–18; pooled, model-whitelisted |
| Long-tail systems | MCP Gateway — SAP, Salesforce, n8n; Odoo MCP is opt-in and slower |
| Routing and failover | Coordinator owns routing and the six-tier failover policy; the connector only returns errors |
| Secrets | `.env` bootstrap plus OpenBao for operator secrets |
| Audit | Coordinator audit tables, not an Odoo bridge log |

`odoo-proxy` is **not** retired. The earlier “Phase 4: retire odoo-proxy” plan was
cancelled. See [`connector-architecture.md`](connector-architecture.md).

## Retired: `nettrades_bridge`

`nettrades_bridge` was an Odoo addon that routed requests between a local Odoo
brain and a remote platform brain. It was coupled to Odoo’s ORM, release cycle
and session model.

It is retired under:

- ADR-011 — Odoo is a connector, not the platform core
- ADR-021 — Odoo access through `odoo-proxy`
- ADR-027 — `odoo-proxy` remains first-class
- ADR-043 — Odoo exit; Odoo is reached through the Connector Gateway

The old bridge is no longer part of the current design:

- no new features go into `nettrades_bridge`
- no new `/api/bridge/*` endpoints
- do not treat `nettrades_bridge_*` tables as current integration surfaces
- do not use `src/core/bridge_integration.py` or `BridgeService` for new work

## Legacy code status

The repository still contains historical bridge code:

- `odoo-modules/nettrades_bridge/` — the old addon
- `src/core/bridge_integration.py` — `BridgeService`, which calls
  `{ODOO_PROXY_URL}/api/bridge/route`
- `src/core/supervisor.py` no longer calls it (#259); the file goes in a follow-up
- `src/core/agents/vision_agent.py` still has `_call_bridge`
- `deploy/docker/nettrades-ui/app/main.py` still calls `/api/bridge/discovery/peers`

However, `src/core/odoo_proxy/main.py` exposes **no** `/api/bridge/*` route. Every
legacy bridge call therefore returns 404. The presence of this code is a removal
task for a code cleanup issue, not a supported integration path. Do not build on
it.

## Current capability map

| Capability | Retired `nettrades_bridge` | Current connector path |
|---|---|---|
| Odoo access | Odoo controller, in-process ORM | `odoo-proxy` container, JSON-2 / JSON-RPC |
| Auth | per-company Odoo API key | scoped service identity / OpenBao-backed secrets |
| Routing decision | `bridge_mode` on company | Coordinator policy + `ConnectorRegistry` |
| Long-tail systems | none | MCP servers for SAP, Salesforce, n8n |
| Endpoint surface | `/api/bridge/*` | `/jsonrpc`, `/json/2/*` on `odoo-proxy`; `/mcp/*` on the gateway |
| Config | Odoo settings / `ir.config_parameter` | `.env` bootstrap + OpenBao |
| Audit | `nettrades_bridge_usage_log` | Coordinator audit / egress audit |
| Session handling | Odoo session | Valkey-backed sessions in `odoo-proxy` |

## For new code

- **From `src/core/`**: use `src/core/odoo_proxy/` client code. Do not call Odoo
  directly and do not use `nettrades_bridge`.
- **From a new Odoo addon**: call `odoo-proxy` over HTTP, not in-process ORM.
- **From SAP, Salesforce or n8n**: write an MCP server. See the connector
  architecture.
- **From the Launcher or `nettrades-ui`**: talk to `odoo-proxy` on port 8090,
  not to Odoo on 8069.

## Historical migration note

The bridge was retired incrementally: freeze, parallel coexistence, remove
endpoints, then remove the module. The migration details are kept in
[`odoo-exit-plan.md`](odoo-exit-plan.md). They are history, not a current
deployment instruction.

## Cross-references

- [`connector-architecture.md`](connector-architecture.md) — current connector
  layer, performance constraint, and the cancelled `odoo-proxy` retirement
- [`odoo-exit-plan.md`](odoo-exit-plan.md) — why Odoo leaves the core and how
  the Connector Gateway replaces the old bridge
- [`architecture.md`](architecture.md) — top-level system architecture
- `DECISIONS.md` ADR-011, ADR-021, ADR-027, ADR-043
