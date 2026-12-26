# NETTRADES Roadmap

## Source of truth

This file is a **summary**. The authoritative roadmap is
👉 **[STRATEGIC-ROADMAP.md](../developer/STRATEGIC-ROADMAP.md)**. If the two
disagree, that file is correct and this one must be fixed.

The work queue is
[GitHub Issues](https://github.com/nettrades/nettrades-platform/issues),
filtered by `label:p0` for blockers.

## Goal

The most widely used Sovereign AI Platform for autonomous enterprises: easy to
install and **upgrade automatically on every tier with no data migration
work** (ADR-041), easy to connect, secure, production grade, and an engine
that companies build on.

Three tiers: **HUB** (nettrades.ai, a data centre or the main website),
**Coordinator** (one per network; coordinates the NODEs on that network),
**NODE** (one per computer). An organisation with several networks runs
several Coordinators, which can federate, directly or through the HUB as a
content-blind broker. See ADR-031 and ADR-040.

## Milestones

| Milestone | When (estimate) | Outcome |
|---|---|---|
| **M0 — Stabilise** | Dec 2026 – Jan 2027 | Security review closed; Coordinator schema migrations run automatically on upgrade; Cyber Resilience Act reporting channel and runbook in place; images pinned by digest; alerts and lint debt paid down; docs agree |
| **M1 — NODE 1.0** | Q1 2027 | Signed installers with silent, staged auto-update, CUDA/Metal/MLX engines, streamed chat, VRAM admission, model search; LM Studio parity; host safety and application keys |
| **M2 — Coordinator without Odoo** | Q1–Q2 2027 | Control plane off Odoo, Connector Gateway, OpenAI-compatible API, NODE enrolment and fleet (discovery, pairing codes, fleet tokens, model cache), one NODE daemon for every role, provider registry (Dynamo, external AI providers), application keys, automatic Coordinator updater (signed manifests, maintenance windows, automatic rollback), tested backups |
| **M3 — Enterprise Coordinator** | Q2–Q3 2027 | Expert review inside the organisation (expert loop stage A); SSO (OIDC and SAML)/SCIM, workspaces, placement by policy with priorities, quotas and budgets, row-level security, HA tier, audit export, air-gapped install, signed images and SBOMs, pen test |
| **M4 — Platform contract** | Q3 2027 | Expert loop stages B–C: fine-tuning from reviews behind an evaluation gate; Public API v1 (with the Review API), SDKs and CLI, MCP server, connectors to Odoo/SAP/Salesforce/n8n, docs portal |
| **M5 — Federation** | Q4 2027 | Coordinators of one organisation share capacity: direct peering or a broker (HUB or self-hosted), residency rules, audit on both sides |
| **M6 — HUB marketplaces** | 2028 | GPU marketplace (reserved and interruptible listings), and the expert marketplace (Ask Someone) feeding each organisation's loop, respecting data classification |

**The expert loop is core** (ADR-039). An AI answer can be reviewed by an
expert or handed to a human. The reviews become the organisation's own
training data, and its model improves only after passing an evaluation gate.
The loop is built on the Coordinator (M3–M4), with outside experts through
the HUB (M6).

Parked (ADR-039): robotics and vision agents. The Coordinator now has its own
[fairness checks](../developer/fairness.md) of the models (#276), in place of the
Odoo module. The recruitment, freelance and lead-generation agents are kept, to be
reworked for this vision. The prototypes of the loop and the
marketplaces no longer run; what is still needed of them is rebuilt.
