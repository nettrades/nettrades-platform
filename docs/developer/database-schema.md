# Database Schema

**Status:** the tables of `nettrades_infra` as of migration 0042. A migration that adds a table adds it here.

The Coordinator runs a **single PostgreSQL 16 instance** with **three isolated
logical databases**. The NODE has no database yet; one is planned (§4).

Do not merge these databases. They have different access patterns, backup
schedules, and (for `checkpoints`) lifecycles.

---

## 1. Database `nettrades_infra` — Control Plane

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
| `nettrades_egress_audit` | One row per request that [leaves the organisation](one-way-out.md) or goes to one of its [business systems](connector-architecture.md): who, when, where to, what for, which data class, how much and how it went, never the question or the answer (#267, #623); [by month](settings-and-retention.md#records-by-the-month) | Shipped (0001, 0037, 0053) |
| `nettrades_egress_day`, `nettrades_egress_counted` | The same added up by day, target, purpose and data class, never by person; and up to which moment they are counted (#623) | Shipped (0053) |
| `nettrades_node_enrolment_token`, `nettrades_node_credential` | Single-use NODE enrolment tokens (hashed), revocable before use (#337, 0011), and each NODE's own credential (#162), with `answers`: whether it answers for other people (#611), and `keeps_model`: the model that it keeps ready for them (#939) | Shipped (0003, 0011, 0064, 0083) |
| `nettrades_operational_mode`, `nettrades_operational_mode_change` | The Coordinator's operational mode, one row, and a record per change (#185) | Shipped (0004) |
| `nettrades_node_policy`, `nettrades_node_policy_change` | The NODEs' policy, one row: API formats, mode lapse time (#184), model source (#310, 0010), which models people may run (#616, 0046), whether a model may look into chosen folders (#645, 0057) and propose changes to files there (#645, 0058), which programs with tools people may add (#646, 0059); a record per change | Shipped (0005, 0010, 0046, 0057, 0058, 0059) |
| `nettrades_inference_provider` | Data-centre inference engines; keys in OpenBao, never here (#180) | Shipped (0006) |
| `nettrades_inference_provider_change` | One record per provider change | Shipped (0006) |
| `nettrades_tenant` | The one tenant of this Coordinator (ADR-028) | Shipped (0007) |
| `nettrades_workspace` | Workspaces inside the tenant, one default (ADR-044) | Shipped (0007) |
| `nettrades_principal` | Users and service accounts, keyed by NETTRADES' own ID | Shipped (0007) |
| `nettrades_principal_identity` | (issuer, subject) → principal; the only place Keycloak IDs appear (ADR-034). For who comes in through the organisation's own sign-in: through which provider, and when last (#638) | Shipped (0007, 0065) |
| `nettrades_join_request` | Who asks to [join](identity.md#joining-without-an-invitation) by the organisation's own sign-in, or was refused; deleted after 30 days (#638) | Shipped (0066) |
| `nettrades_tenant_role` | Principal → the seven ADR-034 tenant roles | Shipped (0007) |
| `nettrades_workspace_membership` | Principal ↔ workspace, `admin` or `member` | Shipped (0007) |
| `nettrades_group`, `nettrades_group_member`, `nettrades_group_workspace` | Groups for departments: who is in them and which workspaces they open; the view `nettrades_workspace_access` adds them to the direct memberships (#842) | Shipped (0072) |
| `nettrades_tenancy_change` | One record per tenancy change | Shipped (0007) |
| `nettrades_invitation` | Invitations to sign in for the first time: e-mail, tenant role, expiry; used once (#261), by the verified address or with a personal link, of which only the hash is kept (#638) | Shipped (0009, 0062) |
| `nettrades_signin_event` | Sign-ins and refusals with the principal ID and a reason; no token, no Keycloak ID (#261) | Shipped (0009) |
| `nettrades_application_key`, `nettrades_application_key_change` | Application keys for the public API: SHA-256 hash and last 4 characters only, owner, workspace, scopes, expiry, quotas and usage; a record per change (#179) | Shipped (0013, 0060, 0063) |
| `nettrades_visitor` | Today's visitors of a website whose key has a limit for each of them: two counts, and an HMAC in place of the ID; deleted when the day is over (#843) | Shipped (0063) |
| `nettrades_wireguard_peer`, `nettrades_wireguard_change` | WireGuard peers: a principal's device or a NODE, its public key (never a private key), its address in `NETTRADES_WG_SUBNET` and its allowed networks, revoked or not; a record per add and revoke (#265) | Shipped (0015) |
| `nettrades_notification`, `nettrades_notification_read` | Notifications for one principal, a workspace's members or tenant roles (admin and operator for NODEs, the mode and providers); one read row per principal; deleted after `retention.notifications_days` (#266) | Shipped (0016) |
| `nettrades_inference_request` | One row per request to the OpenAI-compatible API: key, owner, workspace, model asked for and served, where it ran (NODEs, RPC cluster, computers that answer for others, or registered engine), engines tried, data class, status, tokens (and whether they are an estimate) and timings; never the prompt, the answer or a key (#26, #435, #437) | Shipped (0014, 0017, 0020, 0045, 0064) |
| `nettrades_mcp_call` | One row per use of a tool of the [MCP server](mcp-server.md): who, with which key, workspace, tool, outcome and duration; never the question, the answer or what was found (#31) | Shipped (0060) |
| `nettrades_router_policy`, `nettrades_router_policy_change` | The [AI Router](ai-router.md)'s settings, one row: failover, attempts, wait target, time to begin, the list for `auto`; a record per change (#435) | Shipped (0017) |
| `nettrades_model_rule`, `nettrades_model_rule_change` | [Which model answers](model-rules.md): one rule for the organisation (no workspace) and one for each workspace that has its own; a record per change, with the rule before and after (#437) | Shipped (0019) |
| `nettrades_key_file_event` | When a [recovery kit](backup-and-restore.md#recovery-kit) was made (its time and SHA-256) and when the key files last changed; never a key, a passphrase or a place (#240) | Shipped (0022) |
| `nettrades_job`, `nettrades_job_change`, `nettrades_job_run` | [Background jobs](background-jobs.md): settings of each job, a record per change, and the queue with its history (#273) | Shipped (0023) |
| `nettrades_node_change` | A record per change of who may join as a NODE: token made or revoked, NODE let in or revoked (#275), and whether it answers for other people (#611) | Shipped (0024, 0064) |
| `nettrades_audit` (view) | [Every change record](changes-and-audit.md) of the tables above, with the same columns (#275) | Shipped (0024) |
| `nettrades_setting`, `nettrades_setting_change` | [Settings](settings-and-retention.md) that an administrator changed, and a record per change (#277) | Shipped (0025) |
| `nettrades_first_page`, `nettrades_first_page_change` | What people see at the [Coordinator's address](settings-and-retention.md#the-first-page), and a record per change (#507) | Shipped (0031) |
| `nettrades_file`, `nettrades_file_key`, `nettrades_file_change` | [Files](files.md) of a workspace: name, kind, type, size, SHA-256, who and when, never the content; the tenant's data keys, wrapped by OpenBao; a record per upload, refusal and deletion, without names (#274) | Shipped (0026) |
| `nettrades_document`, `nettrades_document_part`, `nettrades_document_vector` | [Passages of documents](documents.md#what-the-database-holds): how far each document is, its passages (encrypted) with the words they are found by (hashed), and what they mean as numbers. In 16 partitions by workspace (#281) | Shipped (0038) |
| `nettrades_review_field`, `nettrades_reviewer`, `nettrades_field_reviewer`, `nettrades_review_item`, `nettrades_review_ask`, `nettrades_review_change` | [Questions to the organisation's experts](expert-review.md): subjects, who answers for them, the questions with their answers, who was asked, and a record per change without the texts (#238) | Shipped (0027) |
| `nettrades_passage` | What a workspace can [find again](expert-review.md#finding-an-answer-again): the answers of its experts, with the words they are found by (#238) | Shipped (0029) |
| `nettrades_connection`, `nettrades_connection_change` | [Business systems](connector-architecture.md) that are connected: address, what may be asked and by which workspaces, the last test, when the credential ends; never the credential; whether it is asked with one credential or as each person; and the [open views](connector-architecture.md#postgresql-views) of a database. A record per change (#267, #764, #844) | Shipped (0037, 0067, 0068) |
| `nettrades_connection_access` | Who gave [a credential of their own](connector-architecture.md#with-whose-rights) for which business system, its random name in the vault, the address that it is for and the day it ends; never the credential (#844) | Shipped (0067) |
| `nettrades_change_request` | [Changes in business systems](connector-architecture.md#changes) that were proposed to a person: in which system, and what became of each. What was proposed, with the values, is encrypted, and only that person can read it (#293) | Shipped (0069) |
| `nettrades_mail_server`, `nettrades_mail_choice`, `nettrades_mail_sent` | [Notifications by e-mail](notifications.md#by-e-mail): the mail server without its password, the kinds that each person wants, and who has got which one. Changes of the server are in `nettrades_connection_change` (#624) | Shipped (0047) |
| `nettrades_keycloak_mail` | [Which version of the mail server Keycloak has](identity.md#forgot-password), when the program on the server was last here, and why it couldn't hand it over (#624) | Shipped (0078) |
| `nettrades_diagnosis` | Until when the page [Diagnosis](diagnosis.md) shows more detail, and who switched it on (#891) | Shipped (0080) |
| `nettrades_diagnosis_change` | Who switched it on or off, who had a support file made or deleted it, and when | Shipped (0080) |
| `nettrades_support_file` | The order for the [support file](diagnosis.md#a-file-for-somebody-who-helps) and the last file (#893) | Shipped (0082) |
| `nettrades_backup`, `nettrades_backup_change` | [The backups](backup-and-restore.md#on-the-administrators-page): what the server reported last, the order for its next visit, and who changed what (#636) | Shipped (0050) |
| `nettrades_wireguard_server` | [The private network of the server](wireguard.md): what the server reported last about its interface: the devices there, and when it heard from each (#626) | Shipped (0052) |
| `nettrades_model_store`, `nettrades_model_store_change` | [The models on the server](models-on-the-server.md): what the server reported last, the order for its next visit, and who asked for what (#617) | Shipped (0051) |
| `nettrades_training`, `nettrades_training_change`, `nettrades_training_examples` | [Training on the server](training-on-the-server.md): what the server reported last, the order for its next visit, who asked for what, and the files of examples (#945) | Shipped (0084) |
| `nettrades_training_example_item`, `nettrades_learned_model`, `nettrades_learned_item` | [Learning from experts](good-answer-fine-tuning-loop.md#examples-from-the-answers-of-experts): which answers a set of examples holds, which model learned from which ones, and the workspace that may ask it; never their texts (#239) | Shipped (0085) |
| `nettrades_comparison`, `nettrades_comparison_answer` | [Is the new model better?](good-answer-fine-tuning-loop.md#compared-before-people-get-it) How far the comparison is, and what the expert said about each question. The two answers are deleted when one is judged (#239) | Shipped (0087) |
| `nettrades_learning_round` | [Learning by itself](good-answer-fine-tuning-loop.md#by-itself): when the administrators of a workspace were told that there is enough to learn from, and the training that is on its way (#239) | Shipped (0088) |
| `nettrades_service_desk`, `nettrades_service_desk_change` | [The services of the server](services-on-the-server.md): what the server reported last, the order for its next visit, and who asked for what (#778) | Shipped (0054) |
| `nettrades_alert` | [Alerts of the monitoring](monitoring.md#the-alerts) that are there or were there lately, and what people were told of them (#624) | Shipped (0049) |
| `nettrades_audit_block`, `nettrades_audit_waiting`, `nettrades_audit_check`, `nettrades_audit_change` | [The chain of the change records](changes-and-audit.md#is-the-record-complete): its blocks, the changes that aren't in it yet, what each check found, and what was done with the record itself (#621) | Shipped (0048) |
| `nettrades_answer_rating`, `nettrades_review_rating`, `nettrades_reputation` | [Whether an answer helped](expert-review.md#ratings): one rating per person and answer, and the sums for each expert and subject; never the question or the answer (#238). Where the answer is, if its person lets administrators [read it](expert-review.md#examples) (#609) | Shipped (0030, 0076, 0077) |
| `nettrades_session_rating`, `nettrades_session_ask` | [How a session went](expert-review.md#how-a-session-went): bad, fine or good, with the models that answered and the version of the platform; and when each person was asked last, or that they don't want to be. Never what was asked or answered (#609) | Shipped (0055) |
| `nettrades_fairness_set`, `nettrades_fairness_result`, `nettrades_fairness_change` | [Fairness checks](fairness.md): the organisation's own sets of questions, each set asked of one model with its scores and what was decided, and a record per change (#276) | Shipped (0035) |
| `nettrades_usage_day`, `nettrades_usage_counted` | [Usage](usage.md): requests and tokens added up by day, workspace, model, engine and outcome, never by person, with how fast each engine usually writes (#966); and up to which moment they are counted (#272) | Shipped (0036) |
| `nettrades_update`, `nettrades_update_change` | [Updates of the Coordinator](coordinator-updates.md#in-the-administration): what the updater said last and what the administrator chose (one row), and a record per choice and per update (#602) | Shipped (0039) |
| `nettrades_conversation`, `nettrades_message`, `nettrades_conversation_change` | [Conversations](conversations.md) of people with models and agents: title and texts encrypted, the words they are found by hashed, in 32 partitions by person; a record per deletion, download and upload, never what was in them (#643). `web`: a chat that [searches the web](../user/web-search.md) (#283, 0090) | Shipped (0040) |
| `nettrades_memory`, `nettrades_memory_choice` | [What the assistant remembers](memory.md) about a person in one workspace: the texts encrypted, in 32 partitions by person; and who turned it on. Whether a workspace allows it is `nettrades_workspace.memory_allowed` (#282) | Shipped (0056) |
| `nettrades_assistant`, `nettrades_assistant_version`, `nettrades_assistant_change` | [Assistants that people build](agent-studio.md): whose each is, who may use it and which version is offered to everybody, every version of it encrypted, and a record per change, never what is in it. `nettrades_inference_request` names the one that was asked and its version (#288) | Shipped (0061, 0074) |
| `nettrades_project`, `nettrades_project_member`, `nettrades_project_change` | [Projects](projects.md): what each says (encrypted), who is in it and who manages it, and a record per change, never what is in it. `project_id` of files, documents, passages and conversations says which one they belong to (#281) | Shipped (0070, indexes 0071) |
| `nettrades_assistant_check` | [Checks of an assistant](agent-studio.md#checks-before-a-new-version-is-used): how the last run of each went, the answer encrypted, for the owner only. `nettrades_assistant_version.counts` says whether a version was ever in use (#288) | Shipped (0073) |
| `nettrades_workflow_run`, `nettrades_workflow_step` | [Workflows](workflows.md): each run with what the person filled in, and what each step gave, encrypted and for that person only. `nettrades_assistant.steps` says which assistants are workflows (#977) | Shipped (0091) |
| `nettrades_conversation_rules`, `nettrades_conversation_hold` | [How long conversations are kept](conversation-rules.md): every version of the rules, and the holds (#622) | Shipped (0041, 0044) |
| `nettrades_conversation_access` | [Who may read other people's conversations](conversation-rules.md#reading-other-peoples-conversations): one person, why, whose and until when (#622) | Shipped (0042) |
| `nettrades_erasure` | [Requests to delete a person's data](conversation-rules.md#deleting-a-persons-data): who, when, how many are gone, and whether something is still kept | Shipped (0043) |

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

## 2. Database `checkpoints` — LangGraph State

| Property | Value |
| :--- | :--- |
| Purpose | Ephemeral LangGraph thread state (`PostgresSaver`) |
| Access | `langgraph-server` only |
| Lifecycle | Deleted on successful turn; survives crash for resume |
| Backup | With the nightly dump; can be lost without harm |

The OpenAI-compatible fast path (`/v1/chat/completions`, #26) writes no
checkpoint. The client holds the transcript, or the question names a
[conversation](conversations.md) that is kept in `nettrades_infra`. An interrupted request is recorded as `interrupted` in
`nettrades_inference_request`, and the client retries.

---

## 3. Database `keycloak`

Keycloak's own data: accounts, passwords (hashed) and sessions. Only Keycloak reads and changes it, with the role `nettrades_keycloak` (#261).

---

## 4. Node-local store — SQLite

The Node tier has **no PostgreSQL**. The NODE's daemon has one SQLite file, `node.db`, in its data directory: [what the NODE saves](node-architecture.md#what-the-node-saves-9).

| Table | What for |
|---|---|
| `conversation`, `message` | The Launcher's chats with the models on this computer; titles and messages are encrypted. `hidden_at`: a person deleted it, and the organisation's rule still keeps it (#644) |
| `app_key` | Application keys for the local API: the hash of each, never the key |
| `note` | Single values, such as which key the conversations have |

Secrets are in the keychain of the operating system (DPAPI, macOS Keychain, Secret Service).

When a Node joins a Coordinator, `node.db` stays as it is, and what was said before stays on the computer.

---

## 5. Connection rules (enforced by CI)

```python
# src/core/db.py — two pools, never mixed
infra_pool    = AsyncConnectionPool(conninfo=INFRA_DSN)
checkpoint_pool = AsyncConnectionPool(conninfo=CHECKPOINT_DSN)
```

**CI grep guard:** `import odoo` and `psycopg.*odoo` anywhere under `src/core/`
fails the build (Invariant #3). An organisation's Odoo is asked through the
[Connector Gateway](connector-architecture.md).

**Idempotency pattern (Phase 3):** every external write wraps
`async with conn.transaction():` with automatic retry on
`psycopg.errors.SerializationFailure`.


## 6. Backup and restore

Every database is in the nightly backup. What it holds, how long it is kept
and how to restore it: [Backup and Restore](backup-and-restore.md).
