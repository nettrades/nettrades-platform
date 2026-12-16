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
| **M1 — NODE 1.0** | Q1 2027 | Signed installers with silent, staged auto-update, CUDA/Metal/MLX engines, streamed chat, VRAM admission, model search; LM Studio parity |
| **M2 — Coordinator without Odoo** | Q1–Q2 2027 | Control plane off Odoo, OpenAI-compatible API, NODE enrolment, automatic Coordinator updater (signed manifests, maintenance windows, automatic rollback), tested backups |
| **M3 — Enterprise Coordinator** | Q2–Q3 2027 | SSO/SCIM, row-level security, HA tier, audit export, air-gapped install, signed images and SBOMs, pen test |
| **M4 — Platform contract** | Q3 2027 | Public API v1, SDKs and CLI, MCP server, connectors to Odoo/SAP/Salesforce/n8n, docs portal |
| **M5 — Federation** | Q4 2027 | Coordinators of one organisation share capacity: direct peering or a broker (HUB or self-hosted), residency rules, audit on both sides |
| **M6 — HUB marketplaces** | 2028 | GPU and expert marketplaces that respect data classification |

Parked until later milestones (ADR-039): robotics and vision agents;
recruitment, freelance and lead-generation agents; the self-improving and
fine-tuning pipelines; the fairness module; the Odoo marketplace modules
(frozen).
