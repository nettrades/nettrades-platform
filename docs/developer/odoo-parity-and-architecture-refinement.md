# Odoo exit: functional parity, and architecture refinements

**Date:** 2026-12-23. **Builds on:** `odoo-exit-plan.md` (ADR-043) and `architecture-review-2026-12.md` (findings R1–R15).

**The rule this page adds: nothing is lost by accident.** The NETTRADES Platform must have its full functionality without Odoo. Odoo has left the stack (#269). Each function below is either:
- **rebuilt** in the platform, with its own tables, code, API and screens;
- **replaced** by something that covers the same need; or
- **retired** by an explicit maintainer decision, recorded with its reason.

Odoo stays available as a *connected* business system (ERP, CRM and the rest), like Salesforce and SAP, through the Connector Gateway (#267). Every write through the gateway has idempotency keys, compensation, one error model and audit (ADR-029, ADR-038).

The platform is not live and holds no data. Each rebuild therefore designs its schema for the finished system, with no data migration and no compatibility layers.

## 1. What Odoo provides that is easy to miss

The plan's module table (§3.1) lists the NETTRADES models. But the modules also lean on **Odoo's framework**, which provides much more than models. A survey of `odoo-modules/` (2026-12-23) found:

| Odoo feature | Used by | What the platform needs instead | Where |
|---|---|---|---|
| **Back-office screens** (87 views: lists, forms, menus, actions) | every module | An **admin console** in `nettrades-ui`, and Launcher views for the same functions. Every Odoo admin screen that is still needed gets an equivalent | #272 |
| **Users, groups and access rules** (`res.users`, `res.groups`, 41 `ir.rule` record rules) | core, gpu_admin, fairness, bridge | Keycloak sign-in (#261); roles and workspaces in NETTRADES' tables (#29); Row-Level Security per workspace (#29, #262) | #29, #261, #262, #179 |
| **Companies, multi-company** (`res.company`) | bridge, core, gpu_admin, llm_config | One tenant per Coordinator, plus workspaces (ADR-028, ADR-044) | #29 |
| **Contacts** (`res.partner`, CV, skills, experience) | core, onboarding, good_answer, ask_someone | Principals for people who sign in; expert profiles (fields, skills, reputation) in the expert loop. Customers' own contacts stay in their CRM, reached through the gateway | #238, #268 |
| **Change history** (`mail.thread`, `tracking=True`) | core, gpu_admin, ask_someone, data_collection | A change record for every change, in the same transaction. A single audit view across the domains | #275 |
| **Activities, to-dos** (`mail.activity.mixin`) | core, gpu_admin, ask_someone, data_collection | The expert loop's review queue (#238), plus notifications (#266) | #238, #266 |
| **Messages and e-mail** (`message_post`, outgoing mail) | ask_someone, gpu_admin | Notifications (#266), with an e-mail channel through the organisation's SMTP server. Keycloak sends its own sign-in e-mails | #266 |
| **Scheduled jobs** (`ir.cron`, 10 jobs) and **background jobs** (`queue_job`) | bridge, good_answer, gpu_admin, self_improving | A **job scheduler** in the Coordinator: runs once across replicas, retries, keeps a history, and is visible and adjustable by administrators | #273 |
| **Files** (`ir.attachment`, binary fields) | core, onboarding, self_improving | A **file store**: uploads and datasets with checksums, size limits, malware scanning on upload, encryption at rest, per-workspace access | #274 |
| **Settings** (`ir.config_parameter`) | ask_someone, bridge, core, data_collection, good_answer | Typed settings in `nettrades_infra` with change records, visible and adjustable in the admin console (the NODE policy pattern, #184) | #277 |
| **Payments** (`payment`, Stripe) | ask_someone (escrow), gpu_admin (credits) | HUB payments, escrow and credits (ADR-037, M6), with a payment-provider adapter | HUB |
| **Web pages, portal** (`website`) | onboarding, every module's assets | `nettrades-ui` pages | #272 |
| **Translations** | every module | Translations in `nettrades-ui` and the Launcher | #272 |
| **HTTP routes** (`/api/...` in the modules, 28) | Launcher, control plane, NODEs | Coordinator API routes, versioned, in the OpenAPI document | §2 |

## 2. Module by module: parity checklist

Status: **done** (shipped), **in progress** (PR open), **planned** (issue open), **decision needed** (the maintainer chooses rebuild or retire).

| Module and function | Platform replacement | Issue | Status |
|---|---|---|---|
| **gpu_admin:** NODE registration and tokens | NODE enrolment, a per-NODE credential, signed heartbeats | #162, #167 | done |
| gpu_admin: `gpu.node`, `gpu.cluster`, subnets | NODE registry and clusters in `nettrades_infra` | #24 | clusters shipped (`/rpc-clusters`); subnets planned |
| gpu_admin: health watchdog, high-utilisation alert (scheduled jobs) | Health monitor (ADR-008), plus alerts as notifications | #24, #266 | planned |
| gpu_admin: model routing policy (`inference.model.policy`, `multimodal.config`) | Provider placement and ADR-037 data classes | #250 | planned |
| gpu_admin: network scan, install and remove a node | NODE discovery and enrolment by the NODE itself; the dashboard lists unenrolled NODEs (ADR-048). Removing a NODE: revoke (#162) | #6, ADR-048 | planned |
| gpu_admin: fine-tune admin routes (start, status, deploy) | Expert loop stage C, behind the evaluation gate (ADR-039) | ADR-039 | planned (M4) |
| gpu_admin: pricing, credits, token economics, sharing schedule | HUB marketplace (ADR-037); the sharing schedule is the NODE's host-safety schedule (ADR-046) | HUB; #201 | planned (M6) |
| **core:** secrets API | OpenBao through Coordinator APIs | #25, #180, #264 | in progress |
| core: companies and users | [People, roles](identity.md) and workspaces, with their screens | #29, #261, #272 | done |
| core: skills, fields, reputation, qualified professionals, votes, good answers | [Expert loop stage A](expert-review.md) | #238 | done |
| core: sandbox policy | Coordinator policy (gVisor sandbox, ADR-037 classes) | #207 | planned |
| core: projects, experience, reviews | Rebuilt with the parked recruitment and freelance agents: `nettrades.project` becomes an *engagement* (Coordinator workspace record, or a HUB engagement with an outside expert), `nettrades.review` becomes per-field reputation, `nettrades.experience` becomes part of the expert profile. Until then, an organisation that keeps them in Odoo reaches them through the Connector Gateway | ADR-043 decision 10, ADR-037, ADR-039 | decided (proposed) |
| **bridge:** routing between sites | Coordinator routing (ADR-007, ADR-045); federation (ADR-040) | #259 | in progress |
| bridge: usage log, audit log, rate-limit cache | Usage in `nettrades_infra`; audit (ADR-038); quotas (ADR-045) | ADR-045 | planned |
| bridge: mDNS discovery and peers | NODE discovery (ADR-048); peering between Coordinators (ADR-040) | ADR-048, ADR-040 | planned |
| **fairness:** audits, flags, metrics, evaluator, routes | [Fairness checks](fairness.md) of each model. A table there has every function, with what was retired and why | #276 | done |
| **data_collection:** episodes, feedback, annotations, edge cases, metrics | Expert loop stages A–B | #238 | planned |
| **self_improving:** loop cycles, triggers, training pipeline (scheduled jobs) | Expert loop stages B–C on the job scheduler | ADR-039, #273 | planned (M4) |
| **good_answer:** votes, reputation decay, auto-qualify, feedback processing, fine-tune trigger (scheduled jobs) | Expert loop stage A–B, on the job scheduler | #238, #273 | planned |
| **llm_config:** provider settings per company | Providers with keys in OpenBao, per workspace | #180, #25 | in progress |
| **ask_someone:** expert sessions and agreements | [Expert loop stage A](expert-review.md): ask an expert in the organisation. Agreements are for outside experts (HUB) | #238 | done |
| ask_someone: Stripe escrow | HUB payments and escrow (ADR-037) | HUB | planned (M6) |
| **wireguard:** peers | [Peers table and the existing routes](wireguard.md) | #265 | done; the screen follows in #272 |
| **notifications:** user notifications | [Notifications](notifications.md), with the bell on every web page. The e-mail channel is still to be built | #266, #272 | done, without e-mail |
| **onboarding:** CV parsing, profile wizard | Expert vetting and the expert profile, rebuilt with the recruitment agent and stage D of the expert loop; CV parsing on the organisation's own computing, every field confirmed by the person. The other three meanings of onboarding are decided elsewhere: NODE first run (#302), NODE enrolment (ADR-048), joining an organisation (ADR-034, #261) | ADR-043 decision 11, #268, #274 | decided (proposed), parked |
| **queue:** `queue_job` | [Job scheduler and outbox](background-jobs.md) (ADR-029) | #273 | done |
| **Agents** using Odoo's models | [Platform modules for platform data, the Connector Gateway for business data](building-agents.md). They propose and change nothing until the autonomy kernel (#293) | #268 | done |

**For #269:** the rows that are *planned* or *in progress* were prototypes in Odoo, without users or data. By approving #269 the maintainer accepts them as later work, under the issue or decision that each row names. The modules' code stays available as a reference (`odoo-exit-plan.md` §7).

## 3. Every screen, one by one

The inventory that #272 asks for: the 42 files in `odoo-modules/*/views/` and the pages in the modules' `data` and `templates` folders. **Here** means that the platform has it today, without Odoo. **Not needed** gives the reason, and the maintainer confirms it with #269. Everything else names its issue or decision.

| Screens in Odoo | In the platform |
|---|---|
| **core:** `nettrades_user_views` | **Here:** admin console, People |
| core: `nettrades_company_views` | **Here:** People, Workspaces. A Coordinator is for one organisation (ADR-044) |
| core: `nettrades_field_views` | **Here:** Experts. The fields, and who answers in each |
| core: `nettrades_core_menu`, `nettrades_core_menu_root` | **Not needed:** menus of Odoo. The console has its own |
| core: `nettrades_experience_views`, `nettrades_project_views`, `nettrades_review_views` | ADR-043 decision 10: with the recruitment and freelance agents |
| core: `portal_data` (links to jobs and the GPU marketplace) | **Here:** the first page (#507). Jobs: #268. Marketplace: HUB, #292 |
| **ask_someone:** `expert_session_views` | **Here:** the page Questions to experts |
| ask_someone: `ask_someone_config_views` | **Here:** Settings, Asking an expert. Distance, map service and fee are for experts outside the organisation: HUB |
| ask_someone: `expert_agreement_template` | HUB, with outside experts (ADR-037) |
| **bridge:** `bridge_route_views`, `bridge_config_views`, `bridge_company_config_views` | **Here:** Routing, AI models. Between Coordinators: ADR-040 |
| bridge: `bridge_usage_log_views` | **Here:** [Usage](usage.md) |
| bridge: `menu_views` | **Not needed:** menus of Odoo |
| **data_collection:** `data_episode_views`, `data_feedback_views`, `data_annotation_views`, `data_edge_case_views`, `data_metric_views` | Ratings of answers are **here** (AI models). Datasets: #239 |
| **fairness:** `fairness_audit_views`, `fairness_config_views`, `fairness_dashboard_views` | **Here:** Fairness |
| **gpu_admin:** `gpu_node_views`, `gpu_dashboard_templates` | **Here:** Nodes |
| gpu_admin: `gpu_cluster_views` | **Here:** Cluster |
| gpu_admin: `gpu_registration_token_views` | **Here:** Nodes, and the Launcher's Tokens |
| gpu_admin: `inference_model_policy_views` | **Here:** AI models (the rules), Routing |
| gpu_admin: `multimodal_config_views` | Speech is **here** (Voice & Speech). Other kinds of models are registered as inference providers (#250) |
| gpu_admin: `gpu_schedule_views`, `gpu_token_economics_views` | #201 and HUB (ADR-037, ADR-046) |
| **llm_config:** `llm_company_config_views` | **Here:** AI models, for the organisation and for each workspace |
| **onboarding:** `onboarding_wizard`, `res_partner_views`, `onboarding_templates` | ADR-043 decision 11: with the recruitment agent (#268) |
| **self_improving:** `loop_cycle_views`, `training_pipeline_views`, `trigger_config_views`, `trigger_event_views`, `self_improving_config_views`, `menu_views` | #239 (ADR-039, stages B and C) |
| **wireguard:** `wireguard_peer_views`, `wireguard_menu` | The peers are in the API (`/api/wireguard/users`). A screen comes when the server applies a change by itself: today somebody has to run a command there ([WireGuard](wireguard.md)) |

New in the platform, with no screen in Odoo before: workspaces, API keys and accounts for machines, invitations with a first password, settings with their limits, background jobs, files, and one list of every change.

## 4. Architecture refinements

The 2026-12-17 review found the direction right; that still holds. These refinements follow from building #29, #180, #261 and #262. They are judged against the goals for the platform: the best fit for the job, built to scale, secure, and easy to use, maintain, enhance and upgrade.

| # | Finding | Recommendation |
|---|---|---|
| **R16** | **Singletons inside the API process.** The health monitor, the NODE inventory loop and (soon) scheduled jobs run inside `langgraph-server`. With two or more replicas, each runs them. | One **leader** per job, chosen with a PostgreSQL advisory lock (already used by the migrations). A job runs only on the replica that holds the lock, and another takes over when it stops. |
| **R17** | **Per-process caches.** The operational mode, provider hosts, NODE credentials (30 s), the token keys and the sign-in de-duplication are cached per process. Changes reach the other replicas only when their caches expire. | Use PostgreSQL `LISTEN`/`NOTIFY` on a `nettrades_changes` channel. Each change to these tables notifies, and every replica clears its entry at once. The cache time stays as the fallback. |
| **R18** | **One change table per domain** (tenancy, NODE policy, providers, mode, invitations). That is good for the domain, but there is no single place to answer "what changed, by whom, when". | A read-only `nettrades_audit` **view** over the change tables, with the same columns (domain, action, target, changed_by, changed_at). Later, ADR-038's hash chain on it. No change to the domain tables. |
| **R19** | **`app.py` holds most routes** (about 1,900 lines), so each feature touches one large file. | Move routes to `routes/<domain>.py` routers (identity, nodes, providers, policy), one per domain, with the dependencies declared on the router. A mechanical move, with no behaviour change, in its own PR. |
| **R20** | **Settings are spread** across `.env`, compose, OpenBao and tables. | Three places only, each for a reason: `.env` for what is needed before OpenBao is open (bootstrap, #264); OpenBao for secrets; `nettrades_infra` for every behaviour setting, typed, with change records, shown in the admin console and the Launcher. |
| **R21** | **Event tables grow without limit** (sign-in events, egress audit, routing events). | Monthly partitions, and retention set in the admin console (defaults: 90 days for events, 1 year for audit). Dropping a partition is instant and takes no lock on new rows. |
| **R22** | **Connections at scale.** Each replica opens its own pools. | PgBouncer in transaction mode for the HA profile (ADR-036). The app already sets `SET LOCAL` only inside transactions (#29), which transaction pooling needs. |
| **R23** | **The HUB is multi-tenant; the Coordinator is not.** Designs copied from the Coordinator would not separate customers on the HUB. | The HUB's own ADR: a tenant ID on every row, Row-Level Security with FORCE from the start (#262's pattern), Keycloak Organizations for the HUB's customers, and no shared caches across tenants. |
| **R24** | **Each new service adds install steps** (OpenBao, the NODE certificates, Keycloak). | One idempotent `nettrades-setup` entry point runs every `init-*` step in order, and `verify-deployment.sh` checks the result. Re-running it is always safe. It is the same command for install, repair and upgrade. |
| **R25** | **Clients are written by hand** (Launcher, `nettrades-ui`, NODE). | The OpenAPI document is the contract: versioned paths (`/v1`), generated clients for TypeScript and Go, and a CI check that the document and the code agree (already: `regenerate-api.sh --check`). |

## 5. Issues

| Issue | What |
|---|---|
| #272 | Admin console: the needed Odoo screens rebuilt in `nettrades-ui` |
| #273 | Job scheduler replacing `ir.cron` and `queue_job`, once across replicas (R16) |
| #274 | File store replacing Odoo attachments |
| #275 | Changes reach every replica at once, and one audit view (R17, R18) |
| #276 | Fairness checks, from `nettrades_fairness`: done |
| #277 | Settings in one place, and retention of event tables (R20, R21) |
| #267 | [Connector Gateway](connector-architecture.md): done for reading |
| #265, #266, #268, #269 | WireGuard peers, notifications, agent tools, removing Odoo from the stack |

R19 (routes out of `app.py`), R22 (PgBouncer), R23 (HUB tenancy), R24 (one setup entry point) and R25 (generated clients) are follow-ups for the issues they touch. R24 starts in #261: `phase-deploy.sh` runs `init-keycloak.sh` after `init-openbao.sh`.

The two rows that needed a decision are decided in ADR-043, decisions 10 and 11. An earlier version of this page and of `odoo-exit-plan.md` said ADR-018 marked projects, experience and reviews for deletion. That was wrong: ADR-018 is about hardware detection, and the agents that use these records are kept.
