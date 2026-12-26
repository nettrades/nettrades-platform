# Coordinator Without Odoo

## The exit criterion
ADR-020: **Stop Odoo. Demo claims 2 and 4 still pass.** This document describes the deployment that satisfies that criterion.

## Services
The Coordinator runs these containers (or processes):
| Service | Purpose |
|---|---|
| `langgraph-server` | LangGraph supervisor, failover routing, node registry, admin API |
| `postgres` | Databases `nettrades_infra` (operational state) and `checkpoints` (LangGraph state) |
| `valkey` | Session cache, mode cache, rate limiting |
| `openbao` | Secret management (ADR-022) |
| `openbao-unseal` | Sidecar — unseals the vault on restart |
| `nettrades-ui` | Browser-based chat + admin console. People sign in through Keycloak |

No `odoo` container. No `odoo-proxy`. No `llama-cpp` unless the operator chooses to add a local inference backend.

## What the Coordinator does without Odoo
- Node registry and heartbeat (ADR-008).
- Model-aware routing and failover (ADR-007).
- Session binding.
- Secrets via OpenBao (ADR-022).
- Admin console and audit (ADR-013).
- Chat UI.

## Adding Odoo later
The `odoo-proxy` connector is opt-in. The operator supplies URL, database, and credentials; the Coordinator stores the mapping privately per ADR-028. Core inference is unaffected whether the connector is present, absent, or unreachable.

## Adding SAP / Salesforce / n8n later
Via the MCP gateway. Same pattern—opt-in, private mapping, no effect on core inference.

## Deployment targets
- **Ubuntu (native):** Docker Engine or Podman. Direct host networking. **No port forwarding needed.**
- **Windows 11 (mirrored):** Docker Desktop or Podman with `networkingMode=mirrored`. **No port forwarding needed.**
- **Windows 10 (NAT):** Docker Desktop or Podman. Requires a small `netsh portproxy` helper for LAN access (separate from the Node daemon).
- **macOS:** Podman Desktop (free) or Docker Desktop (paid). Podman uses `gvproxy` for port forwarding; Docker uses `vpnkit` (more seamless).
- **Edge (Jetson Orin Nano):** Native Docker Engine on ARM64. **No port forwarding needed.**