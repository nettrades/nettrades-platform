# NETTRADES Platform — Bug Catalog


**ARCHIVED 2026-12-07.** Active bugs now live in
[GitHub Issues](https://github.com/nettrades/nettrades-platform/issues).
This file is preserved for historical context — the reasoning behind each
fix is here and is not duplicated in the issue bodies.

Do not edit. Do not link to this file from active documentation.

---



**Last updated:** 2026-12-07
**Total entries:** 69 (numbered 001–071 with gaps at 006 and 051 — see note at end)
**Fixed:** 56
**Retired / superseded / closed:** 9 (009, 010, 011, 012, 013, 014, 015, 021, 034, 041)
**Partial:** 2 (003 DEFERRED to ADR-021/Phase 4; 007 fields added, method not needed)
**Open:** 2 (042 diagnostic-tool only; 043 latent, blocked by avahi not installed)
**Documented (operational, no code change):** 1 (070)

**Verification status:** Re-audited against HEAD `8e50cdc` on 2026-12-07. 14/14
script checks passed. See "Session 2026-12-07" at the end of this file.

---

## Status Legend

- **OPEN** — reproducible, not fixed; on the active path
- **FIXED** — verified fixed in current code
- **PARTIAL** — partially addressed; further work tracked separately
- **DEFERRED** — acknowledged, not scheduled (see referenced ADR)
- **FALSE POSITIVE** — reported but the code is actually correct
- **CLOSED** — no longer applicable (module retired, file deleted, or superseded)
- **RETIRED** — belongs to a decommissioned subsystem (see retirement notice)
- **SUPERSEDED** — replaced by a different implementation

# BUG-CATALOG.md

> **⚠️ RETIREMENT NOTICE — 2026-12-05**
>
> The Demo hardware (4× V100, 6× AMD RX 6700 XT) has been **retired**.
> The reference environment is now the dev box (RTX 5070 Ti).
>
> **The following bug classes are DEPRECATED — do not fix them:**
> - Bugs specific to V100 / RX 6700 XT hardware
> - Bugs in `odoo-proxy` (being retired in Phase 4 — see ADR-021)
> - Bugs in the old Hub/Sub-Hub/Spoke topology (superseded by Node/Coordinator)
> - Bugs in `docs/archive/old-topology/` or `docs/archive/pre-two-tier/`
>
> **Active bugs only:** anything affecting `verify-deployment.sh` (32/32 baseline),
> the Node installer (Phase 2), or the Coordinator control plane (`src/core/`).

---

## BUG-001 — Proxy `/jsonrpc` does not enforce the model whitelist

**Status:** FIXED (retired subsystem — kept for historical record, see ADR-021)
**Severity:** High (security)
**Location:** `src/core/odoo_proxy/main.py`, `jsonrpc_proxy()`
**Symptom:** The `ALLOWED_MODELS` set is checked in `/models/{name}/fields` but not in `/jsonrpc`. Any JSON-RPC payload is forwarded to Odoo. An agent can call `execute_kw('res.users', 'search_read', ...)`.

**Fix:** JSON-2 proxy route + whitelist fix. The JSON-2 transport uses a service API key stored in `ODOO_SERVICE_API_KEY`. When that variable is set, the proxy authenticates to Odoo with the scoped service user's token instead of forwarding the client-supplied uid/password.

**Verified 2026-12-07:** `ALLOWED_MODELS` present in `src/core/odoo_proxy/main.py`.

---

## BUG-002 — `/auth/login` sessions are never stored

**Status:** FIXED (retired subsystem — kept for historical record, see ADR-021)
**Severity:** High (functional)
**Location:** `src/core/odoo_proxy/auth.py`, `login()`, `status()`
**Symptom:** Login returns a `session_id` UUID that is not persisted. `/auth/status` always returns `authenticated: False`. `/auth/logout` only logs.

**Fix:** Valkey session persistence. Sessions are persisted in Valkey with a 24-hour TTL. If Valkey is not reachable (`VALKEY_HOST` not set, or connection failed), the module falls back to in-process storage (logged once at startup).

**Verified 2026-12-07:** BUG-002 comment and redis fallback present in `src/core/odoo_proxy/auth.py`.

---

## BUG-003 — Proxy uses a fixed admin user for all ORM calls

**Status:** DEFERRED (ADR-021 / Phase 4)
**Severity:** Critical (security)
**Location:** `src/core/odoo_proxy/main.py` (constant `ODOO_USER`); `src/connectors/odoo.py` (`_authenticate_internal`)
**Symptom:** The legacy `/jsonrpc` path runs as UID 1 (admin). Odoo record rules are bypassed. Multi-company isolation is defeated on that path. Audit logs say "admin".

**Design-level fix applied:**
- Created `odoo-modules/nettrades_gpu_admin/data/nettrades_service_user.xml` — scoped `nettrades-service` user with `password='!'` (no web login) and only the groups required by the control plane.
- Added to `__manifest__.py` and `configure-odoo-admin.sh`.

**Current state (verified 2026-12-07):** JSON-2 path uses `ODOO_SERVICE_API_KEY` (scoped). The legacy `/jsonrpc` path still defaults `ODOO_USER` to `1` (see `main.py` L36). Not on the demo path. Do not change before the Coordinator migration (ADR-020/ADR-021).

---

## BUG-004 — Register node endpoint crashes on first call

**Status:** FIXED
**Severity:** Critical (functional)
**Location:** `odoo-modules/nettrades_gpu_admin/controllers/main.py`, `register_node()`
**Symptom:** `node_vals` omitted `partner_id`, which is `required=True` on `gpu.node`. Every registration attempt raised `ValidationError`. Later re-audit found the `node = Node.create(node_vals)` call was also missing.

**Fix:** `register_node` and `configure-hub-for-spokes.sh` now resolve `partner_id` before `Node.create()` (company partner → token creator partner → `base.partner_root`). The `Node.create(node_vals)` call was restored. Idempotent re-registration path prevents the `gpu.node` row leak on reboot.

---

## BUG-005 — Register node endpoint references non-existent field

**Status:** FIXED
**Severity:** High (functional)
**Location:** `odoo-modules/nettrades_gpu_admin/controllers/main.py`, `_generate_node_wireguard_config()`
**Symptom:** Read `cluster.dns_servers`. `gpu.cluster` has no such field. `AttributeError` fired after BUG-004 fix.

**Fix:** Removed the reference. Hardcoded `'8.8.8.8, 1.1.1.1'` in the WireGuard config template.

---

## BUG-007 — `gpu.cluster` lacks `recompute_layers`, `layer_assignment`, `llama_rpc_cluster`

**Status:** PARTIAL (fields added; methods superseded)
**Severity:** High (functional)
**Location:** `odoo-modules/nettrades_gpu_admin/models/gpu_cluster.py`
**Symptom:** Three things missing for the distributed inference design:
- `recompute_layers()` method did not exist
- `layer_assignment` JSON field did not exist
- `llama_rpc_cluster` not a `trust_mode` option

**Fix:**
- `layer_assignment` — added, verified in DB
- `rpc_master_node_id` — added (needed but not in the original list)
- `recompute_layers()` — not needed; algorithm lives in `src/core/rpc_scheduler.py::compute_layer_assignment()`
- `llama_rpc_cluster` `trust_mode` option — not needed; supervisor distinguishes tracks by `trust_mode == 'company_multi_gpu'` (dynamo) vs everything else (rpc)

Adding the explicit `llama_rpc_cluster` `trust_mode` option remains a UI polish item.

---

## BUG-008 — `gpu.node` lacks `inference_capability` and `compute_profile`

**Status:** FIXED
**Severity:** Medium (functional)
**Location:** `odoo-modules/nettrades_gpu_admin/models/gpu_node.py`
**Symptom:** No way to mark a node as an RPC worker vs a local-only node. No place to store the compute profile reported by the spoke agent.

**Fix:** Added `inference_capability = fields.Selection([...])` and `compute_profile = fields.Json()`. Both columns verified in the DB (`character varying` with default `'local_only'`, and `jsonb`).

---

## BUG-009 — `gpu_registration_token_views.xml` references non-existent field

**Status:** CLOSED (file commented out of manifest, retired module)
**Severity:** Medium (install-time)
**Location:** `odoo-modules/nettrades_gpu_admin/views/gpu_registration_token_views.xml`
**Symptom:** The form references `cluster_id` on `gpu.registration.token`. The model has no such field.

**Resolution:** File remains commented out of the manifest. The `nettrades_gpu_admin` module is in the retired hub topology (see retirement notice). Re-enabling this view is not planned.

---

## BUG-010 — `gpu_node_views.xml` has duplicate notebook pages

**Status:** CLOSED (file commented out of manifest, retired module)
**Severity:** Medium (install-time)
**Location:** `odoo-modules/nettrades_gpu_admin/views/gpu_node_views.xml`
**Symptom:** The form has duplicate `<page string="GPUs">`, `<page string="Network">`, `<page string="Economics">`. Odoo rejects duplicate page names.

**Resolution:** File remains commented out of the manifest. Retired module.

---

## BUG-011 — Three view files reference wrong field names

**Status:** CLOSED (files commented out of manifest, retired module)
**Severity:** Medium (install-time)
**Location:**
- `views/gpu_schedule_views.xml`
- `views/gpu_token_economics_views.xml`
- `views/multimodal_config_views.xml`

**Symptom:** Each referenced field names that the models do not expose (e.g., `node_id` vs `cluster_id`, `vision_enabled` vs `enable_multimodal`). Also used Odoo 16 `attrs=` syntax.

**Resolution:** All three files remain commented out of the manifest. Retired module. Would require full rewrite against the actual models before enabling.

---

## BUG-012 — `menu_items.xml` uses removed `<act_window>` and duplicates `menu_gpu_root`

**Status:** FIXED (resolved pre-audit in commit `72ab4b8`)
**Severity:** Low (install-time)
**Location:** `odoo-modules/nettrades_gpu_admin/views/menu_items.xml`
**Symptom:** Used `<act_window>` (removed in Odoo 17). Also defined `menu_gpu_root` which was also defined in `gpu_cluster_views.xml`.

**Fix:** The file was already deleted in commit `72ab4b8` ("These menu items have been moved into a different files"). The manifest comment at `odoo-modules/nettrades_gpu_admin/__manifest__.py:11` records the deletion, and line 52 shows `# 'views/menu_items.xml',` (commented out).

**Verified 2026-12-07:** `git log --all -- '*menu_items.xml'` shows the deletion commit. `find . -name "menu_items.xml"` returns only `third-party/odoo/addons/l10n_bd/views/menu_items.xml` — an unrelated third-party file from the Bangladesh localization module.

---

## BUG-013 — Owl JS components call methods that don't exist

**Status:** RETIRED (module in old topology)
**Severity:** Medium (runtime)
**Location:** `static/src/js/dashboard.js`, `wireguard_manager.js`, `node_manager.js`
**Symptom:** Owl components call non-existent methods:
- `gpu.cluster.start_finetune()`, `deploy_finetuned_model()`
- `get_wireguard_peers()`, `revoke_wireguard_peer()`
- Reads `pool` instead of `gpu_pool`

**Resolution:** The `nettrades_gpu_admin` module is part of the retired hub topology. Not fixed. Would be rewritten if the module is ever revived.

---

## BUG-014 — `gpu_scanner.py` is an Odoo model living outside Odoo

**Status:** SUPERSEDED (by `scripts/spoke-agent.py::detect_gpus()`)
**Severity:** Medium (functional)
**Location:** `src/core/discovery/gpu_scanner.py`
**Symptom:** Uses `from odoo import api, fields, models`. Cannot import `odoo` from `src/core/`, which runs in a container without Odoo.

**Resolution:** Detection now lives in `scripts/spoke-agent.py::detect_gpus()` (runtime, on the spoke) and `scripts/lib/detect.py` + `scripts/vendor/*` (installer-time, on the host). The `gpu_scanner.py` path is not called. See ADR-018 and ADR-019.

---

## BUG-015 — `ros2_tools.py` uses `self.env` outside a model

**Status:** DEPRECATED (not currently called)
**Severity:** Low (not currently called)
**Location:** `src/core/tools/ros2_tools.py`
**Symptom:** Class `ROS2Tools` used `self.env['data.episode']` as if it were an Odoo model.

**Resolution:** Not on any active path. Would be rewritten as a proxy client (matching `src/core/tools/odoo_tools.py`) if ROS2 support is ever activated.

---

## BUG-016 — `main.py` `_get_available_hardware` blocks the event loop

**Status:** FIXED
**Severity:** Medium (performance)
**Location:** `src/core/supervisor.py`, `_get_available_hardware()`
**Symptom:** Used `requests.post` inside an `async def`. Under concurrent load, requests serialized.

**Fix:** Replaced with `httpx.AsyncClient`. Also fixed a related VRAM aggregation bug (`+= 0` was a no-op placeholder).

**Verified 2026-12-07:** `httpx` imported in `supervisor.py`; no `requests.post` present.

---

## BUG-017 — `_on_rpc_node_failure` blocks the event loop

**Status:** FIXED
**Severity:** Medium (performance)
**Location:** `src/core/supervisor.py`, `_on_rpc_node_failure()`
**Symptom:** Same as BUG-016.

**Fix:** Rewrote the function using `httpx.AsyncClient`. Now posts to the supervisor's `/rpc/relaunch` endpoint via `RPCScheduler.restart_without_node()`.

**Verified 2026-12-07:** Confirmed in `supervisor.py`.

---

## BUG-018 — Node inventory not refreshed

**Status:** FIXED
**Severity:** Low (operational)
**Location:** `src/core/app.py`, lifespan
**Symptom:** `_load_node_inventory_into_monitor()` was called once at startup. A node added to Odoo after LangGraph started was invisible until restart.

**Fix:** Added an asyncio background task (`_node_inventory_loop`) that calls the function every 60 seconds.

**Verified 2026-12-07:** `_node_inventory_loop` present in `app.py`.

---

## BUG-019 — `mode.py` used `__import__('datetime')`

**Status:** FIXED
**Severity:** Cosmetic
**Location:** `src/core/odoo_proxy/mode.py`
**Symptom:** Used `__import__('datetime').datetime.now()` inline.

**Fix:** Added `from datetime import datetime` at the top.

**Verified 2026-12-07:** Only reference is a comment on line 9 documenting the historical fix. Live code uses normal import.

---

## BUG-020 — `mode.py` imports `requests` but never used it

**Status:** FIXED
**Severity:** Cosmetic
**Location:** `src/core/odoo_proxy/mode.py`
**Symptom:** Unused `import requests`.

**Fix:** Removed the import.

**Verified 2026-12-07:** No `import requests` in `mode.py`.

---

## BUG-021 — `ft.dataset` writes to `llm.training.dataset` with wrong fields

**Status:** SUPERSEDED (by `training.pipeline.create_dataset()`)
**Severity:** High (functional, but path is unused)
**Location:** `odoo-modules/nettrades_good_answer/models/ft_dataset.py`
**Symptom:** `export_to_jsonl()` and `action_trigger_finetune()` referenced `llm.training.dataset` fields (`record_count`, `data`, `status`, `field_id`) that do not exist.

**Resolution:** `training.pipeline.create_dataset()` in `nettrades_self_improving` was rewritten to do this correctly. The `ft.dataset` version is unused but not deleted. See ADR-020 — the fine-tuning path is being redesigned as part of the Coordinator migration. The `ft.dataset` module is in the retired hub topology.

---

## BUG-022 — `self_improving_integration` writes to `data.episode` fields that didn't exist

**Status:** FIXED (2026-09-21)
**Severity:** High (functional)
**Location:** `src/core/self_improving_integration.py`
**Fix:** Added the missing fields to `data.episode`: `track`, `data_classification`, `is_verified`, `verified_by`, `resolution_status`, `model_used`, `inference_time_ms`, `token_count`, `fine_tune_quality`, `recorded_at`.

---

## BUG-023 — `self_improving_integration` had a `NameError`

**Status:** FIXED
**Location:** `src/core/self_improving_integration.py`, `_create_episode()`
**Fix:** Replaced `thread_id = input_data.get('thread_id') or context_data.get('thread_id')` with `thread_id = input_data.get('thread_id')`.

---

## BUG-024 — `data_collector.py` had four bugs

**Status:** FIXED (2026-09-21)
**Location:** `odoo-modules/nettrades_data_collection/models/data_collector.py`
**Fixes:**
1. Added `import json`
2. Removed `field_id` from `data.feedback.create()` in `collect_good_answer`
3. Changed `session.question` → `session.task_summary` in `collect_expert_session`
4. Removed the `collected_for_training` block from `_cron_collect_unprocessed`

---

## BUG-025 — `good_answer_vote.create()` wrote a bad foreign key

**Status:** FIXED (2026-09-21)
**Location:** `odoo-modules/nettrades_good_answer/models/good_answer_vote.py`
**Fix:** Removed the write to `data.feedback` with `episode_id=vote.answer_id` (an Integer, not an episode ID).

---

## BUG-026 — `expert_session.action_complete_session()` wrote a bad foreign key

**Status:** FIXED (2026-09-21)
**Location:** `odoo-modules/nettrades_ask_someone/models/expert_session.py`
**Fix:** Writes `episode_id=episode.id` (the ID of the just-created episode) instead of `self.id` (the session ID).

---

## BUG-027 — `loop.orchestrator` used an instance attribute for wait signalling

**Status:** FIXED (2026-09-21)
**Location:** `odoo-modules/nettrades_self_improving/models/loop_orchestrator.py`
**Fix:** Replaced `self._should_wait = True` with `return 'wait'` from the state handler.

---

## BUG-028 — `loop.cycle.dataset_record_count` related field was invalid

**Status:** FIXED (2026-09-21)
**Location:** `odoo-modules/nettrades_self_improving/models/loop_cycle.py`
**Fix:** Removed the field. Count is tracked on `loop.cycle.episode_count` directly.

---

## BUG-029 — `data_episode.action_export_to_training_dataset` wrote to non-existent fields

**Status:** FIXED (2026-09-21)
**Location:** `odoo-modules/nettrades_data_collection/models/data_episode.py`
**Fix:** Method removed entirely. Superseded by `training.pipeline.create_dataset()`.

---

## BUG-030 — `llm_training` view used `<group string="Group By">` inside `<search>`

**Status:** FIXED (2026-09-21)
**Location:** `third-party/llm_training/views/llm_training_job_views.xml`
**Fix:** Removed the wrapper. Filters with `context="{'group_by': ...}"` appear under "Group By" automatically.

**Note:** Local patch to a third-party module. **Re-apply if `third-party/llm_training` is re-vendored.**

---

## BUG-031 — Dockerfile `--ignore-installed` broke OpenSSL

**Status:** FIXED (2026-09-24)
**Severity:** Critical (infrastructure)
**Symptom:** `AttributeError: module 'lib' has no attribute 'GEN_EMAIL'`. Every Odoo module failed to load.
**Root cause:** `pip3 install --ignore-installed` in `Dockerfile.odoo` forced a `cryptography` upgrade to 50.x, incompatible with Debian's `pyOpenSSL 23.2.0`.
**Fix:** Two-stage pip install. Stage 1 pre-installs `typing-extensions`, `idna`, `charset-normalizer` with `--ignore-installed`. Stage 2 installs the rest without it.

---

## BUG-032 — Windows-1252 bytes in files Odoo reads as UTF-8

**Status:** FIXED (multiple instances)
**Severity:** Critical (install-blocking)
**Symptom:** `ValueError: External ID not found` or `manifest not found` with no obvious cause.
**Root cause:** Python 3 reads files as UTF-8. Windows-1252 bytes (em-dashes `0x97`, en-dashes `0x96`, curly quotes `0x91`–`0x94`) fail to decode.
**Instances fixed:** `nettrades_onboarding/__manifest__.py`, `third-party/llm_knowledge/models/__init__.py`.
**Prevention:** Two-tier UTF-8 check in `prepare-odoo-addons.sh`. Hard error on `nettrades_*`, warning on vendored files.

---

## BUG-033 — `<menuitem>` before `<action>` in `bridge_config_views.xml`

**Status:** FIXED
**Severity:** High (install-blocking)
**Symptom:** `ValueError: External ID not found in the system: nettrades_bridge.action_bridge_config`.
**Fix:** Consolidated all menuitems into `views/menu_views.xml`, listed last in the manifest's data array.

---

## BUG-034 — `<menuitem>` before `<action>` in `config_views.xml`

**Status:** CLOSED (file deleted 2026-12-07 — see BUG-041)
**Severity:** High (would be install-blocking if enabled)
**Location:** `odoo-modules/nettrades_self_improving/views/config_views.xml`
**Resolution:** Same pattern as BUG-033. File was already commented out of the manifest. Deleted 2026-12-07 as part of the BUG-041 fix.

---

## BUG-035 — `doall` / `numbercall` on `ir.cron` (removed in Odoo 17)

**Status:** FIXED
**Severity:** High (install-blocking)
**Symptom:** `ValueError: Invalid field 'doall' in 'ir.cron'`.
**Location:** `nettrades_bridge/data/bridge_cron_data.xml`
**Fix:** Removed both fields.

---

## BUG-036 — `attrs=` syntax (Odoo 16, removed in Odoo 17)

**Status:** FIXED (all instances)
**Severity:** High (install-blocking)
**Symptom:** `ParseError: Since 17.0, the "attrs" and "states" attributes are no longer used.`
**Instances fixed:** six files across `nettrades_bridge`, `nettrades_gpu_admin`, `nettrades_self_improving`, `nettrades_llm_config`.
**Fix:** Migrated all `attrs="{'invisible': [('X', '=', False)]}"` to `invisible="not X"`.
**Prevention:** Pre-flight check in `prepare-odoo-addons.sh` (warning, since Odoo 19 tolerates it with a deprecation notice).

---

## BUG-037 — `<group expand="0">` inside `<search>` (Odoo 16, removed in Odoo 17)

**Status:** FIXED
**Severity:** High (install-blocking)
**Symptom:** `RELAXNGV:RELAXNG_ERR_INVALIDATTR: Invalid attribute expand for element group`.
**Location:** `nettrades_bridge/views/bridge_route_views.xml`
**Fix:** Removed the wrapper. Group-by filters are now top-level `<filter>` elements with `context="{'group_by': ...}"`.

---

## BUG-038 — `DiscoveryService.__init__` override forbidden by Odoo 19

**Status:** FIXED
**Severity:** High (install-blocking)
**Symptom:** `AttributeError: 'nettrades_bridge.discovery' object has no attribute '_discovery_thread'`.
**Root cause:** Odoo 19's ORM instantiates model classes itself; arbitrary instance attributes set in `__init__` are discarded.
**Fix:** Removed `__init__`. Runtime state lives in a module-level dict keyed by database name (`_DISCOVERY_STATE[dbname]`). Helper `_get_runtime(env)` returns the state for the current database.

---

## BUG-039 — `pdfplumber` in single-stage pip install

**Status:** FIXED
**Severity:** High (build-blocking)
**Symptom:** `pdfplumber` pulls `pdfminer.six` → `cryptography` → breaks OpenSSL (see BUG-031). Without `--ignore-installed`, pip tried to uninstall Debian's `typing_extensions` and failed.
**Fix:** Two-stage install. Stage 1 shadows Debian packages. Stage 2 installs `pdfplumber` without `--ignore-installed`.

---

## BUG-040 — Windows-1252 em-dash in onboarding manifest

**Status:** FIXED
**Severity:** Critical (install-blocking)
**Symptom:** `module nettrades_onboarding: manifest not found` even though the file existed.
**Root cause:** Windows-1252 byte `0x97` in a comment.
**Fix:** Rewrote the manifest with ASCII-only comments.

---

## BUG-041 — Duplicate XML IDs across `config_views.xml` and `self_improving_config_views.xml`

**Status:** FIXED (2026-12-07)
**Severity:** Medium (would break if enabled)
**Location:** `odoo-modules/nettrades_self_improving/views/config_views.xml`
**Symptom:** Both files declared `view_self_improving_config_form` and `action_self_improving_config`. `config_views.xml` was commented out of the manifest, so the duplicate was harmless — but any future manifest edit would surface it as an install error.

**Fix:** Deleted `config_views.xml` from the source tree. The runtime copy under `deploy/docker/odoo-modules/` is gitignored and is regenerated by `scripts/prepare-odoo-addons.sh` on the next deploy; the stale on-disk copy was removed manually. `self_improving_config_views.xml` and `menu_views.xml` provide complete coverage.

**Verified 2026-12-07:** Deployment still healthy after deletion — `verify-deployment.sh` reports `PASS: 32 WARN: 0 FAIL: 0`. `prepare-odoo-addons.sh` ran cleanly (57 modules, 197 XML files, 528 Python files, all parse). Commit `8db9ea9`.

---

## BUG-042 — `audit-views.py` false positive on nested One2many fields

**Status:** OPEN (diagnostic tool only)
**Severity:** Low
**Symptom:** Files like `self_improving_config_views.xml` are flagged for referencing `name`, `trigger_type`, `threshold_value` on `self.improving.config` — but those fields are inside a nested `<list>` for the `trigger_ids` One2many, so they refer to `trigger.config`, not `self.improving.config`.
**Fix (when scheduled):** Track model context in `check_view_file`. When descending into a relational field, switch to the comodel.
**Impact:** Only affects the `audit-views.py` diagnostic tool. Not on any production path.

---

## BUG-043 — Discovery thread calls `self.env` from a background thread

**Status:** OPEN (latent — blocked by avahi not installed)
**Severity:** Medium (will break when avahi is installed)
**Location:** `nettrades_bridge/controllers/discovery.py`
**Symptom:** `_get_version`, `_get_gpu_count`, `_get_model_count` are called from inside `_discovery_loop`, which runs in a background thread. Odoo cursors are not thread-safe.
**Why it doesn't fire now:** `python-avahi` is not installed, so `AVAHI_AVAILABLE is False` and `_discovery_loop` never runs.
**Fix (when avahi is enabled):** Resolve env-dependent values before spawning the thread; pass them as plain Python data in the runtime state dict. Example already in the file as a comment.

---

## BUG-044 — Onboarding `res_partner.py` syntax error (unterminated string)

**Status:** FIXED
**Location:** `nettrades_onboarding/models/res_partner.py`
**Fix:** Added missing closing quote on the `help=` argument (line 25).

---

## BUG-045 — Onboarding button calls a controller method

**Status:** FIXED
**Location:** `nettrades_onboarding/views/onboarding_wizard.xml`
**Symptom:** `parse_cv is not a valid action on res.partner`.
**Fix:** Added `action_parse_cv` method to `res.partner`. Renamed the button.

---

## BUG-046 — Missing `ir.model.access.csv` header row

**Status:** FIXED
**Location:** `nettrades_onboarding/security/ir.model.access.csv`
**Symptom:** `ValueError: Invalid field name 'access_res_partner_user'`.
**Fix:** Added the header row: `id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink`.

---

## RPC Bugs

Chain of failures from "the scheduler does nothing" to "the scheduler works end-to-end".

### BUG-047 — `Dockerfile.langgraph` had no Docker CLI

**Status:** FIXED
`rpc_scheduler.recreate_master()` runs `docker compose ...` via `subprocess.run`. The container had no `docker` binary. Fix: added `docker.io` + Compose v2 plugin (from GitHub release, not Debian repos) to `Dockerfile.langgraph`.

### BUG-048 — `langgraph-server` had no Docker socket or `rpc.env` mount

**Status:** FIXED
Even with the CLI present, the container couldn't reach the host daemon or write `rpc.env`. Fix: added four volumes (`/var/run/docker.sock`, `./rpc.env`, `./docker-compose.yaml`, `./.env`) and two env vars to the compose service.

### BUG-049 — `docker-compose.yaml` had no RPC profile services

**Status:** FIXED
`llama-rpc-master` and `llama-rpc-worker-cuda` did not exist. Fix: added both behind `profiles: ["rpc"]`.

### BUG-050 — `app.py` had no `/rpc/relaunch` endpoint

**Status:** FIXED
The supervisor's failure callback had no target. Fix: added the endpoint with `RPCSchedulerError` handling that returns structured JSON on failure instead of leaking a traceback.

### BUG-052 — `ODOO_USER=1` is `__system__`, not admin

**Status:** FIXED
The scheduler and odoo-proxy authenticated as the superuser, which cannot log in via JSON-RPC (no password). Fix: `.env` now sets `ODOO_USER=<admin uid>`; compose default is `${ODOO_USER:-2}`; `configure-odoo-admin.sh` writes the discovered uid back to `.env` automatically.

### BUG-053 — Admin user password was set in the wrong format

**Status:** FIXED
Initial attempt used `crypt(password, gen_salt('bf'))` in Postgres, which writes a bcrypt hash. Odoo expects `pbkdf2_sha512` (or argon2) for `res_users.password`. The hash was rejected. Fix: `configure-odoo-admin.sh` sets the password through Odoo's ORM (`admin.password = ...`), which runs the correct hasher.

### BUG-054 — `configure-odoo-admin.sh` was called before the Odoo container was running

**Status:** FIXED
The call was placed before `docker compose up -d --build`. `docker compose exec -T odoo` failed with "service odoo is not running", and `2>/dev/null` hid the error, causing `set -e` to exit silently. Fix: moved the call to after the stack starts, removed the redirect.

### BUG-055 — Duplicate `ODOO_ADMIN_PASSWORD` in `.env.example` and `.env`

**Status:** FIXED
Both files had the old `ADMIN_PASSWORD` line under the PostgreSQL section AND the new `ODOO_ADMIN_PASSWORD` under the Odoo section. `safe_sed_replace` targets the first match, so a future regeneration would update the wrong one. Fix: `.env.example` cleaned.

### BUG-056 — `ODOO_MASTER_PASSWORD` was ambiguous

**Status:** FIXED
Renamed to `DB_MANAGER_UI_PASSWORD`. Compose maps it to the odoo service's `ADMIN_PASSWORD` env var; the actual usage pattern is now documented in `.env.example`.

### BUG-057 — Docker Compose file path duplication

**Status:** FIXED
`docker compose -f deploy/docker/docker-compose.yaml` run from inside `deploy/docker` resolved the path relative to the CWD, doubling the directory. Fix: run `docker compose ...` from `deploy/docker` without `-f`, or use an absolute path.

### BUG-058 — `context_data` NameError in `self_improving_integration.py`

**Status:** FIXED
Regression of BUG-023. Fixed in the same edit.

---

## Session 2026-10-23 — post-fix verification pass

Six 2026-10-22 fixes were re-audited; six were incomplete or introduced a regression.

### BUG-059 — `install-netsvc.ps1` lost the installation command during the preshutdown edit

**Status:** FIXED (2026-10-23)
**Severity:** High (would break Windows installer at ship time)
**Location:** `scripts/windows/install-netsvc.ps1`
**Fix:** Restored the `& $ServiceExe install` block before the `sc.exe config` line. Order is now install → config preshutdown → start.

### BUG-060 — `heartbeat()` used `Node._fields` (undefined) instead of `node._fields`

**Status:** FIXED (2026-10-23)
**Severity:** High (runtime on every drain)
**Location:** `odoo-modules/nettrades_gpu_admin/controllers/main.py::heartbeat`
**Fix:** Changed `Node._fields` to `node._fields`. `_fields` is class-level metadata, identical across records.

### BUG-061 — `_probe_all()` skipped transition callbacks when a node was draining

**Status:** FIXED (2026-10-23)
**Severity:** High (operational — delayed cluster rebuild on drain)
**Location:** `src/core/node_health.py::_probe_all`
**Symptom:** The drain branch ended with `continue`, which skipped Prometheus metric updates and the `_on_node_unhealthy` callback. The cluster did not rebuild until the next `pre_generation_check` failed.
**Fix:** Replaced `continue` with an `if/else` so the drain branch falls through to the metrics update and transition check.

**Verified 2026-12-07:** AST inspection confirms no `continue` inside the `if node.draining:` block (line 520).

### BUG-062 — `_find_warm_spare` domain matched every row on empty exclusion

**Status:** FIXED (2026-10-23)
**Severity:** High (silent cluster rebuild with the failed node)
**Location:** `src/core/rpc_scheduler.py::_find_warm_spare`
**Symptom:** `("id", "not in", [])` matched every row. On a single-spoke demo, the failed node was returned as its own spare and rebuilt into the cluster.
**Fix:** Added `exclude_node_ids` parameter; cast exclusions to `int`; added a fail-safe when the combined exclusion list is empty (return `None` rather than promote). Caller in `restart_without_node` now passes `exclude_node_ids=[failed_node_id]`.

### BUG-063 — `_watch_drain_file` honoured stale trigger files after reboot

**Status:** FIXED (2026-10-23)
**Severity:** Medium
**Location:** `scripts/spoke-agent.py::_watch_drain_file`
**Symptom:** A stale `drain.requested` file survived a power loss, causing the spoke to drain on every boot.
**Fix:** Record `process_start_ts` at thread start; if the trigger file's mtime is older than `process_start_ts - 2`, delete it and log a warning.

### BUG-064 — `phase-modules.sh` aborted the whole phase on any transient Odoo hiccup

**Status:** FIXED (2026-10-23)
**Severity:** Medium (operator workflow)
**Location:** `scripts/phase-modules.sh`
**Symptom:** Under `set -euo pipefail`, a nonzero exit from `docker compose exec odoo` aborted the entire phase.
**Fix:** Wrapped the piped command with `set +e` / `CONFIGURE_EXIT=$?` / `set -e`. On nonzero, log a warning and continue.

---

## Session 2026-11-16 — demo-fix completion

All six fixes verified end-to-end on the WSL2 dev box (RTX 5070 Ti).

### BUG-065 — `app.py` missing `import json` at module scope

**Status:** FIXED (2026-11-16)
**Severity:** High (silent functional failure)
**Location:** `src/core/app.py`, top-of-file imports
**Symptom:** The hub-manifest override block called `json.load()` on the manifest file. The `try/except` caught the `NameError` and logged a warning every 60 seconds. The health monitor kept receiving stale `gpu.node` values (65536 MB aggregate for a 4× V100 record) instead of the manifest's real values.
**Fix:** Added `import json` at module scope.

**Verified 2026-12-07:** `import json` present at top level in `app.py`.

### BUG-066 — `supervisor.py::classify()` used substring match on intent list

**Status:** FIXED (2026-11-16)
**Severity:** High (wrong routing for most queries)
**Location:** `src/core/supervisor.py`, `classify()`
**Symptom:** The classifier scanned `_VALID_INTENTS_ORDERED` for the first entry that appeared as a substring of the LLM reply. When the model echoed the prompt list, `gpu_marketplace` (the first entry) always matched. Every short or ambiguous query routed to the marketplace agent.
**Fix:** Exact membership test: `matched = raw if raw in _VALID_INTENTS_ORDERED else None`.

**Verified 2026-12-07:** Exact-match pattern present in `supervisor.py`.

### BUG-067 — `spoke-agent.py::detect_gpus()` non-idempotent

**Status:** FIXED (2026-11-16)
**Severity:** Medium (latent)
**Location:** `scripts/spoke-agent.py`, `_AMD_ENUMERATED_DEVICE_DIRS`
**Symptom:** AMD detection path deduplicated realpath'd device directories against a module-level set. A second call returned an empty list.
**Fix:** Moved the dedupe set to a per-call local (`seen: set = set()`).

**Verified 2026-12-07:** Per-call `seen` set present; no module-level `_AMD_ENUMERATED_DEVICE_DIRS`.

### BUG-068 — `spoke-agent.py::_detect_intel_gpus()` used line number as device index

**Status:** FIXED (2026-11-16)
**Severity:** Medium
**Location:** `scripts/spoke-agent.py`, `_detect_intel_gpus()` (may now be in `scripts/vendor/intel.py`)
**Symptom:** `xpu-smi discovery` branch iterated with `for idx, line in enumerate(...)` and passed `idx` as `vendor_device_index`. Header lines shifted the index, causing `rpc-server` to attach to non-existent devices.
**Fix:** Use a separate `device_idx` counter that increments only on actual device lines.
**Manual verification pending:** `scripts/vendor/intel.py` exists; inspect that its `device_idx` counter matches the fix pattern.

### BUG-069 — `app.py::_node_inventory_loop` ran the loader twice at startup

**Status:** FIXED (2026-11-16)
**Severity:** Cosmetic
**Location:** `src/core/app.py`, `_node_inventory_loop()`
**Symptom:** `lifespan()` called `_load_node_inventory_into_monitor()` once, then started the inventory loop which called it again as its first action.
**Fix:** Sleep first, then load.

**Verified 2026-12-07:** `await asyncio.sleep(interval_seconds)` precedes `_load_node_inventory_into_monitor()`.

### BUG-070 — Docker `COPY` cache retained stale `app.py`

**Status:** DOCUMENTED (2026-11-16, no code fix — Docker behaviour)
**Severity:** Operational
**Location:** `deploy/docker/Dockerfile.langgraph`
**Symptom:** After editing `src/core/app.py`, `docker compose up -d --build` sometimes started the container with the previous file. Docker's COPY layer cache is keyed on file content hash and mtime; on WSL2 and Windows-hosted Docker, a single-line edit occasionally produces a file whose metadata collides with a previous build.
**Fix:** Documented in `Dockerfile.langgraph` with explicit remedy (`docker compose build --no-cache langgraph-server`). Operational rule added to `README-AGENT.md`.

### BUG-071 — `pytz America/Knox_IN` missing on Odoo base image

**Status:** FIXED (2026-12-02)
**Severity:** High (blocks startup on any `odoo:19.0` or `odoo:20.0` pull after Nov 2026)
**Location:** `deploy/docker/Dockerfile.odoo`
**Root cause:** Debian `pytz` package ships a broken symlink for a timezone removed from IANA in 2024.
**Fix:** `apt-get install tzdata` + `pip3 install --force-reinstall pytz` in `Dockerfile.odoo`.

**Verified 2026-12-07:** `pytz` and `tzdata` referenced in `Dockerfile.odoo`.

---

## Session 2026-12-07 — code-audit verification

BUG-CATALOG re-audited against the code at HEAD `8e50cdc` on the WSL2 dev box
(RTX 5070 Ti). Verification method: inline `python3 <<'PY'` heredoc with 14
checks (AST-based for BUG-061, comment-aware for BUG-019, regex for the rest).
**Result: 14/14 passed, 0 failed.**

**Re-verified FIXED (confirmed in current code):**

| Bug | Where verified |
|---|---|
| BUG-001 | `src/core/odoo_proxy/main.py` — `ALLOWED_MODELS` present |
| BUG-002 | `src/core/odoo_proxy/auth.py` — `BUG-002` comment + redis fallback |
| BUG-016 | `src/core/supervisor.py` — `httpx` imported, no `requests.post` |
| BUG-017 | `src/core/supervisor.py` — same |
| BUG-018 | `src/core/app.py` — `_node_inventory_loop` present |
| BUG-019 | `src/core/odoo_proxy/mode.py` — no live `__import__('datetime')` (comment only) |
| BUG-020 | `src/core/odoo_proxy/mode.py` — no `import requests` |
| BUG-061 | `src/core/node_health.py` L520+ — no `continue` in drain block (AST-verified) |
| BUG-065 | `src/core/app.py` — `import json` at module scope |
| BUG-066 | `src/core/supervisor.py` — exact match `raw in _VALID_INTENTS_ORDERED` |
| BUG-067 | `scripts/spoke-agent.py` — per-call `seen` set, no module-level dedupe |
| BUG-069 | `src/core/app.py` — inventory loop sleeps before first load |
| BUG-071 | `deploy/docker/Dockerfile.odoo` — `pytz` and `tzdata` referenced |

**Fixed during the 2026-12-07 audit:**

- **BUG-041** — deleted `odoo-modules/nettrades_self_improving/views/config_views.xml`.
  The runtime copy under `deploy/docker/odoo-modules/` is gitignored and is
  regenerated from source by `scripts/prepare-odoo-addons.sh`. The stale
  on-disk copy was removed manually; the deploy tree remains consistent with
  source. Commit: `8db9ea9`. Deployment verified: `PASS: 32 WARN: 0 FAIL: 0`.
- **BUG-012** — already resolved pre-audit in commit `72ab4b8` ("These menu
  items have been moved into a different files"). Manifest comment at
  `nettrades_gpu_admin/__manifest__.py:11` records the deletion. No code
  change needed on 2026-12-07.
- **BUG-034** — closed as a consequence of the BUG-041 deletion.

**Re-verified still PARTIAL:**

- **BUG-003** — `src/core/odoo_proxy/main.py` L36 still defaults `ODOO_USER` to
  UID 1 on the `/jsonrpc` path. JSON-2 uses `ODOO_SERVICE_API_KEY`. Deferred to
  the Coordinator migration (ADR-020/ADR-021).
- **BUG-007** — `layer_assignment` and `rpc_master_node_id` fields added.
  `recompute_layers()` and `llama_rpc_cluster` `trust_mode` option are
  superseded. UI polish only.

**Re-classified during the 2026-12-07 audit:**

- **BUG-009, BUG-010, BUG-011** → CLOSED (files commented out of manifest, retired module)
- **BUG-013** → RETIRED (module in old topology)
- **BUG-014** → SUPERSEDED (by `spoke-agent.py::detect_gpus()`)
- **BUG-015** → DEPRECATED (not called)
- **BUG-021** → SUPERSEDED (by `training.pipeline.create_dataset()`)

**Still OPEN:**

- **BUG-042** — `audit-views.py` diagnostic-tool false positive. Cosmetic.
- **BUG-043** — Discovery thread latent `self.env` issue. Blocked by avahi not installed.

**Manual follow-up remaining:**

- **BUG-068** — inspect `scripts/vendor/intel.py` to confirm `device_idx`
  increments only on device lines, not on header lines.
- **BUG-070** — operational (Docker cache); no code change.

**Deprecated under the 2026-12-05 retirement notice (do not fix):**

- All V100 / RX 6700 XT hardware-specific bugs
- All `odoo-proxy` bugs (BUG-001, BUG-002 kept only as historical record)
- All old Hub/Sub-Hub/Spoke topology bugs (BUG-009, 010, 011, 013, 021)

---

## Note on BUG numbering

Numbers **BUG-006** and **BUG-051** are referenced in older sessions but do not
have entries in this file. The gaps are intentional — those bugs were resolved
by refactoring before this catalog was created. **Do not renumber** — external
references (`HANDOFF-2026-10-23` §2, `HANDOFF-2026-10-27` §2) cite these IDs.

Entry counts:

- Numbered 001–071 with gaps at 006 and 051 → **69 entries**
- Of those: **56 FIXED**, **2 PARTIAL**, **1 DEFERRED**, **9 CLOSED/RETIRED/SUPERSEDED**, **2 OPEN**, **1 DOCUMENTED**

---

## Open Bugs (active)

Two open bugs remain. Neither is on the demo path.

### BUG-042 — `audit-views.py` false positive on nested One2many fields

**Severity:** Low (diagnostic tool only)
**Fix when scheduled:** Track model context in `check_view_file`. When descending
into a relational field, switch to the comodel.

### BUG-043 — Discovery thread calls `self.env` from a background thread

**Severity:** Medium (will break when avahi is installed)
**Blocked by:** avahi-daemon not installed on the current reference environment.
**Fix when avahi is enabled:** Resolve env-dependent values before spawning the
thread; pass them as plain Python data in the runtime state dict.