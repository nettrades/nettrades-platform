# Database Schema

**Status:** the tables of `nettrades_infra` as of migration 0028. A migration that adds a table adds it here.

The Coordinator runs a **single PostgreSQL 16 instance** with **three isolated
logical databases**. The NODE has no database yet; one is planned (§4).

Do not merge these databases. They have different access patterns, backup
schedules, and (for `checkpoints`) lifecycles.

---

## 1. Database `odoo` — Optional ERP

| Property | Value |
| :--- | :--- |
| Purpose | Odoo CE ORM business data (only when the Odoo connector is enabled) |
| ORM | Odoo 19 / 20 (`_sql_constraints` syntax required — see BUG-* entries) |
| Access | Odoo container only. `src/core/` reaches it via `odoo-proxy` JSON-2 (preferred) or MCP (opt-in). |
| `src/core` direct access | ❌ **Forbidden** (Invariant #3) |
| Populated when | Coordinator operator enables the Odoo connector |

### Odoo model documentation (preserved from legacy schema doc)

The following models are the **NETTRADES Odoo modules** — the business-logic
layer that lives inside the optional Odoo connector.

#### `res.partner` extensions


onboarding_step, linkedin_uid, github_username, upwork_id,
profile_completeness, latitude, longitude, last_seen, is_online


#### `nettrades.experience`
Work history: `partner_id`, `job_title`, `company`, `start_date`, `end_date`,
`description`, `is_current`.

#### `nettrades.review`
Reviews: `reviewer_id`, `reviewed_partner_id`, `project_id`, `rating` (1–5),
`comment`.

#### `good.answer.vote` + `llm.feedback`
Voting and training-signal capture for the self-improving loop.
Unique index: `(user_id, answer_id, answer_model)`.

#### `user_field_reputation`
Per-field reputation with 1 % daily decay cron (`_cron_decay_reputation`).

#### `ft.dataset` / `ft.training.job`
Fine-tuning dataset + job tracking. See BUG-021 note about the pending
refactor to `llm.training.dataset`.

#### `qualified.professional` / `expert.session` / `escrow.hold`
Ask Someone lifecycle with Stripe escrow. `expert.session.status ∈ {pending,
in_progress, completed, cancelled, disputed}`.

#### `gpu.cluster` / `gpu.node`
Marketplace GPU inventory + WireGuard mesh identity. Bound to hardware via
TPM EK hash (or MAC fallback).

#### `project.milestone` / `candidate` / `candidate.match` / `project.match`
Job matching and freelance escrow lifecycle.

#### `conversation`
LangGraph thread state snapshots for medical/legal screening workflows.

> **Transaction boundary:** All writes in a single Odoo request are wrapped in
> one SQL transaction by the ORM. If the agent times out, the whole transaction
> rolls back — the ERP never sees a partial write.

---

## 2. Database `nettrades_infra` — Control Plane

| Property | Value |
| :--- | :--- |
| Purpose | Node registry, agent execution log, tenant isolation, saga state |
| Access | `src/core/` via async `psycopg_pool` |
| Migrations | `deploy/docker/migrations/nettrades_infra/NNNN_*.sql`, applied automatically by `src/core/schema_migrate.py` (the `infra-migrate` service) on every start; rules in `deploy/docker/migrations/README.md` (ADR-041) |
| Backup | Nightly `pg_dump`, retained 30 days |

### Core tables (shipped as of Phase 1)

| Table | Purpose | Phase |
| :--- | :--- | :--- |
| `nettrades_rpc_node` | Node registry; heartbeat state incl. `draining` bool | Shipped |
| `nettrades_rpc_cluster` | An RPC cluster: name, model and its file, whether it should run (at most one does), failover settings, WireGuard mesh subnet, last layer assignment; its workers are `nettrades_rpc_node` rows with its `cluster_id` (0012, #24; 0018, #480). Changes, starts and stops in `nettrades_rpc_cluster_change` | Shipped |
| `nettrades_agent_runs`, `nettrades_agent_steps`, `nettrades_tool_calls` | Agent runs, their steps and tool calls; defined with the autonomy kernel (ADR-049) | Planned |
| `nettrades_saga_log` | Distributed saga state | Shipped (0001) |
| `nettrades_idempotency_keys` | ACID idempotency for retried requests | Shipped (0001) |
| `nettrades_session_binding` | Durable form of a session's pinned inference track | Shipped (0001) |
| `nettrades_failure_log` | One row each time a failover tier fires | Shipped (0001) |
| `nettrades_secrets`, `nettrades_secrets_audit` | Operator-configurable secrets (ADR-015) and each access to them | Shipped (0001) |
| `nettrades_admin_audit` | One row per state-changing admin-console action, with before and after | Shipped (0001) |
| `nettrades_egress_audit` | One row per question to a [business system](connector-architecture.md): who, when, which kind of question and how it went, never the question or the answer (#267); [by month](settings-and-retention.md#records-by-the-month) | Shipped (0001) |
| `nettrades_node_enrolment_token`, `nettrades_node_credential` | Single-use NODE enrolment tokens (hashed), revocable before use (#337, 0011), and each NODE's own credential (#162) | Shipped (0003, 0011) |
| `nettrades_operational_mode`, `nettrades_operational_mode_change` | The Coordinator's operational mode, one row, and a record per change (#185) | Shipped (0004) |
| `nettrades_node_policy`, `nettrades_node_policy_change` | The NODEs' policy, one row: API formats, mode lapse time (#184), model source (#310, 0010); a record per change | Shipped (0005, 0010) |
| `nettrades_inference_provider` | Data-centre inference engines; keys in OpenBao, never here (#180) | Shipped (0006) |
| `nettrades_inference_provider_change` | One record per provider change | Shipped (0006) |
| `nettrades_tenant` | The one tenant of this Coordinator (ADR-028) | Shipped (0007) |
| `nettrades_workspace` | Workspaces inside the tenant, one default (ADR-044) | Shipped (0007) |
| `nettrades_principal` | Users and service accounts, keyed by NETTRADES' own ID | Shipped (0007) |
| `nettrades_principal_identity` | (issuer, subject) → principal; the only place Keycloak IDs appear (ADR-034) | Shipped (0007) |
| `nettrades_tenant_role` | Principal → the seven ADR-034 tenant roles | Shipped (0007) |
| `nettrades_workspace_membership` | Principal ↔ workspace, `admin` or `member` | Shipped (0007) |
| `nettrades_tenancy_change` | One record per tenancy change | Shipped (0007) |
| `nettrades_invitation` | Invitations to sign in for the first time: e-mail, tenant role, expiry; used once (#261) | Shipped (0009) |
| `nettrades_signin_event` | Sign-ins and refusals with the principal ID and a reason; no token, no Keycloak ID (#261) | Shipped (0009) |
| `nettrades_application_key`, `nettrades_application_key_change` | Application keys for the public API: SHA-256 hash and last 4 characters only, owner, workspace, scopes, expiry, quotas and usage; a record per change (#179) | Shipped (0013) |
| `nettrades_wireguard_peer`, `nettrades_wireguard_change` | WireGuard peers: a principal's device or a NODE, its public key (never a private key), its address in `NETTRADES_WG_SUBNET` and its allowed networks, revoked or not; a record per add and revoke (#265) | Shipped (0015) |
| `nettrades_notification`, `nettrades_notification_read` | Notifications for one principal, a workspace's members or tenant roles (admin and operator for NODEs, the mode and providers); one read row per principal; deleted after `retention.notifications_days` (#266) | Shipped (0016) |
| `nettrades_inference_request` | One row per request to the OpenAI-compatible API: key, owner, workspace, model asked for and served, where it ran (NODEs, RPC cluster or registered engine), engines tried, data class, status, tokens and timings; never the prompt, the answer or a key (#26, #435, #437) | Shipped (0014, 0017, 0020) |
| `nettrades_router_policy`, `nettrades_router_policy_change` | The [AI Router](ai-router.md)'s settings, one row: failover, attempts, wait target, time to begin, the list for `auto`; a record per change (#435) | Shipped (0017) |
| `nettrades_model_rule`, `nettrades_model_rule_change` | [Which model answers](model-rules.md): one rule for the organisation (no workspace) and one for each workspace that has its own; a record per change, with the rule before and after (#437) | Shipped (0019) |
| `nettrades_key_file_event` | When a [recovery kit](backup-and-restore.md#5-recovery-kit-key-files) was made (its time and SHA-256) and when the key files last changed; never a key, a passphrase or a place (#240) | Shipped (0022) |
| `nettrades_job`, `nettrades_job_change`, `nettrades_job_run` | [Background jobs](background-jobs.md): settings of each job, a record per change, and the queue with its history (#273) | Shipped (0023) |
| `nettrades_node_change` | A record per change of who may join as a NODE: token made or revoked, NODE let in or revoked (#275) | Shipped (0024) |
| `nettrades_audit` (view) | [Every change record](changes-and-audit.md) of the tables above, with the same columns (#275) | Shipped (0024) |
| `nettrades_setting`, `nettrades_setting_change` | [Settings](settings-and-retention.md) that an administrator changed, and a record per change (#277) | Shipped (0025) |
| `nettrades_first_page`, `nettrades_first_page_change` | What people see at the [Coordinator's address](settings-and-retention.md#the-first-page), and a record per change (#507) | Shipped (0031) |
| `nettrades_file`, `nettrades_file_key`, `nettrades_file_change` | [Files](files.md) of a workspace: name, kind, type, size, SHA-256, who and when, never the content; the tenant's data keys, wrapped by OpenBao; a record per upload, refusal and deletion, without names (#274) | Shipped (0026) |
| `nettrades_review_field`, `nettrades_reviewer`, `nettrades_field_reviewer`, `nettrades_review_item`, `nettrades_review_ask`, `nettrades_review_change` | [Questions to the organisation's experts](expert-review.md): subjects, who answers for them, the questions with their answers, who was asked, and a record per change without the texts (#238) | Shipped (0027) |
| `nettrades_passage` | What a workspace can [find again](expert-review.md#finding-an-answer-again): the answers of its experts, with the words they are found by (#238) | Shipped (0029) |
| `nettrades_connection`, `nettrades_connection_change` | [Business systems](connector-architecture.md) that are connected: address, what may be asked and by which workspaces, the last test, when the credential ends; never the credential. A record per change (#267) | Shipped (0037) |
| `nettrades_answer_rating`, `nettrades_review_rating`, `nettrades_reputation` | [Whether an answer helped](expert-review.md#ratings): one rating per person and answer, and the sums for each expert and subject; never the question or the answer (#238) | Shipped (0030) |

No table holds a password: sign-in stays in Keycloak (ADR-034).

**Row-Level Security (0007):** one Coordinator is one tenant, so rows are
scoped by workspace. The application connects as a role that bypasses RLS;
`tenancy.workspace_scope(conn, workspace_id)` switches one transaction to the
role `nettrades_workspace_scope` and sets `nettrades.workspace_id`. That role
sees and changes only that workspace's rows, and nothing when no workspace is
set. Workspace-owned tables get the same policy as they are added.

**Roles (#262):** `infra-migrate` sets these up on every start with the
PostgreSQL bootstrap account (`src/core/db_roles.py`), then applies the
migrations as `nettrades_migrate`.

| Role | Rights | Used by |
| :--- | :--- | :--- |
| `nettrades_app` | Login; no superuser, `CREATEDB`, `CREATEROLE` or `BYPASSRLS`. Rows of `nettrades_infra` (read only on `nettrades_schema_migrations`); owns the `checkpoints` tables | `langgraph-server` |
| `nettrades_migrate` | No login; owns `nettrades_infra`'s objects; default privileges grant new tables to `nettrades_app` | `infra-migrate` (`SET ROLE`) |
| `nettrades_workspace_scope` | No login; the RLS role of `tenancy.workspace_scope()` | `nettrades_app`, for one transaction |
| `nettrades_keycloak` | Login; no superuser, `CREATEDB`, `CREATEROLE` or `BYPASSRLS`. Owns the `keycloak` database only, and is the only role that may connect to it (#261) | `keycloak` |

Only these roles may connect to `nettrades_infra` and `checkpoints`. The
password of `nettrades_app` is generated once into
`deploy/docker/secrets/db/nettrades_app_password` (0600). `langgraph-server`
reads it through `NETTRADES_DB_PASSWORD_FILE`. An administrator can always
reach the databases with `docker exec postgres psql -U odoo`, which uses the
local socket and needs no password.

---

## 3. Database `checkpoints` — LangGraph State

| Property | Value |
| :--- | :--- |
| Purpose | Ephemeral LangGraph thread state (`PostgresSaver`) |
| Access | `langgraph-server` only |
| Lifecycle | Deleted on successful turn; survives crash for resume |
| Backup | Not backed up (regenerable from `nettrades_infra`) |

The OpenAI-compatible fast path (`/v1/chat/completions`, #26) writes no
checkpoint: Chat Completions is stateless and the client holds the
transcript. An interrupted request is recorded as `interrupted` in
`nettrades_inference_request`, and the client retries.

---

## 4. Node-local store — SQLite (planned, #9)

The Node tier has **no PostgreSQL**. Today the NODE's daemon keeps its settings
in files, and the Launcher's chat keeps no history. Planned:
- `~/.nettrades/node.db` — SQLite WAL mode
  - local user identity, API keys, chat history, model catalogue cache
  - `PRAGMA journal_mode = WAL`
  - `PRAGMA synchronous = NORMAL`
- OS keychain for secrets (DPAPI / macOS Keychain / Secret Service)

When a Node joins a Coordinator, `node.db` is **not** migrated — only the
identity and API key are re-issued by the Coordinator. Local chat history
stays local.

---

## 5. Connection rules (enforced by CI)

```python
# src/core/db.py — three pools, never mixed
infra_pool    = AsyncConnectionPool(conninfo=INFRA_DSN)
checkpoint_pool = AsyncConnectionPool(conninfo=CHECKPOINT_DSN)
# odoo: no pool — accessed only via odoo-proxy or MCP
```

**CI grep guard:** `import odoo` and `psycopg.*odoo` anywhere under `src/core/`
fails the build (Invariant #3).

**Idempotency pattern (Phase 3):** every external write wraps
`async with conn.transaction():` with automatic retry on
`psycopg.errors.SerializationFailure`.


## 6. Backup & restore


| DB	| Frequency	| Method	| Retention |
| :--- | :--- | :--- | :--- |
| `odoo`	| Nightly	`pg_dump -Fc`	| 30 d |
| `nettrades_infra`	| Nightly + pre-phase	`pg_dump -Fc`	| 30 d |
| `checkpoints`	| Not backed up	—	| — |
| OpenBao	| Hourly |	`bao operator raft snapshot save`	| 7 d |
| `node.db` (per Node; planned)	| On graceful shutdown	SQLite `.backup`	| user-defined |

See `backup-and-restore.md` for the scripts.















