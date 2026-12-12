# NETTRADES Roadmap

## Source of truth

This file is a **summary**. The work queue is
[GitHub Issues](https://github.com/nettrades/nettrades-platform/issues),
filtered by `label:p0` for blockers. The roadmap is a narrative; the
issues are the log.

Our roadmap is strictly driven by the engineering execution plan. 

Please read the authoritative, agent-ready roadmap here:
👉 **[STRATEGIC-ROADMAP.md](../developer/STRATEGIC-ROADMAP.md)**

## Current phases

- **Phase 1 — Decouple the control plane from Odoo.** Node registry,
  session binding, failover state, admin audit, and secrets move to the
  Coordinator database (ADR-020, ADR-022). Exit criterion: stop Odoo;
  Demo claims 2 and 4 still pass.
- **Phase 2 — Zero-Docker Node installer.** Signed installer per
  platform, bundled `llama-server`, SQLite + OS keychain (ADR-025, ADR-026).
- **Phase 3 — Multi-tenant identity.** PostgreSQL RLS, `tenant_id`
  (ADR-028), transaction control at the connector boundary (ADR-029).
- **Phase 4 — Hub tier.** GPU marketplace, Ask Someone, federation.
  *(not yet started; separate repo or separate deployment)*