# NETTRADES Odoo Connector — Retired Bridge and Current Connector Path

**Status:** The in-Odoo `nettrades_bridge` addon and the old local/remote routing
are **retired** and must not receive new features. An organisation's own Odoo is
asked through the [Connector Gateway](connector-architecture.md), which an
administrator sets up on the screen
([how](../user/business-systems.md)). `odoo-proxy`, described below, serves the
parts of the platform that still use the Odoo installed with it, until #268 and
#269 remove them.

## What exists now

| Concern | Current implementation |
|---|---|
| Odoo access | `odoo-proxy` — JSON-2 on Odoo 19+, JSON-RPC on Odoo 8–18; pooled, model-whitelisted |
| Other systems | An adapter each in the [Connector Gateway](connector-architecture.md); only Odoo has one today |
| Routing and failover | Coordinator owns routing and the six-tier failover policy; the connector only returns errors |
| Secrets | `.env` bootstrap plus OpenBao for operator secrets |
| Audit | Coordinator audit tables, not an Odoo bridge log |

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

## Legacy code status

The repository still contains historical bridge code:

- `odoo-modules/nettrades_bridge/` — the old addon
- `src/core/bridge_integration.py` (`BridgeService`) and the vision agent's
  bridge call are deleted (#17); `src/core/tests/test_bridge_retired.py`
  keeps them gone
- the web interface (`nettrades-ui`) no longer calls it (#555)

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
| Endpoint surface | `/api/bridge/*` | `/jsonrpc`, `/json/2/*` on `odoo-proxy` |
| Config | Odoo settings / `ir.config_parameter` | `.env` bootstrap + OpenBao |
| Audit | `nettrades_bridge_usage_log` | Coordinator audit / egress audit |
| Session handling | Odoo session | Valkey-backed sessions in `odoo-proxy` |

## For new code

Ask by capability through `connections.ask()`; see
[Ask from Python](connector-architecture.md#ask-from-python). A system other than
Odoo needs [an adapter](connector-architecture.md#add-a-kind-of-system). Don't
call Odoo or `odoo-proxy` directly, and don't use `nettrades_bridge`.

## Historical migration note

The bridge was retired incrementally: freeze, parallel coexistence, remove
endpoints, then remove the module. The migration details are kept in
[`odoo-exit-plan.md`](odoo-exit-plan.md). They are history, not a current
deployment instruction.

## Cross-references

- [`connector-architecture.md`](connector-architecture.md) — current connector
  layer
- [`odoo-exit-plan.md`](odoo-exit-plan.md) — why Odoo leaves the core and how
  the Connector Gateway replaces the old bridge
- [`architecture.md`](architecture.md) — top-level system architecture
- `DECISIONS.md` ADR-011, ADR-021, ADR-027, ADR-043
