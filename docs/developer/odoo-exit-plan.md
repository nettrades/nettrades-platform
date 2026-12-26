# Odoo exit plan

**Status:** accepted as ADR-043 (18 December 2026); decisions 8–11 amended on 23 December 2026. **Done for the Coordinator** (#269): nothing in it runs, builds or asks for Odoo. What is still to be rebuilt is in [Odoo exit: parity and refinements](odoo-parity-and-architecture-refinement.md).
**Scope:** the Coordinator first, then the HUB. The NODE never used Odoo.

Sections 2, 3 and 6.1 describe the state before.

## The data of an earlier Odoo

Earlier versions installed an Odoo of their own. An update removes its containers, and **keeps its data**: the database `odoo` in PostgreSQL and the volume `docker_odoo_data` with its files. Nothing in the platform reads them. The nightly backup still contains both.

To keep a copy, in the project's folder:

```bash
docker exec docker-postgres-1 pg_dump -U odoo -Fc odoo > odoo-database.dump
docker run --rm -v docker_odoo_data:/data:ro -v "$PWD":/out busybox tar czf /out/odoo-files.tar.gz -C /data .
```

An Odoo 19 of your own can read them: restore the database with `pg_restore`, and put the files into its data folder. It also needs the modules, from the version of this repository that you had. You can then [connect it](../user/business-systems.md).

**To delete it for good**, once you are sure that nobody needs it. There is no way back except a backup:

```bash
docker exec docker-postgres-1 psql -U odoo -d postgres -c 'DROP DATABASE odoo'
docker volume rm docker_odoo_data
```

`odoo` is also the name of PostgreSQL's administrator. Only the name is left from Odoo: don't delete that account.

## 1. Decision in one paragraph

NETTRADES' core functionality leaves Odoo and is rebuilt natively in the
platform: Coordinator services with their own databases and automatic
migrations (ADR-041), and HUB services.

Odoo becomes **one of the business systems NETTRADES connects to**, alongside
SAP, Salesforce and others. It's reached through a **Connector Gateway** that
gives every connector the same transaction control and error handling
(ADR-029).

NETTRADES also offers Odoo **Community** users a way to run AI agents locally
against their own Odoo (§8).

The platform isn't live and has no users or data. So the exit needs **no data
migration and no period of running both side by side**: features are rebuilt
and the Odoo code is removed.

## 2. Why

1. **Scale.** NETTRADES is meant for millions of users. Odoo is a monolithic
   ERP with one database per tenant and worker processes per request. It's
   the wrong engine for a platform's control plane.
2. **Upgrades.** Each Odoo major version needs a migration of modules and
   data, which is the opposite of ADR-041's automatic upgrades. The platform
   was pinned to Odoo 19 for that reason (ADR-017).
3. **Odoo's own direction:**
   - Odoo 19 deprecated the XML-RPC and JSON-RPC external APIs in favour of
     JSON-2, which is part of Community too. Removal of the old object API
     was postponed from Odoo 20 to Odoo 22.
   - Odoo 20's built-in MCP server ships in the Enterprise `ai_mcp` add-on,
     with no Community equivalent.
   - Odoo 20's AI features run on Odoo's paid cloud credits, and a third-party
     source says Odoo 20 removed the bring-your-own-key option.

   Building NETTRADES' core inside a product heading that way adds
   dependency, not capability.
4. **Performance.** The 2026-11 pilot found MCP to Odoo measurably slower per
   tool call than a pooled JSON-2 client (`connector-architecture.md`). That
   is why `odoo-proxy` exists, and the Connector Gateway keeps that direct
   path.

## 3. Starting point (code survey of `main`, 16 Dec 2026)

### 3.1 The 13 NETTRADES Odoo modules (`odoo-modules/`, about 24,000 lines)

| Module | Lines | What it does today | Where it goes |
|---|---|---|---|
| `nettrades_gpu_admin` | 6,422 | `gpu.node`, `gpu.cluster`, subnets, **NODE registration** (`/api/v1/gpu/register`, `gpu.registration.token`), network scan, install/remove node, fine-tune admin routes, pricing, credits, token economics, sharing schedule, model routing policy (`multimodal.config`, `inference.model.policy`) | **Coordinator:** NODE enrolment and registry (#24, ADR-034), clusters (#24 part 2, done: `/rpc-clusters`). **HUB:** pricing, credits, token economics, sharing (ADR-037, M6). Network scan and install/remove routes are dropped, because NODEs enrol themselves. Model routing policy moves to the Coordinator. |
| `nettrades_bridge` | 3,921 | Hub-and-spoke routing, rate-limit cache, usage and audit logs, discovery routes | **Dropped.** Routing is the Coordinator's (ADR-007). The control plane's `bridge_integration.py`, which pointed at routes that didn't exist, is deleted (#17). Usage logs go to `nettrades_infra` and audit to ADR-038. |
| `nettrades_core` | 3,594 | Companies and users, **secrets API** (`/api/secrets`), skills, fields, reputation, expert profiles, good answers, sandbox policy | **Coordinator:** identity (ADR-034), secrets through OpenBao (ADR-022), sandbox policy. **Expert loop (ADR-039):** fields, skills, reputation and qualified professionals. Projects, experience and reviews are rebuilt with the parked agents that use them: projects become *engagements*, reviews become per-field reputation, experience becomes part of the expert profile (ADR-043 decision 10). |
| `nettrades_fairness` | 2,390 | Fairness audits, flags, metrics | **Coordinator, M3**, as part of AI governance (ADR-038, ADR-039) |
| `nettrades_data_collection` | 1,910 | Episodes, feedback, annotations, edge cases | **Coordinator:** expert loop stages A–B (ADR-039, M3–M4) |
| `nettrades_self_improving` | 1,837 | Loop orchestration, triggers, training pipeline | **Coordinator:** expert loop stages B–C (M4), behind the evaluation gate |
| `nettrades_good_answer` | 1,443 | Votes, per-field reputation, `ft.*` datasets and jobs | **Coordinator:** expert loop stages A–B |
| `nettrades_llm_config` | 1,073 | LLM provider settings per company (Apexive `llm.provider`) | **Coordinator:** provider config with keys in OpenBao (#25) |
| `nettrades_ask_someone` | 803 | Expert sessions, agreements, Stripe escrow | **Coordinator:** internal review (ADR-039 A). **HUB:** paid outside experts and escrow (ADR-037, M6) |
| `nettrades_wireguard` | 594 | WireGuard peers (`/wireguard` routes in the control plane store them in Odoo) | **Coordinator: done** (#265): `nettrades_wireguard_peer` (migration 0015, `wireguard_peers.py`) behind the same `/api/wireguard` routes (ADR-009) |
| `nettrades_onboarding` | 328 | CV parsing, profile wizard | **Parked** with the recruitment agents, to be reworked (ADR-039) |
| `nettrades_notifications` | 47 | User notifications | **Coordinator: done** (#266): `nettrades_notification` (migration 0016, `notifications.py`, `/notifications`) |
| `nettrades_queue` | 18 | `queue_job` dependency | **Dropped:** the control plane's own jobs and outbox (ADR-029) |

**`third-party/`** (1.5 GB on disk) holds only Odoo add-ons: the Apexive
`llm_*` suite, `queue_job*`, `website_sale_marketplace`, `base_import_async`
and `web_json_editor`. **All of it goes with Odoo.** None of it is used by the
control plane.

### 3.2 Odoo dependencies outside the modules

| Where | What depends on Odoo | Replacement |
|---|---|---|
| `src/core/app.py` | none since #24: NODEs and GPU workers enrol with the Coordinator, and nodes and clusters are in `nettrades_infra` | done (#24) |
| `src/core/supervisor.py`, `rpc_scheduler.py` | none since #24: clusters, layer assignment, failover policy and warm spares are in `nettrades_rpc_cluster` and `nettrades_rpc_node` (`cluster_store.py`) | done (#24 part 2) |
| `src/core/tools/llm_factory.py` | none since #25: the local engine's settings come from `.env` (`LLM_BASE_URL`, `MODEL_NAME`); other providers are registered (`inference_providers.py`, keys in OpenBao) and chosen by `placement.py` | done (#25) |
| `src/core/routes/wireguard.py` | none since #265: peers are in `nettrades_wireguard_peer` (`wireguard_peers.py`); the unused `tools/wireguard_manager.py` is deleted | done (#265) |
| `src/core/bridge_integration.py` | `/api/bridge/route` (doesn't exist on the proxy) | **Deleted** (#17) |
| Generic Odoo model tools for agents (`crm.lead`, `hr.job`, `res.partner`, …) | none since #268 | **Done:** the agents ask by capability through the Connector Gateway (§6). Odoo stays reachable as a customer system. |
| `src/core/agents/*` (Ask Someone, GPU marketplace, vision) | none since #268 | done: [the agents](building-agents.md) work with the Coordinator's data and the Connector Gateway |
| `src/core/odoo_proxy/mode.py` | **Red/Yellow/Green AI routing mode**: platform policy in the Odoo proxy | **Removed** (#185): the mode is in `nettrades_infra` (`operational_mode.py`); the ADR-037 data classes are still to come |
| `src/core/odoo_proxy/auth.py` | none since #269 | **Removed**; sign-in goes through Keycloak (ADR-034) |
| `nettrades-ui` (`admin.py`, `main.py`) | none since #555 | done: sign-in through **Keycloak on the Coordinator** (ADR-034), roles in NETTRADES' tables, and requests to the Coordinator API as the person |
| Launcher (about 20 IPC handlers) | none since #269 | **Done:** its screens ask the Coordinator's API as the person who signed in. The credentials view, `install-modules` and the Odoo password are removed |
| Compose | none since #269 | **Done:** `odoo`, `odoo-proxy` and `self-improving` are removed; `connector-gateway` is new (§6) |
| Scripts (30 files) | none since #269 | **Done.** `verify-deployment.sh` checks that no Odoo is left |
| CI (`ci-cd.yml`, `tests.yml`, `deploy.yml`) | `odoo-modules/` is still a folder of the lint step | goes with the folder (§7) |
| Docs (72 files) and ADRs | Odoo as part of the platform | done for the pages about the platform as it is; older designs have a note |

### 3.3 What already points the right way

- ADR-005, ADR-011, ADR-020 and ADR-028 already say NETTRADES owns its
  entities and Odoo is a connector.
- `nettrades_infra` with automatic migrations (#141) and connection pools
  (#148) is where the rebuilt state lives.
- Node state has started moving (#158).

## 4. What stays: Odoo as a connected business system

Customers can keep using Odoo (ERP, CRM, HR, inventory, accounting and the
rest), as they can use SAP or Salesforce. NETTRADES agents read and write
those systems through the **Connector Gateway**, with:

- **Transaction control** (ADR-029): idempotency keys on every write, a
  transactional outbox, sagas with compensation, and the three required CI
  tests (serialization failure, lock timeout, a repeated idempotency key);
- **A uniform error model:** the same error codes, "safe to retry" flag and
  `Retry-After` for every system;
- **Tenant mapping** (ADR-028: external refs, never Odoo ids as NETTRADES
  ids);
- **Allow-lists** of models and methods per connector (security finding
  C7.3: the proxy checks only `execute_kw` today);
- **Audit** of every write (ADR-038).

Odoo is never an identity provider. Its users are imported through the Odoo
adapter and invited into NETTRADES, and Odoo itself can sign in through the
Coordinator's Keycloak with Odoo's `auth_oauth` or OCA's `auth_oidc`
(ADR-034).

## 5. Rebuilt natively: order of work

The order follows dependencies. Each line is one PR, or a few small ones.

| # | What | Replaces | Milestone |
|---|---|---|---|
| 1 | **ADR: Odoo exit and the Connector Gateway** (§9), with amendments | — | now |
| 2 | **NODE enrolment and registry** on the Coordinator: single-use join token, per-NODE credential; the NODE daemon enrols with the Coordinator, GPU workers included (#322) | `gpu.registration.token`, `/api/v1/gpu/register`, the shared heartbeat secret (C7.4), the Odoo copy in #158. Each NODE gets its own key pair; the Coordinator takes the `node_id` from the credential and decides worker addresses (ADR-034) | M2 |
| 3 | **Clusters and failover policy** in `nettrades_infra` | `gpu.cluster` in `supervisor.py` and `rpc_scheduler.py`: **done** (#24; `cluster_store.py`, migration 0012, `/rpc-clusters`). `llm_factory.py`'s utilisation read goes with #25 | M2 (#24 part 2) |
| 4 | **Identity: Keycloak on the Coordinator** (ADR-034). `nettrades-ui`, the admin console and the Launcher sign in through Keycloak. Local accounts, then Entra ID and Google brokered behind Keycloak. Roles and the identity mapping in NETTRADES' tables; a break-glass administrator; Odoo users imported and invited | Odoo login and password relay, Odoo groups, `uid <= 2` (M3), the Launcher's `.env` admin password | M2: Keycloak, local accounts, Entra and Google; Microsoft Graph user sync M2–M3; SCIM later |
| 5 | **Secrets and provider config** in OpenBao through Coordinator APIs; the Launcher credentials view uses them | Odoo `/api/secrets`, `nettrades.llm.company.config` | M2 (#25) |
| 6 | **Routing mode** (Red/Yellow/Green) as Coordinator policy, tied to ADR-037 data classes | `odoo_proxy/mode.py` (removed in #185: the mode is in `nettrades_infra`, `src/core/operational_mode.py`; data classes still to come) | M2 |
| 7 | **WireGuard peers** in a Coordinator table | `nettrades.wireguard`: **done** (#265; `wireguard_peers.py`, migration 0015) | M2 |
| 8 | **Notifications** in a Coordinator table | `user.notification`: **done** (#266; `notifications.py`, migration 0016) | M2 |
| 9 | **Connector Gateway** (§6), **built** for reading ([how it works](connector-architecture.md)); writing comes with the ADR-029 kernel (#293): new top-level folder, Odoo adapter on JSON-2 (with JSON-RPC for Odoo 18 and older until Odoo 22), the ADR-029 transaction kernel, allow-lists | the old `odoo_proxy` | M2–M4 |
| 10 | **Agents** use the gateway | The Odoo tools and the direct-Odoo fallbacks (C7.1): **done** for reading and proposing (#268; [the agents](building-agents.md)) | M4 |
| 11 | **Remove Odoo from the stack:** Compose, scripts, CI, Launcher Odoo features, `third-party/` | **done** (#269) for all that runs; the folders `odoo-modules/` and `third-party/` leave with the archive (§7) | M2 exit |
| 12 | **Expert loop and fairness** rebuilt per ADR-039 | the Odoo prototypes | M3–M4 |
| 13 | **HUB:** marketplaces, credits, pricing and escrow (ADR-037) | the Odoo marketplace prototypes | M6 |
| 14 | **Odoo Community offering** (§8) | — | after #9 |

**Parity before removal (2026-12-23):** nothing is removed only because it lived in Odoo. The checklist in `odoo-parity-and-architecture-refinement.md` shows for every function whether it is rebuilt, replaced, retired or planned.

**Exit criterion for the Coordinator** (end of M2):
- `docker compose config --services` lists neither `odoo` nor `self-improving`;
- no code under `src/core` names Odoo, except where `test_no_odoo.py` allows it with a reason;
- a fresh install enrols a NODE, logs a user in, routes a chat and runs
  `verify-deployment.sh` with `FAIL: 0`, with no Odoo anywhere.

## 6. The Connector Gateway: where it lives and what it's called

### 6.1 Before

The folder `odoo_proxy` in `src/core/` was three things in one folder, inside the control
plane's source tree:
1. **Odoo access:** `/jsonrpc` and `/json/2/...` passthrough;
2. **Platform functions that don't belong there:** the routing mode
   (`mode.py`) and an Odoo login (`auth.py`);
3. **Connectors for other systems:** `connectors/sap.py`, `salesforce.py`
   and `registry.py`. These are **untested scaffolding**: only the Odoo path
   has been tested against a real system. **No runtime code uses the
   registry**: the service only forwards to Odoo.

The name says "Odoo" while the folder already holds SAP and Salesforce.

### 6.2 Since #267: a top-level `nettrades-connectors/`

```
nettrades-connectors/
  README.md
  Dockerfile              # the connector-gateway image
  pyproject.toml          # its own dependencies and version
  gateway/                # FastAPI service: auth, allow-lists, error model,
                          # idempotency, outbox, sagas (ADR-029), audit
  adapters/
    odoo/                 # JSON-2 (Odoo 19+), JSON-RPC (Odoo <= 18, until 22)
    salesforce/           # REST; Salesforce hosted MCP as an option
    sap/                  # OData; MCP servers (for example AWS for SAP) as an option
    mcp/                  # generic MCP client for the long tail (n8n, …)
  tests/                  # including the three ADR-029 tests per adapter
```

**Why top level:**
- **It's a separately deployable component**, like `launcher/` and
  `nettrades-node/` already are: its own image, dependencies, release
  cadence and tests.
- **The boundary is enforced by layout.** The control plane talks to it over
  HTTP only and can't import it; ADR-029's boundary becomes a folder boundary.
- **Review and risk rules can target it** (Agent Workflow class,
  `CODEOWNERS`), since connectors touch customers' systems of record.
- **It can be found:** a contributor adding a connector doesn't have to know
  it's nested under the control plane.
- **Research on monorepo layouts** recommends shallow trees with deployables
  at a predictable level.

This repository already follows "one deployable, one top-level folder" for
`launcher/` and `nettrades-node/`.

**Names:**
- **Folder:** `nettrades-connectors`, matching `nettrades-node`.
- **Service and container:** `connector-gateway`, not `odoo-proxy`. Vendor
  names belong only to adapters (`adapters/odoo`), never to platform
  services.
- **A connector** is an adapter to one external system. **The gateway** is
  the service that hosts the connectors and enforces the shared rules.
- **Don't confuse the gateway with the NETTRADES MCP server** (ADR-032):
  there NETTRADES *is* the server for outside agents. The gateway is where
  NETTRADES is the *client* of outside systems. Separate names, separate
  folders.

**What moves out of the proxy:** `mode.py` goes to the Coordinator (step 6);
`auth.py`'s Odoo login is removed (step 4).

**The SAP and Salesforce code is rebuilt, not moved.** It's untested
scaffolding and nothing depends on it, so the adapters are written fresh
against the gateway's interfaces, with the ADR-029 tests from the first
commit. Only the Odoo adapter starts from tested code.

**Not now:** renaming `src/core` (the control plane) to `coordinator/` would
also read better, but per ADR-031 renames are their own PRs. List it as a
later step.

## 7. Where the Odoo code goes

- **The 13 modules and `third-party/`** are to leave this repository; nothing runs or builds them any more. They move to
  an archive (`archive/odoo-prototypes/`, or better a separate read-only
  repository) so their data models remain available as reference for the
  rebuilds in §5. With no users, nothing runs them.
- **The check of Odoo views** (`audit-views.py`) left with Odoo, so its open PRs
  (#35, #143) have nothing to change any more. Closing or moving those PRs is the
  maintainer's call; #143 comes from an outside contributor.
- **The vision for an Odoo add-on** lives in its own repository (§8). It's a
  new, thin add-on, not the old modules.

## 8. The Odoo Community offering: local AI agents for Odoo users

**The gap:** Odoo 20's MCP server is Enterprise-only, and Odoo's AI features
are tied to Odoo's cloud credits. Odoo Community users, and anyone who wants
their data to stay on their own hardware, have no supported way to run AI
agents locally against their Odoo.

**The offering:**
- **A thin Odoo Community add-on**, proposed technical name `nettrades_assistant`, for Odoo 19
  and 20 Community. Not `nettrades_ai`: it reads as nettrades.ai, the HUB, and the code already uses
  `nettrades_ai` for the HUB provider (ADR-043 decision 8):
  - a chat panel and agent actions inside Odoo;
  - it calls the customer's NETTRADES NODE or Coordinator;
  - it holds no AI logic and no platform data.
- **NETTRADES reaches back** into that Odoo through the Connector Gateway's
  Odoo adapter (JSON-2), under ADR-029's transaction rules.
- **Everything runs locally:** models on the NODE or Coordinator, nothing
  sent to anyone's cloud unless the customer opts in (ADR-037, ADR-039).
- **A hoster channel:** Odoo hosting partners can offer it to Community
  customers as a sovereign alternative to Odoo's cloud AI.

**What it replaces, and what it doesn't:**
- It gives Odoo Community the **AI and agent features**: questions about the
  business's data, summaries and drafts on the record in view, assistants
  built in Agent Studio (ADR-042), and, with a Coordinator, agent actions in
  Odoo with approvals, undo and audit (ADR-029, ADR-049).
- It does **not** replace Odoo Enterprise. Customers buy Enterprise for other
  apps and features, for Odoo's support and for hosted upgrades; the add-on
  adds none of these, and it works with Enterprise as well as Community.
- **With a NODE only:** chat, summaries and drafts; the person applies the
  result in Odoo. **With a Coordinator:** agents also act in Odoo, through the
  Connector Gateway, under a dedicated Odoo user with limited rights.

**Positioning:** "local AI agents for Odoo, running on your own NODE or
Coordinator". Not "avoid paying for Odoo Enterprise". The listing says what
the add-on does, not what it saves against Odoo's products.

**The Odoo Apps rules on Enterprise** (vendor guidelines, "Functionalities"
and "Additional Rules"). The add-on:
- must not break the Odoo Enterprise Subscription Agreement;
- must not alter the code that checks Enterprise licences and collects usage
  statistics, or the separation between portal and internal users;
- must not be a clone of an Enterprise module, built to duplicate its
  functions. Odoo can unpublish such an app at any time;
- must not be advertised in a way that hurts another vendor's reputation or
  business.

The add-on meets these by staying what it is: a client for a separate
platform, with its work done in NETTRADES on the customer's hardware, not a
copy of Odoo's AI app. Before it is published or marketed, the current Odoo
agreements are checked by someone qualified; the guidelines page is not the
agreement itself.

**Decisions it needs:**
- **The add-on's licence:** add-ons on the Odoo Apps store are commonly LGPL-3
  or OPL-1. A thin client can be permissive or LGPL without exposing
  platform code.
- **Where it's published:** the Odoo Apps store, OCA, or both.
- **The minimum Odoo version:** 19, because JSON-2 is in Community.
- **The Odoo Apps vendor guidelines** (https://apps.odoo.com/apps/vendor-guidelines):
  - the store name has at most 25 characters, no company name and no adjectives;
  - the technical name stays the same for every Odoo version;
  - an app that needs an outside service says so, explains what it sends,
    and asks the user's consent before sending anything. For this add-on,
    the outside service is the customer's own NODE or Coordinator;
  - no activation key: the key the add-on holds signs in to the customer's
    own NODE or Coordinator (ADR-044) and unlocks nothing.
- **Reaching a NODE from Odoo on another computer:** today the NODE's API
  serves programs on the same computer. An opt-in setting to accept requests
  from the local network (HTTPS, the application key, an allow-list of
  addresses) is a NODE security change with its own issue.
- **Who a request acts for:** one key for the whole Odoo, or each Odoo user's
  identity through the Coordinator's Keycloak (ADR-034), which gives audit
  per person.
- **Installation:** by copying the add-on into Odoo's addons path, with no
  Python dependencies beyond Odoo's own (a store rule); also through OCA
  packaging, Odoo.sh, or a hosting partner. Odoo Online can't install
  third-party apps.

## 9. Decisions and ADR changes

**New ADR (ADR-043; ADR-042 is Agent Studio):**
*"Odoo exit: core functionality in the platform; Odoo through the Connector
Gateway".* It records §1–§8.

**Amendments for the maintainer** (`DECISIONS.md` is human-only):

| ADR | Change |
|---|---|
| ADR-001 | Superseded: business entities live in the platform, not Odoo |
| ADR-012 | The version-aware Odoo connector becomes the gateway's Odoo adapter: JSON-2 first, JSON-RPC until Odoo 22 |
| ADR-017 | Superseded: no platform dependency on any Odoo version; the adapter supports the versions customers run |
| ADR-021, ADR-027 | `odoo-proxy` becomes the `connector-gateway`; the Odoo direct path stays (performance); MCP for the long tail |
| ADR-034 | Revised: Keycloak as the identity service, with the customer's identity provider brokered behind it; Odoo is never an identity provider. Patch prepared separately (`DECISIONS-ADR-034-identity.patch`) |
| ADR-036, ADR-041 | Remove the Odoo service from install tiers, backups and upgrades; add Keycloak (memory, upgrade snapshot) |

**Open decisions:**

| Decision | Proposed default |
|---|---|
| Gateway name | `connector-gateway` service in `nettrades-connectors/` |
| Where the old modules go | a separate read-only repository |
| Odoo add-on name, licence and store | Technical name `nettrades_assistant` (the same for every Odoo version); store name of at most 25 characters with no company name; LGPL-3; Odoo Apps store and OCA |
| PRs #35 and #143 (`audit-views.py`) | close or move with the Odoo code |

## 10. Sources

- Keycloak as an MCP authorization server: https://www.keycloak.org/securing-apps/mcp-authz-server; Entra ID has no Dynamic Client Registration: https://techcommunity.microsoft.com/blog/azuredevcommunityblog/building-mcp-servers-with-entra-id-and-pre-authorized-clients/4508453
- Odoo external JSON-2 API; XML-RPC and JSON-RPC deprecated from 19.0, removal postponed to Odoo 22: https://www.cybrosys.com/blog/how-to-migrate-xml-rpc-and-json-rpc-integrations-to-json-2-in-odoo-20, https://iventureteam.com/blog/odoo-json-2-api-migration-move-xml-rpc-integrations-to-odoo-20/, https://www.apideck.com/blog/how-to-integrate-with-the-odoo-api
- Odoo 20 MCP server documentation: https://www.odoo.com/documentation/20.0/applications/productivity/ai/mcp_server.html; Enterprise-only according to third parties: https://odxproxy.io/blog/odoo-20-mcp-server, https://saint-jean.co/en/blog/odoo-ai-features-and-agents
- Odoo 20 AI and IAP credits (third party): https://iventureteam.com/blog/odoo-20-ai-features-and-iap-credits-monthly-cost-breakdown/
- Community MCP options for Odoo: https://pypi.org/project/odoo-addon-ai-oca-mcp/, https://github.com/yfelico/safe-odoo-mcp
- Salesforce hosted MCP servers, GA April 2026: https://developer.salesforce.com/blogs/2026/04/salesforce-hosted-mcp-servers-are-now-generally-available
- AWS for SAP MCP server, GA May 2026: https://aws.amazon.com/about-aws/whats-new/2026/05/aws-sap-mcp-amazon-bedrock/
- Monorepo layout practice: https://alexdjalali.github.io/posts/the-ideal-repository-structure, https://nx.dev/docs/kb/folder-structure
- In this repository: `docs/developer/connector-architecture.md` (the MCP-to-Odoo latency pilot), ADR-005, ADR-011, ADR-017, ADR-020, ADR-021, ADR-027, ADR-028, ADR-029, ADR-034, ADR-037, ADR-039, ADR-041; security reviews C7.1–C7.6 and M1.
