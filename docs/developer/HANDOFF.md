# HANDOFF — NETTRADES Platform

**Last updated:** 2026-12-05
**Current milestone:** POST-DEMO — Architecture Stabilization & Strategic Decoupling
**Verified Baseline:** `PASS: 27  WARN: 0  FAIL: 0` (via `./scripts/verify-deployment.sh`)

Read this file first. It is the single source of truth for "where things are." It gets updated in place; do not create dated successors to it.

---

## 1. Where things are now

- **The Qatar Foundation Demo is COMPLETE.** The physical demo hardware (4× V100, 6× AMD RX 6700 XT) has been retired. The WSL2 dev box (host `DESKTOP-TH432JK`, RTX 5070 Ti) is the primary reference environment.
- **The baseline is fully verified.** The OpenBao secret store (ADR-020) is running and unsealed. The three-database split (`odoo`, `nettrades_infra`, `checkpoints`) is fully operational. All 14 NETTRADES Odoo modules install cleanly.
- **The strategic direction has shifted.** We are moving from a monolithic "Hub/Sub-Hub/Spoke" topology to a **Two-Tier Architecture**:
  1.  **NETTRADES Node** (Mass Market): Zero-dependency desktop app (no Docker, no WSL2).
  2.  **NETTRADES Coordinator** (Enterprise): Docker-based governance, RBAC, and routing. Odoo is becoming an *optional* MCP connector.

**Verification:** `./scripts/verify-deployment.sh` runs 27 checks against the running stack. It **must** exit 0 before any merge to `dev-deployment1`.

---

## 2. What works today

| Component | Status | How to verify |
| :--- | :--- | :--- |
| Clean install from scratch | ✅ | `./scripts/destroy-rebuild.sh` |
| OpenBao Secret Store (ADR-020) | ✅ | `verify-deployment.sh` (Milestone 9) |
| Three-database split | ✅ | `verify-deployment.sh` (Milestone 2) |
| All 14 Odoo modules install | ✅ | `verify-deployment.sh` (Milestone 3) |
| Odoo 20 readiness (`_sql_constraints`) | ✅ | `verify-deployment.sh` (Milestone 4) |
| LangGraph checkpointer isolated | ✅ | `docker compose exec postgres psql -U odoo -d checkpoints -c '\dt'` |
| Graceful Shutdown (`draining: true`) | ⏳ Pending | Phase 0 of Roadmap |
| Native Node Installer | ⏳ Pending | Phase 2 of Roadmap |

---

## 3. The Strategic Roadmap (What to do next)

The detailed engineering execution plan is in **`docs/developer/STRATEGIC-ROADMAP.md`**. 

The strict dependency order for the next phases is:

1. **Phase 0: Documentation Sync & Graceful Shutdown** 
   - Update `Architecture.md` to reflect OpenBao and the 3-DB split.
   - Implement `draining: true` heartbeats in `scripts/spoke-agent.py` and `src/core/node_health.py` so shutting down a node stops new requests immediately.
2. **Phase 1: Decouple Control Plane** 
   - Remove Odoo from the inference hot-path. `langgraph-server` and `nettrades-ui` must run and route traffic even if the `odoo` container is stopped.
3. **Phase 2: Native Node Installer** 
   - Build the 60-second, zero-Docker installer for Windows/macOS/Linux.
4. **Phase 3: Identity & Scale** 
   - Migrate `res.users` to PostgreSQL RLS with Argon2id/PBKDF2 dual-hashing.
5. **Phase 4: MCP Server** 
   - Retire `odoo-proxy` and replace it with a standard MCP Gateway for Odoo/Salesforce/SAP.

---

## 4. Non-Negotiable Engineering Invariants

Every agent session and pull request **MUST** enforce these rules:

1. **Never silently downgrade models.** If a pinned RPC cluster fails, fail loudly with HTTP 503 + `Retry-After: 30`. Never fall back to a smaller model.
2. **Zero Odoo imports in `src/core/`.** The control plane must read/write to `nettrades_infra`, `checkpoints`, Valkey, and OpenBao. It must **not** use Odoo JSON-RPC.
3. **Runtime artifacts are gitignored.** `hub-manifest.json`, `rpc.env`, `*.log`, and `deploy/docker/secrets/` must never be committed.
4. **No secrets in git.** `.env.example` has placeholders. Live secrets go in `.env` or OpenBao.
5. **OpenBao Raft config is mandatory.** The `cluster_address = "0.0.0.0:8201"` in `docker-compose.yaml` is required for Raft storage. Do not remove it.

---

## 5. How to work on this codebase

**First 5 minutes on any new session:**
```bash
cd ~/nettrades-platform
git pull origin dev-deployment1
./scripts/verify-deployment.sh          # → know current state (expect 27/27)
```

### Before committing:

```bash

./scripts/verify-deployment.sh
# Must output: PASS: 27  WARN: 0  FAIL: 0
```

### Rules:

* Do not create dated `HANDOFF-YYYY-MM-DD.md` files. Update this file in place.

* Do not commit `.env`, `hub-manifest.json`, `rpc.env`, `secrets/`, or `__pycache__/`.

* Do not add machine-specific IPs to any tracked file. Use `$HOST_IP`, `<spoke-host>`, etc.

* Do not depend on the retired demo hardware. Reference it only in` docs/archive/`.

## 6. Known Issues & Gotchas

| Issue |Severity | Workaround |	Tracked in |
| :--- | :--- | :--- | :--- |
| `python-avahi` missing in Odoo container |	Low |	mDNS disabled; use `--config-file` for spokes	| `BUG-CATALOG.md` |
| Duplicate field labels in `nettrades_bridge.route` |	Cosmetic |	None needed |	`BUG-CATALOG.md` |
| `odoo-proxy` uses fixed admin UID |	Medium |	Deferred until Phase 4 (MCP) |	`BUG-CATALOG.md` |
| `verify-deployment.sh` needs `chmod +x` |	Low |	Run `chmod +x scripts/*.sh` first |	N/A |

## 7. Getting Help

* `docs/developer/STRATEGIC-ROADMAP.md` — The authoritative guide for product strategy and execution phases.

* `docs/developer/Architecture.md` — The "as-built" architecture diagrams.

* `DECISIONS.md` — Architectural Decision Records (ADRs).

* `BUG-CATALOG.md` — Open bugs and their status.

* `docs/archive/demo-2026/` — Historical context (do not deploy from these).