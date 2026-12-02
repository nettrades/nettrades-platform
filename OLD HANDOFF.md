# HANDOFF - NETTRADES Platform

**Last updated:** 2026-11-30
**Current milestone:** POST-DEMO to test the distributed sovereign inference across heterogeneous hardware, with fail-loud failover is - (DONE)

Read this file first. It is the single source of truth for "where things are". It gets updated in place; do not create dated successors to it

---

## 1. Where things are now

**DEMO: COMPLETE.** Distributed inference across heterogeneous hardware (4× V100 + 6× AMD RX 6700 XT), fail-loud failover working. The demo hardware has been retired.

**Current baseline is production-quality for greenfield installs.** Three-database split done (odoo / nettrades_infra / checkpoints). All 14 modules install with zero warnings. Odoo 20 readiness complete (`_sql_constraints` → `models.Constraint` everywhere). Access rules defined for every model.

**Next milestone: decouple core NETTRADES functionality from Odoo.** Odoo becomes one connector among many (Salesforce, SAP). See §4.

**Verification:** `./scripts/verify-deployment.sh` runs 30+ checks against the running stack. Must pass before any merge to `dev-deployment1`.

---

## 2. Architecture (invariants)

These invariants must hold at all times. If a change would violate one, stop and write an ADR in `DECISIONS.md` first.

1. **Odoo is a connector, not a source of truth.** (Transitional — see §4.) Business logic belongs in `src/`, not in Odoo models.
2. **Three databases, three responsibilities:**
   - `odoo` — Odoo's own tables (ir_model, res_users, etc.) — only when Odoo is deployed
   - `nettrades_infra` — operational telemetry (heartbeats, saga logs, secrets, etc.)
   - `checkpoints` — LangGraph execution state only
3. **The Enterprise Gateway (odoo-proxy) is the only path from NETTRADES to Odoo.** No direct Odoo access from Launcher, UI, or LangGraph.
4. **No secrets in git.** `.env.example` has placeholders. Live secrets only in `.env` (gitignored).
5. **Runtime artifacts are gitignored.** `hub-manifest.json`, `rpc.env`, `*.log`, `__pycache__/`. The rule: if `phase-deploy.sh` writes it, gitignore it.

---

## 3. What works today

| Component | Status | How to verify |
|---|---|---|
| Clean install from scratch | ✅ | `./scripts/clean-deploy.sh --yes` |
| All 14 Odoo modules install | ✅ | `./scripts/verify-deployment.sh` |
| Three-database split | ✅ | `./scripts/verify-deployment.sh` |
| Odoo 20 readiness | ✅ | `grep -rn _sql_constraints odoo-modules/` returns nothing active |
| Access rules complete | ✅ | Install log has 0 "have no access rules" lines |
| Launcher builds | ✅ | `ls launcher/dist/*.AppImage` |
| LangGraph checkpointer isolated | ✅ | `docker compose exec postgres psql -U odoo -d checkpoints -c '\dt'` |
| Hub / spoke registration | ✅ (tested with demo hardware, now retired) | `curl localhost:8000/nodes` |
| Fail-loud failover | ✅ (tested with demo hardware, now retired) | `scripts/rehearse-demo.sh` |

---

## 4. Bugs found and closed

See `BUG-CATALOG.md` for the complete list with root causes. 

---

## 5. Next milestone: Decouple from Odoo

**Why:** Odoo 19 → 20 → 21 → 22 introduces breaking changes every 18 months. Business logic must not sit inside Odoo's ORM if the platform is meant to be independent of Odoo's release cycle.

**Target architecture:** Odoo is one connector among many. NETTRADES owns the business entities. The Launcher, UI, and LangGraph talk to a NETTRADES-owned API, not Odoo directly.

**Phased plan:** See `docs/developer/DECOUPLING-FROM-ODOO.md` (create it as part of Phase 0 — see §5).

**Phase 0 — Groundwork (1 week)**
- Write `docs/developer/DECOUPLING-FROM-ODOO.md` with the target architecture
- Write ADR-004: "NETTRADES owns business entities; Odoo is a connector"
- Create `src/db/` directory with the schema for `nettrades_core` database (parallel to `nettrades_infra`)

**Phase 1 — Read layer (2 weeks)**
- Build `src/api/` — FastAPI service exposing CRUD for every entity currently in `nettrades_core` / `nettrades_gpu_admin` / `nettrades_bridge`
- Dual-write pattern: writes go to both `nettrades_core` (new) and Odoo (existing)
- Launcher and UI prefer `src/api/`; fall back to `odoo-proxy` if `src/api/` unavailable

**Phase 2 — Write layer (2 weeks)**
- Flip the preference: `src/api/` is primary, Odoo is read-only mirror
- LangGraph supervisor uses `src/api/` for all business operations
- `odoo-proxy` becomes `odoo-connector` — syncs NETTRADES entities → Odoo when Odoo is present

**Phase 3 — Business logic (4+ weeks)**
- Move business logic from Odoo Python models into `src/services/`
- The 14 Odoo modules become thin UI shells that read from `src/api/` via JSON-RPC
- Odoo modules can be deprecated one at a time (start with `nettrades_gpu_admin`, `nettrades_self_improving`, `nettrades_fairness`)

**Phase 4 — Optional Odoo (2 weeks)**
- Make Odoo entirely optional. The platform runs without it.
- Deploy profiles: `--with-odoo`, `--without-odoo`, `--with-salesforce`, `--with-sap`
- If no business connector is deployed, the Launcher shows NETTRADES-native UI only

**Estimated total: 11-13 weeks of focused work.** Doable in one quarter if resourced.

---

## 6. How to work on this codebase

**First 5 minutes on any new session:**
```bash
cd ~/nettrades-platform
git pull origin dev-deployment1
./scripts/verify-deployment.sh          # → know current state
./scripts/install-modules.sh --upgrade --auto   # → ensure modules up to date
```


### Before committing:

```bash

./scripts/verify-deployment.sh
# must exit 0
```

### Rules:

* Do not create dated HANDOFF-YYYY-MM-DD.md files. Update this file in place.

* Do not commit .env, hub-manifest.json, rpc.env, __pycache__/.

* Do not add machine-specific IPs to any tracked file. Use $HOST_IP, <spoke-host>, etc.

* Do not depend on the retired demo hardware. Reference it only in docs/archive/.

---

## 7. Known issues

| Issue	| Severity | Workaround	| Tracked in |
|---|---|---|---|
| `python-avahi` / dbus not available in Odoo container	| Low	| mDNS auto-discovery disabled; spokes use `--config-file`	| `BUG-CATALOG.md` |
| Duplicate field labels in `nettrades_bridge.route` (`api_key`, `external_api_key`)	| Cosmetic	| None needed	| `BUG-CATALOG.md` |
| Duplicate field labels in `loop.cycle` (`trigger_name`, `name`)	| Cosmetic	| None needed	| `BUG-CATALOG.md` |
| `column "field_a"` / `column "field_c"` INFO/ERROR lines during `nettrades_bridge` load	| Cosmetic	| The `_sql_constraints` migration left dead SQL referencing non-existent columns — clean up in Phase 3	| `BUG-CATALOG.md` |
| `launcher/build/icon.png` in `.gitignore` but needed for builds	| Low	| Keep icons tracked; the `!` un-ignore rules handle it	| `BUG-CATALOG.md` |

---

## 8. Getting help

* `DECISIONS.md` — architectural decisions (ADRs), read before proposing structural changes

* `BUG-CATALOG.md` — open bugs and their status

* `docs/archive/demo-2026/` — historical context (do not deploy from these)

* `docs/developer/DECOUPLING-FROM-ODOO.md` — the plan for §4 (create it in Phase 0)

---

## 9. Odoo decoupling — the architectural direction


### The core problem

Today:

```
Launcher ─→ Odoo UI ─→ Odoo ORM (business logic + data)
UI ──────→ odoo-proxy ─→ Odoo JSON-RPC (business logic + data)
LangGraph ─→ odoo-proxy ─→ Odoo JSON-RPC (business logic + data)
```

Every business operation flows through Odoo's ORM. When Odoo 20 ships, `_sql_constraints` breaks. When Odoo 21 ships, something else breaks. When Odoo 22 ships, `attrs=` might come back for removal, `fields.Selection` might change signature, etc.

The business logic (failover hierarchy, GPU scheduling, fairness auditing) is **buried inside Odoo models** — which means it's coupled to Odoo's release cycle.

### The target

```
Launcher ─→ src/api/ (FastAPI) ─→ NETTRADES-owned entities (nettrades_core DB)
UI ──────→ src/api/ (same)
LangGraph ─→ src/api/ (same)

↓ (optional, when Odoo deployed)
odoo-connector ─→ Odoo (just business UI + reports)

```

**Key principle:** `src/api/` is the source of truth. Odoo is an *optional mirror*. If a customer wants Odoo, they get it. If they don't, they don't. Either way, the platform works.

### Concrete first steps (Phase 0 — 1 week)

**Step 1: Write `docs/developer/DECOUPLING-FROM-ODOO.md`**

This is not optional. It's the doc that guides the whole multi-month migration. Include:

- The current dependency graph (which modules depend on which Odoo models)
- The target architecture (as above)
- The four phases (Read → Write → Logic → Optional)
- The success criteria for each phase
- The rollback plan if a phase fails

**Step 2: Write ADR-005 in `DECISIONS.md`**

> **ADR-004: NETTRADES owns business entities; Odoo is a connector**
>
> **Status:** Accepted
>
> **Context:** Odoo major releases break backward compatibility every 18 months. Business logic in Odoo models means it breaks on every Odoo release. No live users yet, so migration cost is currently zero.
>
> **Decision:** Business entities move to a NETTRADES-owned database (`nettrades_core`). `src/api/` becomes the source of truth. Odoo becomes one connector among many (Salesforce, SAP, custom).
>
> **Consequences:** 11-13 week refactor in 4 phases. Launcher, UI, and LangGraph change to talk to `src/api/`. Odoo modules become thin UI shells (or are retired). ADR-001's "Odoo as single source of truth" is superseded.

**Step 3: Create `src/db/schema.sql` with the `nettrades_core` schema** or use files like the nettrades-platform\deploy\docker\init-db.sql and init-infra.sql

Start with one entity to prove the pattern — `nettrades_user` and `nettrades_project`. Mirrors Odoo's `nettrades_user` and `nettrades_project` but is owned by NETTRADES.

Conduct research on permissions as Odoo currently manages users and permissions.

```sql
-- src/db/schema.sql
-- NETTRADES core database — business entities owned by NETTRADES, not Odoo.

CREATE DATABASE nettrades_core;

\c nettrades_core;

CREATE TABLE nettrades_user (
    id BIGSERIAL PRIMARY KEY,
    partner_id BIGINT,  -- FK to Odoo res_partner if Odoo connected, NULL otherwise
    email VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    company_id BIGINT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE nettrades_project (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    owner_user_id BIGINT REFERENCES nettrades_user(id),
    company_id BIGINT,
    state VARCHAR(32) DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
```

That's it for Phase 0. Don't try to migrate all 30 tables at once. Prove the pattern with 2 entities, then scale.
Why this is safe

* No live users → no data migration to worry about

* No contract obligations → customers aren't using the platform yet

* Demo is done → no deadline pressure

* Verify script catches regressions → you'll know immediately if something breaks

Why you should do it

* Odoo's release cycle becomes irrelevant. Upgrade Odoo when you want. Or don't.

* The Launcher becomes a proper product. It's a desktop app for a NETTRADES service, not a thin wrapper around Odoo.

* The GPU marketplace, fairness, self-improving loop become first-class. They already live in Odoo models, but that's a temporary shape. In src/services/, they're real.











## 10. Known Dead Code / Latent Problems

These do not block the current build but are real.

### nettrades_self_improving/views/config_views.xml is dead

This file exists on disk but is not in the manifest. It declares the same XML IDs as `self_improving_config_views.xml`:

```text

view_self_improving_config_form
action_self_improving_config
```

If you ever add it to the manifest, the module will fail with a duplicate ID error.

**Recommended action:**  delete the file. It duplicates what's already in self_improving_config_views.xml and menu_views.xml (verify the latter before deleting). Nothing of value is lost.




### `scripts/audit-views.py` false positives on nested One2many

The audit script checks every `<field name="X"/>` inside `<arch>` against the view's root model. It does not switch context when entering a nested list inside a One2many or Many2many. So a form on `self.improving.config` with a nested list of `trigger.config` fields will report those fields as missing on `self.improving.config`.

Fix when ready: track a model-context stack in `check_view_file`. When you descend into `<field name="X">` where X is a relational field, switch to the comodel; pop on exit. Requires extending `parse_model_fields()` to record `(model, field) → comodel` for relational fields.

### `_sql_constraints` deprecation

Every module load prints 3–5 warnings like:

```text

Model attribute '_sql_constraints' is no longer supported, 
please define models.Constraint on the model.
```

Cosmetic in Odoo 19. Will break in Odoo 20. Batch migration: single commit across the codebase, ~4–6 hours.


### Prometheus `/metrics` 404 on Odoo

### Prometheus is scraping Odoo but Odoo does not expose `/metrics`. Either add the OCA `prometheus_exporter` module to the Odoo image or remove the scrape target from `prometheus.yml`. Not urgent.

## 11. Open Work (Priority Order)

### Immediate

1. Delete `nettrades_self_improving/views/config_views.xml` after verifying nothing else references it. Low-risk cleanup.

2. Verify `action_parse_cv` and `action_run_cycle` methods exist on `res.partner` and `self.improving.config` respectively. Buttons will silently fail on click if the methods don't exist.





    
## 12. Proposed Architecture

The platform is a three-layer stack. Business logic lives in Odoo's ORM. Agent infrastructure lives in a separate database. Distributed inference runs across hub, sub-hubs, and spokes.

```text

════════════════════════════════════════════════════════════════════════════════
 NETTRADES SOVEREIGN AI PLATFORM — Full Architecture
════════════════════════════════════════════════════════════════════════════════

╔═════════════════════════════════════════════════════════════════════════════╗
║  LAYER 4 — USER INTERFACES                                                  ║
╠═════════════════════════════════════════════════════════════════════════════╣
║                                                                             ║
║  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐           ║
║  │ NETTRADES        │  │ Odoo CE Admin    │  │ AI Chat UI       │           ║
║  │ Launcher         │  │ (Business UI)    │  │ (LangGraph UI)   │           ║
║  │ (Electron)       │  │                  │  │                  │           ║
║  │                  │  │ • Users          │  │ • Chat with AI   │           ║
║  │ • Deploy         │  │ • Companies      │  │ • Mark answers   │           ║
║  │ • Modules        │  │ • Projects       │  │ • Ask Someone    │           ║
║  │ • Containers     │  │ • Fields         │  │ • Review flags   │           ║
║  │ • Backup         │  │ • Reviews        │  │ • Dashboard      │           ║
║  │ • Credentials    │  │ • GPU nodes      │  │                  │           ║
║  │ • Monitor        │  │ • LLM config     │  │                  │           ║
║  └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘           ║
║           │                     │                     │                     ║
╚═══════════╪═════════════════════╪═════════════════════╪═════════════════════╝
            │                     │                     │
            │  (Docker socket)    │  (HTTP/8069)        │  (HTTP/3002)
            ▼                     ▼                     ▼
╔═════════════════════════════════════════════════════════════════════════════╗
║  LAYER 3 — ORCHESTRATION & GATEWAY                                          ║
╠═════════════════════════════════════════════════════════════════════════════╣
║                                                                             ║
║  ┌────────────────────────────────────────────────────────────────────────┐ ║
║  │  LangGraph Supervisor  (FastAPI :8000)                                 │ ║
║  │                                                                        │ ║
║  │  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐   │ ║
║  │  │ Intent       │ │ Session      │ │ Hardware     │ │ Recovery     │   │ ║
║  │  │ Router       │ │ Affinity     │ │ Selector     │ │ Coordinator  │   │ ║
║  │  │              │ │              │ │              │ │              │   │ ║
║  │  │ Reads intent │ │ Pins conv.   │ │ Dynamo >     │ │ Drains       │   │ ║
║  │  │ from Odoo    │ │ to backend   │ │ RPC > local  │ │ node, calls  │   │ ║
║  │  │ config       │ │ for session  │ │ > remote     │ │ compensator  │   │ ║
║  │  └──────┬───────┘ └──────┬───────┘ └──────┬───────┘ └──────┬───────┘   │ ║
║  │         │                │                │                │           │ ║
║  │         └────────────────┴────────────────┴────────────────┘           │ ║
║  │                                  │                                     │ ║
║  │                        Tool calls (JSON-RPC)                           │ ║
║  │                                  ▼                                     │ ║
║  │  ┌──────────────────────────────────────────────────────────────────┐  │ ║
║  │  │  Enterprise Gateway  (evolved from odoo_proxy :8090)             │  │ ║
║  │  │                                                                  │  │ ║
║  │  │  • API key validation     • Red/Yellow/Green mode enforcement    │  │ ║
║  │  │  • Rate limiting          • Tenant routing                       │  │ ║
║  │  │  • Tool whitelist         • Identity proxy (forwards session)    │  │ ║
║  │  │  • Audit logging          • Saga coordinator (cross-system)      │  │ ║
║  │  │                                                                  │  │ ║
║  │  │  Connector Registry:                                             │  │ ║
║  │  │  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐              │  │ ║
║  │  │  │ Odoo         │ │ Salesforce   │ │ SAP          │              │  │ ║
║  │  │  │ Connector    │ │ MCP Adapter  │ │ MCP Adapter  │              │  │ ║
║  │  │  │ (JSON-RPC)   │ │              │ │              │              │  │ ║
║  │  │  └──────┬───────┘ └──────┬───────┘ └──────┬───────┘              │  │ ║
║  │  └─────────┼────────────────┼────────────────┼──────────────────────┘  │ ║
║  └────────────┼────────────────┼────────────────┼─────────────────────────┘ ║
║               │                │                │                           ║
╚═══════════════╪════════════════╪════════════════╪═══════════════════════════╝
                │                │                │
                ▼                ▼                ▼
╔══════════════════════════════════════════════════════════════════════════════════════╗
║  LAYER 2 — BUSINESS SYSTEMS (Single source of truth per tenant)                      ║
╠══════════════════════════════════════════════════════════════════════════════════════╣
║                                                                                      ║
║  ┌──────────────────────────────────────┐   ┌──────────────────────────────────────┐ ║
║  │  Odoo CE + NETTRADES modules         │   │  External systems (optional)         │ ║
║  │  (Management plane)                  │   │                                      │ ║
║  │                                      │   │  ┌────────────┐  ┌────────────┐      │ ║
║  │  ┌──────────────────────┐            │   │  │ Salesforce │  │ SAP        │      │ ║
║  │  │ 10 core modules      │            │   │  │ (CRM)      │  │ (ERP)      │      │ ║
║  │  │ • core               │            │   │  └────────────┘  └────────────┘      │ ║
║  │  │ • queue              │            │   │                                      │ ║
║  │  │ • notifications      │            │   │  Any system exposing an MCP server   │ ║
║  │  │ • llm_config         │            │   │  can be plugged in via the gateway.  │ ║
║  │  │ • ask_someone        │            │   │                                      │ ║
║  │  │ • good_answer        │            │   └──────────────────────────────────────┘ ║
║  │  │ • fairness           │            │                                            ║
║  │  │ • data_collection    │            │   All 12 modules install into ONE          ║
║  │  │ • loop               │            │   Odoo instance per tenant.                ║
║  │  │ • self_improving     │            │                                            ║
║  │  │ • bridge             │            │   Every business entity lives in           ║
║  │  │ • gpu_admin          │            │   Odoo's ORM tables. No duplicate          ║
║  │  │ • trigger            │            │   raw SQL for the same entities.           ║
║  │  │ • wireguard          │            │                                            ║
║  │  │ • onboarding         │            │                                            ║
║  │  └──────────────────────┘            │                                            ║
║  │                                      │                                            ║
║  │  PostgreSQL 17 (Odoo DB)             │                                            ║
║  │  ┌──────────────────────────────────┐│                                            ║
║  │  │ ORM tables                       ││                                            ║
║  │  │ • nettrades_user                 ││                                            ║
║  │  │ • nettrades_project              ││                                            ║
║  │  │ • nettrades_field                ││                                            ║
║  │  │ • gpu_node, gpu_cluster          ││                                            ║
║  │  │ • good_answer_vote               ││                                            ║
║  │  │ • ft_dataset, ft_training_job    ││                                            ║
║  │  │ • data_episode, data_annotation  ││                                            ║
║  │  │ • nettrades_fairness_audit, _flag││                                            ║
║  │  │ • loop_cycle, trigger_config     ││                                            ║
║  │  └──────────────────────────────────┘│                                            ║
║  │                                      │                                            ║
║  │  LangGraph Checkpoints               │                                            ║
║  │  ┌──────────────────────┐            │                                            ║
║  │  │ checkpoint tables    │            │                                            ║
║  │  │ • checkpoints        │            │                                            ║
║  │  │ • checkpoint_writes  │            │                                            ║
║  │  │ • checkpoint_blobs   │            │                                            ║
║  │  └──────────────────────┘            │                                            ║
║  └──────────────────────────────────────┘                                            ║
║                                                                                      ║
║  ┌────────────────────────────────────────────────────────────────────────┐          ║
║  │  NETTRADES Agent Infrastructure Database  (separate PostgreSQL DB)     │          ║
║  │                                                                        │          ║
║  │  • nettrades_gpu_nodes          — heartbeats, telemetry                │          ║
║  │  • nettrades_queue_tasks        — inference job dispatch               │          ║
║  │  • nettrades_pwa_cache          — offline agent cache                  │          ║
║  │  • nettrades_saga_log           — cross-system coordination state      │          ║
║  │  • nettrades_compensation_registry — saga rollback actions             │          ║
║  │  • nettrades_idempotency_keys   — retry safety                         │          ║
║  │                                                                        │          ║
║  │  Rationale: operational telemetry, not business data.                  │          ║
║  │  Independent of which CRM/ERP the tenant uses. Unaffected by           │          ║
║  │  Odoo upgrades. Separate backup lifecycle.                             │          ║
║  └────────────────────────────────────────────────────────────────────────┘          ║
║                                                                                      ║
╚══════════════════════════════════════════════════════════════════════════════════════╝

╔══════════════════════════════════════════════════════════════════════════════╗
║  LAYER 1 — DISTRIBUTED INFERENCE (Physical topology)                         ║
╠══════════════════════════════════════════════════════════════════════════════╣
║                                                                              ║
║  ┌────────────────────────────────────────────────────────────────────────┐  ║
║  │  HUB  (nettrades.ai)                                                   │  ║
║  │                                                                        │  ║
║  │  Data-centre infrastructure:                                           │  ║
║  │  ┌──────────────────────┐   ┌──────────────────────┐                   │  ║
║  │  │ Dynamo + vLLM        │   │ Odoo CE + NETTRADES  │                   │  ║
║  │  │ (H200 + NVLink)      │   │ (governance)         │                   │  ║
║  │  │                      │   │                      │                   │  ║
║  │  │ Tensor parallelism   │   │ • Multi-tenant DB    │                   │  ║
║  │  │ 1 model / N GPUs     │   │ • Billing            │                   │  ║
║  │  └──────────┬───────────┘   └──────────────────────┘                   │  ║
║  │             │                                                          │  ║
║  │             │  Session affinity by X-Dynamo-Session-ID                 │  ║
║  │             │                                                          │  ║
║  └─────────────┼──────────────────────────────────────────────────────────┘  ║
║                │                                                             ║
║                │  WireGuard mesh (10.100.0.0/24)                             ║
║                │  HTTPS + mTLS for control plane                             ║
║                ▼                                                             ║
║  ┌─────────────────────────────┐  ┌─────────────────────────────┐            ║
║  │  SUB-HUB  (Client A)        │  │  SUB-HUB  (Client B)        │            ║
║  │                             │  │                             │            ║
║  │  • Own Odoo CE instance     │  │  • Own Odoo CE instance     │            ║
║  │  • Own NETTRADES modules    │  │  • Own NETTRADES modules    │            ║
║  │  • Local policy + rules     │  │  • Local policy + rules     │            ║
║  │  • Local LLM cache          │  │  • Local LLM cache          │            ║
║  │  • GPU cluster controller   │  │  • GPU cluster controller   │            ║
║  │  • Sub-hub WireGuard server │  │  • Sub-hub WireGuard server │            ║
║  │                             │  │                             │            ║
║  │  ┌────────────────────────┐ │  │  ┌─────────────────────────┐│            ║
║  │  │ llama.cpp RPC master   │ │  │  │ llama.cpp RPC master    ││            ║
║  │  │ (pipeline parallel)    │ │  │  │ (pipeline parallel)     ││            ║
║  │  │ on Windows or llama.cpp│ │  │  │ on Windows or llama.cpp ││            ║
║  │  │ RPC master & Dynamo    │ │  │  │ RPC master & Dynamo     ││            ║
║  │  │  + vLLM on Ubuntu      │ │  │  │ + vLLM on Ubuntu        ││            ║
║  │  └──────────┬─────────────┘ │  │  └──────────┬──────────────┘│            ║
║  │             │               │  │             │               │            ║
║  │             │ rpc://        │  │             │ rpc://        │            ║
║  │             │               │  │             │               │            ║
║  └─────────────┼───────────────┘  └─────────────┼───────────────┘            ║
║                │                                │                            ║
║                │  WireGuard tunnel per spoke    │                            ║
║                ▼                                ▼                            ║
║ ┌───────────────────────────────────────────────────────────────────┐        ║
║ │ ┌─────────────────────────────┐  ┌─────────────────────────────┐  │        ║
║ │ │  SPOKES  (Client A office)  │  │  SPOKES  (Client B office)  │  │        ║
║ │ │                             │  │                             │  │        ║
║ │ │  Each spoke runs ONLY:      │  │  Each spoke runs ONLY:      │  │        ║
║ │ │  ┌──────────────────────┐   │  │  ┌──────────────────────┐   │  │        ║
║ │ │  │ • WireGuard client   │   │  │  │ • WireGuard client   │   │  │        ║
║ │ │  │ • rpc-server.exe     │   │  │  │ • rpc-server.exe     │   │  │        ║
║ │ │  │   on Windows         │   │  │  │  on Windows          │   │  │        ║
║ │ │  │ OR rpc-server or     │   │  │  │ OR rpc-server or     │   │  │        ║
║ │ │  │    VLLM for Dynamo   │   │  │  │    VLLM for Dynamo   │   │  │        ║
║ │ │  │    on Ubuntu         │   │  │  │    on Ubuntu         │   │  │        ║
║ │ │  │ • Heartbeat agent    │   │  │  │ • Heartbeat agent    │   │  │        ║
║ │ │  │   (~200 MB RAM)      │   │  │  │   (~200 MB RAM)      │   │  │        ║
║ │ │  └──────────────────────┘   │  │  └──────────────────────┘   │  │        ║
║ │ │                             │  │                             │  │        ║
║ │ └─────────────────────────────┘  └─────────────────────────────┘  │        ║
║ │   PCs: e.g. Windows workstations with RTX 3060/4070               │        ║
║ │   Jetsons: e.g. Jetson Orin Nano                                  │        ║
║ │                                                                   │        ║
║ │   NO Odoo. NO PostgreSQL. NO LangGraph. NO Redis.                 │        ║
║ │   On Windows when one spoke powers off:                           │        ║
║ │    → RPC pipeline aborts (GGML_ASSERT).                           │        ║
║ │    → LangGraph checkpointer preserves conversation transcr ipt.   │        ║
║ │    → User retries; checkpoint reloads from PostgreSQL.            │        ║
║ │    → Partial generation is lost, full context is kept.            │        ║
║ │   On Linux when a VLLM spoke powers off             :             │        ║
║ │    → NVIDIA Dynamo recovers the system                            │        ║
║ └───────────────────────────────────────────────────────────────────┘        ║
║                                                                              ║
╚══════════════════════════════════════════════════════════════════════════════╝


════════════════════════════════════════════════════════════════════════════════
 DATA FLOW — A single inference request
════════════════════════════════════════════════════════════════════════════════

  1. User types a question in the AI Chat UI (:3002)
     └─► POST /invoke  { thread_id, messages }

  2. LangGraph Supervisor accepts the request
     └─► Looks up thread_id in PostgresSaver
     └─► If thread exists: loads last checkpoint
     └─► If new thread: starts fresh graph state

  3. Supervisor checks session affinity
     └─► state["inference_track"] already set? → use it
     └─► Not set? → query Enterprise Gateway for hardware
         ├─► Dynamo healthy + model fits? → DYNAMO
         ├─► RPC cluster healthy + model fits? → RPC
         ├─► Local llama.cpp up? → LOCAL
         └─► Otherwise → REMOTE API (if allowed by mode)

  4. Supervisor calls LLM via chosen backend
     └─► Dynamo: OpenAI-compatible API at :8001
     └─► RPC:   llama.cpp master at sub-hub
     └─► Local: llama.cpp container at :8080
     └─► Remote: OpenAI/Anthropic/…

  5. Backend streams tokens back
     └─► Supervisor buffers and forwards via SSE to UI

  6. On completion, Supervisor writes a checkpoint to PostgresSaver
     └─► Thread state: full message history, decisions, tool results
     └─► Encrypted at rest via LANGGRAPH_AES_KEY

  7. If the agent used any tools (create_project, good_answer, etc.)
     └─► Those went through Enterprise Gateway → Odoo JSON-RPC
     └─► Odoo ORM applied record rules, wrote audit trail, committed


════════════════════════════════════════════════════════════════════════════════
 DATA FLOW — A spoke failure during RPC inference
════════════════════════════════════════════════════════════════════════════════

  1. User A starts a long conversation on the RPC cluster
     └─► Supervisor pinned state["inference_track"] = "rpc"
     └─► Conversation committed to checkpoint after each turn

  2. Mid-generation, spoke #3 loses power
     └─► rpc-server on spoke #3 becomes unreachable
     └─► llama.cpp master hits GGML_ASSERT and aborts
     └─► All in-flight requests on this cluster fail

  3. LangGraph Supervisor catches the failure
     └─► Calls _on_rpc_node_failure(node)
     └─► Node health monitor also detects missing heartbeats
         ├─► After 3 consecutive failures → mark node unhealthy
         └─► Triggers drain-and-restart callback

  4. Recovery actions
     └─► Gateway revokes spoke #3's WireGuard peer
     └─► Supervisor cancels in-flight jobs on that cluster
     └─► Layer assignment recomputed without spoke #3
     └─► Master restarted with reduced topology
     └─► User sees clear error: "Cluster interrupted. Retry."

  5. User A retries
     └─► Same thread_id sent to /invoke
     └─► LangGraph loads the last checkpoint from PostgreSQL
     └─► Full conversation history is intact
     └─► Partial generation from the failed turn is lost
     └─► Model resumes from the last completed turn


════════════════════════════════════════════════════════════════════════════════
 SEPARATION OF CONCERNS
════════════════════════════════════════════════════════════════════════════════

  What lives in Odoo ORM (business):
    Users, companies, projects, fields, reviews, votes, expert sessions,
    GPU cluster definitions, LLM provider config, fairness audits, flags,
    episodes, annotations, loop cycles, trigger configs

  What lives in the agent infra DB (operational):
    Heartbeats, job queue, saga logs, idempotency keys, PWA cache

  What lives in the checkpoint DB (execution):
    Thread state, message history, graph decisions, tool results

  What lives in Valkey (ephemeral):
    Session tokens, rate limit counters, hot idempotency cache

  What runs on spokes (edge):
    WireGuard client, rpc-server, heartbeat agent (~200 MB total)


════════════════════════════════════════════════════════════════════════════════
 WHY THIS IS FUTURE-PROOF
════════════════════════════════════════════════════════════════════════════════

  Add a new enterprise backend (Salesforce, SAP, ...):
    → Write a new adapter in src/connectors/
    → Register it with the ConnectorRegistry
    → No agent code changes. No checkpoint changes. No inference changes.

  Swap Odoo for another ERP:
    → New adapter, same method surface (create, search_read, write, unlink)
    → Gateway routes based on tenant configuration
    → LangGraph supervisor sees no difference

  Upgrade Odoo 19 → 20:
    → Only touches business data
    → Agent infra DB untouched
    → Checkpoints untouched
    → Inference layer untouched

  Add a new inference backend:
    → Update hardware selector logic
    → No change to gateway, no change to Odoo, no change to checkpoints

════════════════════════════════════════════════════════════════════════════════

```





### Key Architectural Principles

1. **Odoo ORM is the single source of truth** for all business entities. No duplicate raw SQL tables for projects, users, votes, etc.
2. **Agent infrastructure lives in its own database.** GPU heartbeats, job queues, saga logs, idempotency keys. Not business entities, not ORM, not coupled to Odoo upgrades.
3. **The Enterprise Gateway is the single path** from agents to any backend. Every business operation goes through it.
4. **Vendor neutrality is at the API level, not the storage level.** The `execute_kw`-shaped method surface is the abstraction. Swapping Odoo for Salesforce means writing a new adapter, not migrating data.
5. **LangGraph checkpoints are separate from business data.** They store the agent's execution state, not the business records. A spoke failure loses only the in-flight generation, not the conversation.

---




## 13. Fairness Module Fixes (2026-09-18)

The `nettrades_fairness` module has been the hardest to stabilise. 

  1. `res.groups` `category_id` — removed (Odoo 19 dropped the field)
  2. `response_id` comodel — changed from `Many2one('llm.assistant.message')`
     to `Integer` on both `nettrades.fairness.audit` and
     `nettrades.fairness.flag`
  3. `_compute_status_fields` — syntax error (extra closing paren) fixed;
     fields added so the view can reference them
  4. `password=True` on `custom_evaluation_api_key` — removed; deprecated
  5. `fairness_config_views.xml` — rewritten against actual model fields;
     `attrs=` migrated to inline `invisible=`
  6. `fairness_audit_views.xml` — rewritten against actual model fields;
     was referencing `fairness.audit` (missing `nettrades.` prefix) and
     fields `name` / `model_id` that don't exist

  If `nettrades_fairness` fails again, the first thing to check is that
  every view's `<field name="model">` matches a real `_name = '...'` in
  `models/*.py`. The pattern `fairness.audit` (without prefix) is
  especially likely to reappear.

---






## 14. Third-party modules

* llm_knowledge and other llm_* third-party modules are copied into the image but only llm_training is a dependency of an installed module (nettrades_self_improving).


## 15. Untested Territory

The following is running but has never been exercised end-to-end:
The buttons in forms

* `action_parse_cv` on `res.partner` — never clicked.

* `action_run_cycle` on `self.improving.config` — never clicked.

* `action_test_connection` on `nettrades.bridge.config` — never clicked.

* `action_scan_network` and `action_generate_controller_keys` on `gpu.cluster` — never clicked.

**Risk:** Each button calls a method that may not exist, may have a typo, or  may fail on first use. Odoo does not validate method references at install time.

### Cron jobs

* `cron_gpu_health_watchdog` and `cron_gpu_utilisation_alert` (in `nettrades_gpu_admin/data/cron.xml`).

* `cron_bridge_health_check` (in `nettrades_bridge/data/bridge_cron_data.xml`).

Risk: The bridge cron calls `model._cron_health_check()`. The method
exists (added in this session) but returns `True` in all cases without
actually doing anything meaningful for local mode. Fine.

The GPU crons call `model._cron_health_watchdog()` and `model._cron_high_utilisation_alert()`. Those methods are defined on `gpu.node`. Whether the cron records reference the correct model — verify by checking `ir_cron.model_id` in the database. 

### End-to-end inference

LangGraph is running. Dynamo is running. llama.cpp is running. **No inference request has been sent through the full stack**. The LangGraph `/health` endpoint returns 200. That's not the same as a successful inference.

**Test:** `POST /invoke` with a simple prompt. Untested.

### The odoo-proxy

Running on port 8090. Never received a real request. The `/jsonrpc` model whitelist issue (BUG-001) is present but has not manifested because no traffic exercises it.

### The bridge routing logic

`nettrades.bridge.routing` has a `route_request` method that decides local vs. remote. Never invoked. The remote brain URL is `https://api.nettrades.ai` which does not exist. `bridge_mode` defaults to `local`, so a request in default config would route locally — but the local call path is a stub that returns a hardcoded message.


### The GPU marketplace

`gpu.node`, `gpu.cluster`, `gpu.registration.token` all have models and views. No node has ever been registered. The token validation logic has never been exercised. 

### The onboarding wizard

`onboarding_wizard.xml` has never been opened in the UI. The `profile_completeness` compute is likely being evaluated (it's `store=True`) but no partner has ever been edited through this view.

### The self-improving loop

loop.orchestrator has an execute_cycle method referenced in the smoke test. Never run against real data.


## Changes to be made soon:

* A separate database nettrades_infra will be built.  DECISIONS.md ADR-002 mentions it. ENVIRONMENT.md says it's "(planned)". Right now agent state lives in the same database as Odoo.

* Will soon have demos for distributed inferencing, therefore will be building the distributed inferencing. 

* The installer/ (Electron launcher) will be a part of the shipped product. It builds and produces an AppImage / .deb / .exe   It is based on the STEAM game Launcher so that it is easy for children to use and use AI in their projects.

* Currently the target deployment is PCs and Servers and eventually K8s, but the KV Cache is on the physical machines, so we need to see if Llama.cpp pipeline parallelism and NAVIDIA Dynamo could work with K8s or we need to use the supervisor agent to decide which machines will be used. The phase-k8s.sh script exists but it has been deferred.

### Odoo 20 upgrade is deferred.

Odoo 20 upgrade is deferred. Reason: 40+ third-party llm_* modules plus queue_job, web_json_editor, and nettrades_gpu_admin all declare 'version': '19.0.x' in their manifests. Odoo 20 refuses to load any module whose version prefix doesn't match. Making the entire stack Odoo-20-compatible is estimated at 2-3 weeks. This work is deferred until the decoupling plan (see DECISIONS.md) has reduced the Odoo module surface from ~50 to ~4. The pytz/Knox_IN issue affects both 19.0 and 20.0 base images and was fixed on 2026-12-02.


### Which script when


| Situation	| Script | 	Time |
|---|---|---|
| Edited a .py/.xml/.csv in odoo-modules/		|  `rebuild-odoo.sh`		| 5–10 min |
| Edited Dockerfile.odoo (e.g. added a package)		| `rebuild-odoo.sh`		| 8–15 min |
| Just want to confirm the stack is healthy		| `verify-deployment.sh`		| 5 sec |
| Just reinstalled modules, want to double-check		| `rebuild-odoo.sh --verify-only`		| 5 sec |
| Postgres volume corrupted, or you want a clean slate		| `destroy-rebuild.sh`		| 20–45 min |
| .env changed and multiple services need restart		| `destroy-rebuild.sh` or restart the services manually		| varies |
| First time deploying, or after a git clone		| `destroy-rebuild.sh`		| 20–45 min |


After editing Odoo files: Run `./scripts/rebuild-odoo.sh`. It rebuilds the Odoo image, recreates the container, reinstalls all 14 modules, and runs verification. Takes 5–15 minutes.

After editing non-Odoo files (Python in `src/`, Dockerfiles for other services, config files): restart the affected container with `docker compose up -d --force-recreate <service>`. Don't use `rebuild-odoo.sh`.

Never use `docker compose up -d` alone as a deployment tool — it starts containers but doesn't initialize the database or install modules. Use `verify-deployment.sh` to know if you're in a bad state.

### Summary

| Component  | Status  | 
|---|---|
| Base platform (13 modules installed) | ✅ Verified  |
| Docker stack health | ✅ Verified  |
| Pre-flight script | ✅ Verified  |
| Installer script | ✅ Verified  |
| Individual module UIs | Being Tested  |
| Buttons | Being Tested  |
| Cron jobs | Being Tested  |
| End-to-end inference | Being Tested  |
| Proxy endpoints | Being Tested  |
| Bridge routing | Being Tested  |
| GPU registration | Being Tested  |

The platform is "installed" but not "used". The next milestone should involve actually opening the UI and clicking a few things — that will surface a different class of bug (runtime vs. install-time).
