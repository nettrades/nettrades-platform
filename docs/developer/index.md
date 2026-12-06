
---

## 5. `docs/developer/index.md` — full replacement

The attached version is a good structure but has dead links (`bridge-module.md`, `self-improving.md`), a stale `Project Status` table (all ✅, no phases), and no mention of Hub or odoo-proxy keeping.

```markdown
# Developer Documentation

Welcome. **Read in this order on any new session:**

1. **[Architecture](Architecture.md)** — the target three-tier topology.
2. **[Strategic Roadmap](STRATEGIC-ROADMAP.md)** — the phase you are executing.
3. **[Handoff](../../HANDOFF.md)** — verified current state.

---

## The Three Tiers (context for every page below)

| Tier | Role | Lives in |
| :--- | :--- | :--- |
| **Node** | Desktop app, zero-Docker, pools local GPUs | `launcher/`, native `llama-server` |
| **Coordinator** | Enterprise control plane (Sub-Hub) | `src/core/`, `deploy/docker/` |
| **Hub** | Public marketplace / federation (nettrades.ai) | Managed SaaS — not in this repo |

Odoo is an **optional connector**, not a core dependency. The fast path for
Odoo is `odoo-proxy` (JSON-2, pooled). MCP is available for SAP / Salesforce /
n8n and as an opt-in path for Odoo. See [Connector Architecture](connector-architecture.md).

---

## By role

### Building the Node (mass market)
- [Launcher Architecture](launcher-architecture.md)
- [System Requirements](system-requirements.md)
- [Getting Started — Path A](getting-started.md#path-a-the-desktop-node-mass-market)

### Building the Coordinator (enterprise)
- [Getting Started — Path B](getting-started.md#path-b-the-coordinator-enterprise--server)
- [Architecture](Architecture.md)
- [Database Schema](database-schema.md)
- [Environment Variables](environment-variables.md)
- [Security](../governance/security.md)

### Building agents
- [Building Agents](building-agents.md)
- [LangGraph Supervisor State Machine](langgraph-supervisor-state-machine.md)
- [Self-Improving Loop](self-improving-loop.md)
- [Good Answer Fine-Tuning Loop](good-answer-fine-tuning-loop.md)
- [Distributed GPU Network — Trusted vs Untrusted](distributed-gpu-network-trusted-vs-untrusted.md)

### Building connectors
- [Connector Architecture](connector-architecture.md) — **read this first**
- [Odoo Connector](odoo-connector.md) — `odoo-proxy` deep dive (fast path)
- [MCP Gateway](mcp-gateway.md) — SAP / Salesforce / n8n, opt-in Odoo
- [Building Odoo Modules](building-odoo-modules.md) — optional connector
- [Module Installation Order](module-installation-order.md) — optional connector

### Operations
- [Backup and Restore](backup-and-restore.md)
- [Performance Tuning](performance-tuning.md)
- [Troubleshooting](troubleshooting.md)
- [Glossary](glossary.md)
- [FAQ](faq.md)
- [API Reference](api-reference.md)
- [API Examples](api-examples.md)

### Integrating inference engines
- [NVIDIA Dynamo Integration](nvidia-dynamo-integration.md)
- [KAI Scheduler Integration](kai-scheduler-integration.md)
- [Grove Integration](grove-integration.md)
- [WireGuard](wireguard.md)

---

## What you can build

### New LangGraph agents
Add agents to handle recruitment, lead-gen, GPU management, vision, and
domain-specific flows. → [Building Agents](building-agents.md)

### New business-domain modules (in the Odoo connector)
Custom Odoo models, views, and workflows for tenants that opt into the Odoo
connector. → [Building Odoo Modules](building-odoo-modules.md)

### New MCP connectors
Expose NETTRADES inference to external systems (SAP, Salesforce, n8n). →
[Connector Architecture](connector-architecture.md)

### Self-improving loop extensions
Extend the Good Answer → fine-tune → deploy loop. →
[Self-Improving Loop](self-improving-loop.md)

### Fairness & bias detection
Adjust thresholds, add protected attributes, wire audit logging. →
[Governance → Security](../governance/security.md)

---

## Project status (as of 2026-12-05)

| Area | Status | Notes |
| :--- | :--- | :--- |
| Coordinator baseline | ✅ **Verified** | `verify-deployment.sh` → PASS: 27 WARN: 0 FAIL: 0 |
| OpenBao (ADR-020) | ✅ Live | Unsealed, AppRole in Phase 3 |
| Three-DB split | ✅ Verified | `odoo`, `nettrades_infra`, `checkpoints` |
| Odoo modules (14) | ✅ Install cleanly | Optional connector path |
| `odoo-proxy` (fast path) | ✅ Stable | **Kept** — not retired in Phase 4 |
| MCP Gateway | ⏳ Phase 4 | SAP / Salesforce / n8n |
| Node installer (zero-Docker) | ⏳ **Phase 2** | Signed installers per OS |
| Graceful shutdown (`draining`) | ⏳ **Phase 0** | Heartbeat flag |
| Fast-path `/v1/chat/completions` | ⏳ **Phase 1** | Valkey routing + minimal checkpoint |
| Native identity (RLS) | ⏳ **Phase 3** | pbkdf2_sha512 + argon2id dual-hash |
| Hub federation | ⏳ Phase 3.5+ | Not required for self-hosted use |

See [STRATEGIC-ROADMAP.md](STRATEGIC-ROADMAP.md) for the phase-by-phase plan.

---

## Code standards

- **Python:** PEP 8, type hints, docstrings. `ruff` + `mypy` in CI.
- **Odoo modules (optional connector):** OCA conventions, LGPL-3.0.
- **Core (`src/`):** AGPL-3.0. **Zero `import odoo`** (Invariant #3, enforced by CI).
- **JavaScript:** Owl (Odoo) / standard ESM (Launcher).
- **XML:** prefix IDs with module name.
- **Commit messages:** imperative mood, one logical change per PR.

---

## Contributing

- Read [`CONTRIBUTING.md`](../governance/contributing.md) first.
- **CLA required** for all contributors.
- **LGPL-3.0** for Odoo modules; **AGPL-3.0** for `src/`.
- All PRs require review. Baseline must stay green.

---

## Support

- **Issues:** [github.com/nettrades/nettrades-platform/issues](https://github.com/nettrades/nettrades-platform/issues)
- **Discord:** [nettrades community](https://discord.gg/nettrades) (coming soon)
- **Email:** [dev@nettrades.ai](mailto:dev@nettrades.ai)

---

## Archived documentation

The following directories contain retired material — **do not use for new work**:

- `docs/archive/old-topology/` — Hub/Sub-Hub/Spoke WSL/V100-era docs
- `docs/archive/pre-two-tier/` — pre-Node deployment-perspective diagrams
- `docs/archive/demo-2026/` — Qatar Foundation demo snapshot

