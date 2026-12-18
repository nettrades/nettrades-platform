
## Connector Architecture



# Connector Architecture

**Status:** This document replaces `bridge-architecture.md`. It supersedes
the previous guidance that recommended retiring `odoo-proxy` in favour of MCP.

The "Bridge" is now called the **Connector layer**. It is the boundary between
NETTRADES and any external business system (Odoo, SAP, Salesforce, n8n).

> **Direction (proposed ADR-043, 17 December 2026; plan in
> [odoo-exit-plan.md](odoo-exit-plan.md)).** The platform's core leaves Odoo,
> and Odoo becomes one connected business system.
> - `odoo-proxy` becomes the **`connector-gateway`**: a separate deployable in
>   the top-level folder `nettrades-connectors/`. It has one adapter per system
>   (`adapters/odoo`, `adapters/sap`, …).
> - Every connector gets the same rules: ADR-029's transaction control, one
>   error model, tenant mapping, allow-lists of models and methods, and audit.
> - The fast direct Odoo path (JSON-2) stays as the Odoo adapter, and MCP
>   serves the long tail.
> - The routing mode and the Odoo login move out of the proxy.
> - NODEs never use Odoo.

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




