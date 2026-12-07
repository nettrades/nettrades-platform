# HANDOFF — NETTRADES Platform

**Last updated:** 2026-12-07
**Current milestone:** Security hardened, maintainability work next
**Verified baseline:** `PASS: 32  WARN: 0  FAIL: 0` (run `./scripts/verify-deployment.sh`)

## Where things are

The Coordinator stack is fully deployed and hardened. The 17 security
patches from the recent review are merged into `main` at `da9252d`, along
with the OpenBao 2.7.3 recovery-token fix and the test fixes. `dev-deployment1`
is at the same commit.

Tests:
- 332 fast tests pass (`cd src/core && pytest tests -q --deselect tests/test_openbao_init.py`)
- 28 real-server OpenBao tests pass on 2.7.3 (`BAO_BIN=/tmp/openbao-2.7.3/bao pytest tests/test_openbao_init.py -q`)

## What's next (production maintainability)

The platform works on this hub. It does not yet work on 10,000 hubs we've
never seen, because there is no upgrade path, no migrations, no scheduled
backups, and no operator-facing status/doctor commands. That work is
described in `docs/developer/STRATEGIC-ROADMAP.md` under Phase A.

## Reading order

1. `README.md` — project overview
2. `docs/developer/STRATEGIC-ROADMAP.md` — phased plan
3. `docs/developer/Architecture.md` — three-tier topology
4. `DECISIONS.md` — ADRs (020 = OpenBao, 021 = three-tier, 022 = bootstrap .env)
5. [GitHub Issues](https://github.com/nettrades/nettrades-platform/issues) — open issues and roadmap tasks

## How to work on this

    cd ~/nettrades-platform
    ./scripts/verify-deployment.sh        # current state
    # ...make changes on a feature branch...
    cd src/core && source .venv/bin/activate
    pytest tests -q --deselect tests/test_openbao_init.py   # 332 passed
    cd ../..
    ./scripts/verify-deployment.sh        # still 32 PASS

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
| `python-avahi` missing in Odoo container |	Low |	mDNS disabled; use `--config-file` for spokes	| #6 |
| Duplicate field labels in `nettrades_bridge.route` |  Cosmetic |      None needed |   (not tracked — cosmetic) |
| `odoo-proxy` uses fixed admin UID |   Medium |        Deferred until Phase 4 (MCP) |  [#3](https://github.com/nettrades/nettrades-platform/issues/3) |
| `verify-deployment.sh` needs `chmod +x` |	Low |	Run `chmod +x scripts/*.sh` first |	N/A |

## 7. Getting Help

* `docs/developer/STRATEGIC-ROADMAP.md` — The authoritative guide for product strategy and execution phases.

* `docs/developer/Architecture.md` — The "as-built" architecture diagrams.

* `DECISIONS.md` — Architectural Decision Records (ADRs).

* [GitHub Issues](https://github.com/nettrades/nettrades-platform/issues) — Open bugs and their status.

* `docs/archive/demo-2026/` — Historical context (do not deploy from these).