# Developer Documentation

Welcome. **Read in this order on any new session:**

1. **[Architecture](architecture.md)** — the target three-tier topology.
2. **[Strategic Roadmap](STRATEGIC-ROADMAP.md)** — the phase you are executing.
3. **[Handoff](HANDOFF.md)** — verified current state.

---

## The Three Tiers (context for every page below)

| Tier | Role | Lives in |
| :--- | :--- | :--- |
| **Node** | Desktop app, zero-Docker, pools local GPUs | `launcher/`, native `llama-server` |
| **Coordinator** | Enterprise control plane (per ADR-006) | `src/core/`, `deploy/docker/` |
| **Hub** | Public marketplace / federation (nettrades.ai) | Managed SaaS — not in this repo |

Odoo is an **optional connector**, not a core dependency. The fast path for
Odoo is `odoo-proxy` (JSON-2, pooled). MCP is available for SAP / Salesforce /
n8n and as an opt-in path for Odoo. See [Connector Architecture](connector-architecture.md).

---

## By role

### Building the Node (mass market)
- [Node architecture](node-architecture.md) — Go daemon, process supervision, no WSL
- [Launcher Architecture](launcher-architecture.md)
- [System Requirements](system-requirements.md)

### Building the Coordinator (enterprise)
- [Getting Started — Path B](getting-started.md#path-b-the-coordinator-enterprise-server)
- [Architecture](architecture.md)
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
- [Odoo exit plan](odoo-exit-plan.md): core functionality leaves Odoo; Odoo becomes a connected system through the Connector Gateway
- [Odoo Connector](odoo-connector.md) — `odoo-proxy` deep dive (fast path)
- **MCP Gateway** — SAP / Salesforce / n8n, opt-in Odoo. *(Documentation is a Phase 4 deliverable; see [Connector Architecture](connector-architecture.md) for the current state.)*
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

## Project status (as of 2026-12-08)

| Area | Status | Notes |
| :--- | :--- | :--- |
| Coordinator baseline | ✅ **Verified** | `verify-deployment.sh` → WARN: 0 FAIL: 0 (legacy full-stack profile) |
| OpenBao (ADR-022) | ✅ Live | Unsealed, AppRole in Phase 3 |
| Three-DB split | ✅ **Schema exists**; runtime split pending | `odoo`, `nettrades_infra`, `checkpoints` — see Phase 1 |
| Odoo modules (14) | ✅ Install cleanly | Optional connector path |
| `odoo-proxy` (fast path) | ✅ Stable | **Kept** — not retired in Phase 4 (ADR-027) |
| MCP Gateway | ⏳ Phase 4 | SAP / Salesforce / n8n |
| Node installer (zero-Docker) | ⏳ **Phase 2** | Signed installers per OS |
| Graceful shutdown (`draining`) | ⏳ **Phase 0** | Heartbeat flag |
| Fast-path `/v1/chat/completions` | ✅ Shipped (#26) | Application keys (#179); [Inference API](inference-api.md) |
| AI Router | ✅ Shipped (#250, #435) | Speed, load, failover and the model `auto`, for the NODEs and registered engines; [AI Router](ai-router.md) |
| Native identity (RLS) | ⏳ **Phase 3** | pbkdf2_sha512 + argon2id dual-hash (ADR-028) |
| Hub federation | ⏳ Phase 5+ | Not required for self-hosted use |

See [STRATEGIC-ROADMAP.md](STRATEGIC-ROADMAP.md) for the phase-by-phase plan.

---

## Code standards

- **Python:** PEP 8, type hints, docstrings. `ruff` + `mypy` in CI.
- **Odoo modules (optional connector):** OCA conventions, LGPL-3.0.
- **Core (`src/`):** PDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial (ADR-016). **Zero `import odoo`** (Invariant #3, enforced by CI).
- **JavaScript:** Owl (Odoo) / standard ESM (Launcher).
- **XML:** prefix IDs with module name.
- **Commit messages:** imperative mood, one logical change per PR.

---

## Contributing

- Read [CONTRIBUTING.md](https://github.com/nettrades/nettrades-platform/blob/main/CONTRIBUTING.md) first.
- **CLA required** for all contributors.
- **LGPL-3.0** for Odoo modules; **PDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial** for `src/` (ADR-016).
- All PRs require review. Baseline must stay green.

---

## Support

- **Issues:** [github.com/nettrades/nettrades-platform/issues](https://github.com/nettrades/nettrades-platform/issues)
- **Discord:** [nettrades community](https://discord.gg/nettrades) (coming soon)
- **Email:** [dev@nettrades.ai](mailto:dev@nettrades.ai)

---

## Archived documentation

The following directories contain retired material — **do not use for new work**:

- `docs/archive/` — earlier handoffs, state snapshots and the December 2026 bug catalogue. They use the tier names from before ADR-031.
---

## Archived documentation

`docs/archive/` holds dated snapshots and superseded material. **Reference only — do not use for new work.**

- [`docs/archive/README.md`](../archive/README.md) — full index of dated handoffs, state snapshots, and the original bug catalog
- [`docs/archive/CURRENT-STATE-2026-11-29.md`](../archive/CURRENT-STATE-2026-11-29.md) — historical snapshot; consult the GitHub issue tracker for current status
- [`docs/archive/BUG-CATALOG-2026-12-07.md`](../archive/BUG-CATALOG-2026-12-07.md) — historical bug reasoning; current issues are in [GitHub Issues](https://github.com/nettrades/nettrades-platform/issues)
