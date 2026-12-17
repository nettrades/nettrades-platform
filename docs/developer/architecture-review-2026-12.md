# Architecture review: DECISIONS.md tested against use cases

**Date:** 2026-12-17. **Scope:** ADR-001 to ADR-041 in `DECISIONS.md`, the proposed ADR-043 (`odoo-exit-plan.md`), the NODE host-safety design (`node-host-safety.md`), and the code on `main` where an ADR describes it.

**Method:** 30 use cases, from one person with a gaming PC to an organisation with several data centres, each walked through the decisions. A use case passes when the ADRs give a complete answer that doesn't contradict another ADR or the code. Otherwise it points to a finding (R1–R15) or a missing decision (section 4).

## 1. Verdict

The direction is right for NETTRADES. These choices are sound, are what the market and the research support, and should be kept:

- **NODE first** (ADR-025, ADR-033): installs like LM Studio, works alone, and joins a Coordinator later.
- **A self-hosted control plane** (ADR-006, ADR-028): no NETTRADES cloud in the path; the HUB is optional.
- **Identity:** Keycloak with the customer's identity provider brokered behind it, and authorisation in NETTRADES' own tables (ADR-034).
- **Fail-loud inference:** never a silently different model (ADR-007).
- **Data classes** that decide where work may run (ADR-037), and **federation by peering and exports** rather than replication (ADR-040).
- **Upgrades:** automatic, expand-then-contract, no down migrations, no required stops (ADR-041).
- **The expert loop** with an evaluation gate (ADR-039).
- **Transaction safety at the connector boundary** (ADR-029).

The problems are not in the direction. They are:

1. **Drift between decisions.** The ADRs were written over five months, while Odoo moved from core to connector. Several still give Odoo or the Launcher a role that later ADRs removed (R2, R4, R7, R9).
2. **Missing decisions** for what the next work needs: application keys, inference providers such as Dynamo, a definition of "the same model", quotas and priorities, NODE host safety, and one daemon for every NODE role (section 4).
3. **Scope against capacity.** The ADRs commit one maintainer to a NODE, a 23-service Coordinator, a HUB with two marketplaces, federation, an expert loop with fine-tuning, and CRA, AI Act and ISO 27001 compliance. ADR-039 already orders the work. Section 5 makes that order stricter, so the core path is finished before the HUB.

## 2. Findings

| # | Finding | Where | Recommendation |
|---|---|---|---|
| **R1** | **The inference decisions disagree, and "the same model" is undefined.** ADR-007 makes Dynamo the primary track, with a fixed failover order. ADR-024 says replica routing across NODEs comes first and Dynamo is "an `InferenceBackend` implementation, not a default". ADR-007 forbids "a smaller model", but not a different quantisation or engine of the same model (for example Dynamo FP8 versus llama.cpp Q4_K_M on NODEs). Its session affinity ("a conversation stays on its track") is stricter than the KV cache requires: the transcript survives, so a conversation can move tracks **between** turns at the cost of one prompt re-processing. | ADR-007, ADR-024 | New ADR-045 (section 4). |
| **R2** | **The platform gateway lives in the Odoo proxy.** ADR-021 and ADR-027 make `odoo-proxy` "the platform gateway (auth, mode, sessions, audit)", and the operational mode is enforced in `src/core/odoo_proxy/mode.py`. With Odoo leaving the Coordinator, a Coordinator without Odoo would have no mode enforcement. | ADR-021, ADR-027 | The mode belongs in the Coordinator's inference and connector gateway, whatever the connector. The proposed ADR-043 already renames `odoo-proxy` to the Connector Gateway; it should also move mode enforcement out of the Odoo path. #185 moves the mode into the Coordinator: stored in its own database and applied to routing and providers. The single point where requests leave follows with #180. |
| **R3** | **The GPU worker is Python and contradicts ADR-030.** ADR-030 says Python must not supervise NODE processes or manage WireGuard. `scripts/spoke-agent.py` does both: it runs `rpc-server` and `wg-quick`. There are also three hardware detectors: `scripts/lib/detect.py`, `spoke-agent.py` and the Go daemon's `internal/gpu`. ADR-019 knows of two. | ADR-019, ADR-030 | New ADR-047: the GPU worker becomes a role of the Go NODE daemon; the Go detector is the runtime source of truth. |
| **R4** | **Modules are supervised by the Launcher.** ADR-023 says "the Launcher supervises them". A headless NODE or GPU server has no Launcher running. ADR-030 gives process supervision to the daemon. | ADR-023 | Amend: the daemon supervises modules; the Launcher only shows them. |
| **R5** | **The health monitor's pull probe needs the NODE to listen.** ADR-008 probes each NODE's `/health` every 10 s. The NODE API is loopback-only by design (ADR-022, ADR-033). With signed heartbeats (#167), the probe adds nothing for NODEs. | ADR-008 | Amend: NODEs are judged by signed heartbeats; the pull probe stays for services the Coordinator runs itself. |
| **R6** | **WireGuard address ranges are fixed /24s** (`wireguard-manager.sh`: `10.10.10.0/24`), so at most 253 peers per network. The local-network mode with a firewall allow-list (decided 2026-12-17) is not recorded. | ADR-009 | Amend: configurable ranges (a /16 or an IPv6 ULA prefix by default); record LAN mode with the Coordinator-only allow-list, and WireGuard required over the internet. |
| **R7** | **The admin console checks an Odoo group** (`nettrades_gpu_admin.group_gpu_administrator`). | ADR-013 | Amend: roles from ADR-034 (owner, admin, operator…). |
| **R8** | **Shared bootstrap keys.** `.env` holds `LANGGRAPH_API_KEY` and `PROXY_API_KEY`: one key per service, shared by every caller. ADR-034 wants service accounts and scoped, hashed API keys. | ADR-022 | Replace them with the application keys and service identities of ADR-044. Keep `.env` for the database password and the OpenBao bootstrap only. |
| **R9** | **The Odoo upgrade ADR is obsolete.** ADR-017 plans an Odoo 20 upgrade of NETTRADES modules. After the Odoo exit, NETTRADES depends on no Odoo version; the connector supports the versions customers run. | ADR-017 | Supersede with ADR-043, as `odoo-exit-plan.md` §9 proposes. |
| **R10** | **The Coordinator is heavy for a small office.** 23 services on `main`, plus Keycloak (1–2 GB, ADR-034). An eight-person office runs that on a desktop that is also a NODE. | ADR-034, ADR-036 | Amend ADR-036 with a **small** profile: no monitoring stack by default (a status page instead), Valkey only with the HA tier, the speech and training services off. Publish a memory budget per profile, and apply the NODE host-safety limits to the Coordinator's containers too. |
| **R11** | **There is no unit below the tenant.** A Coordinator is single-tenant (ADR-028) and there is one per network (ADR-031). A department on the same network can't have its own quota, its own models, or data hidden from other departments. | ADR-028, ADR-031 | Add **workspaces** inside a tenant: members, quotas, allowed models and data access. Simpler than a Coordinator per department. ADR-044 covers it. |
| **R12** | **No decision on quotas and priorities.** ADR-006 lists "budgets", and ADR-040 has quotas for exports, but nothing says how interactive chat, agent runs, batch jobs and training share GPUs, or what an API key may consume. | ADR-006 | ADR-045: priority classes and quotas. |
| **R13** | ADR-032 says "four public interfaces" and lists five. | ADR-032 | Text fix: "five". |
| **R14** | **Training on office GPUs needs pre-emption.** ADR-039 trains adapters on the organisation's GPUs. Host safety (`node-host-safety.md`) takes the GPU back within 2 s when someone returns. Training jobs that can't stop and resume would lose hours of work. | ADR-039 | Amend: training jobs checkpoint regularly and resume; they run at the lowest priority and prefer dedicated machines and quiet hours. |
| **R15** | **Sign-in when the internet is down.** With brokered identity, a new sign-in through Entra or Google needs the internet. Existing sessions keep working until their refresh tokens expire. | ADR-034 | Document the offline behaviour; local break-glass accounts already exist. An organisation that must sign in offline uses LDAP federation or local accounts. |

## 3. Use cases

**Result:** Pass, the ADRs answer it fully. Gap, a finding (R) or a missing ADR (section 4).

### People and small offices

| # | Use case | ADRs | Result |
|---|---|---|---|
| 1 | A person installs a NODE on a gaming PC and chats with a local model. | 025, 033, 022 | Pass |
| 2 | The same person points VS Code (or another tool) at the NODE's local API, and wants a separate key per tool that can be revoked. | 033, 022 | **Gap:** the NODE has one daemon token, held by the Launcher. → ADR-044 |
| 3 | The same person starts a game while a model is loaded. | `node-host-safety.md` | Pass once phase 2 (#173) ships. → ADR-046 records it |
| 4 | The person's chat uses a local MCP server (files, a calendar), as LM Studio's chat can. | 032, 033 | **Gap:** ADR-032 puts MCP only on the Coordinator, as a server; it says nothing about the NODE as an MCP host. → ADR-044 |
| 5 | An office of 8 runs a Coordinator on a 32 GB desktop with an RTX 4070, which is also a NODE. | 036, 034 | **Gap:** no memory budget or small profile. → R10 |
| 6 | The office's PCs serve requests at night and are given back in the morning. | 024, `node-host-safety.md` | Pass (phases #173–#175) |
| 7 | An employee leaves and is removed in Entra ID. | 034 | Pass: sessions, API keys and MCP tokens are revoked within one token lifetime |
| 8 | The office's internet connection is down for a day. | 028, 036, 034 | Pass for running work. New brokered sign-ins wait. → R15 |
| 9 | A developer in the office uses the NODE's API from a laptop on the same LAN. | 033 | **Gap:** "per-client keys and TLS" is decided, but not where the TLS certificate comes from. → ADR-044 (the Coordinator issues NODE certificates; a standalone NODE uses a pinned self-signed certificate shown as a fingerprint) |

### Organisations with a data centre

| # | Use case | ADRs | Result |
|---|---|---|---|
| 10 | An organisation runs NVIDIA Dynamo on 32 H100s and wants the Coordinator to send work to it. | 007, 024 | **Gap:** Dynamo is named as a track, but there is no way to register it, store its credential, or put it under the routing rules. Dynamo's own frontend has no client authentication; NVIDIA says to put an authenticating gateway in front. → ADR-045 |
| 11 | Two departments share one network. Each needs its own budget, and one department's sensitive data must never reach the other's users or models. | 028, 031, 037 | **Gap:** no unit below the tenant. → R11, ADR-044 workspaces |
| 12 | A person's script calls the Coordinator's OpenAI-compatible API with an API key, within a monthly token budget. | 032, 034 | **Gap:** keys are mentioned in ADR-034, but scopes, quotas and their link to workspaces are not decided. → ADR-044, ADR-045 |
| 13 | The organisation lends spare Dynamo capacity to a spin-out company (a different organisation). | 037 | Pass: this is the marketplace (`trusted-provider` class) |
| 14 | A chat starts on Dynamo (FP8). Dynamo fails, and the NODE replicas run the same model as Q4_K_M. | 007 | **Gap:** ADR-007 doesn't say whether that is "the same model". → R1, ADR-045 model identity |
| 15 | A conversation continues the next day, after the RPC cluster it used was rebuilt. | 007 | **Gap:** ADR-007's affinity says it stays on its track, and the track is gone. → R1 |
| 16 | Embedding a million documents in a batch job slows everyone's chat. | 006 | **Gap:** no priorities. → R12, ADR-045 |
| 17 | A headless Linux GPU server joins as a NODE with modules (for example an MCP bridge). | 023, 030 | **Gap:** module supervision needs the Launcher. → R4 |
| 18 | The AMD rig with six GPUs serves as GPU workers. | 030, 019 | **Gap:** the worker is Python, against ADR-030. → R3, ADR-047 |
| 19 | One site enrols 1,000 NODEs. | 008, 009 | **Gap:** a /24 holds 253 peers; the pull probe needs NODEs to listen. → R5, R6 |

### Large and regulated organisations

| # | Use case | ADRs | Result |
|---|---|---|---|
| 20 | Coordinators in two countries share capacity; one country's data must stay in that country. | 040, 037 | Pass |
| 21 | An agent creates a purchase order in SAP through MCP, and the network fails mid-call. | 029, 021 | Pass: idempotency key and saga |
| 22 | A customer's Odoo is the business system, and the Coordinator runs without Odoo itself. | 020, 043 (proposed) | Pass with ADR-043. **Gap** until then: mode enforcement sits in the Odoo proxy. → R2, #185 |
| 23 | The organisation sets 🔴 100% Sovereign AI (no external AI), and the GPU cluster is down. | 007 | Pass: fail loud, never an external API. Depends on R2 being fixed for Coordinators without Odoo (#185) |
| 24 | Claude Code connects to the Coordinator's MCP server. | 032, 034 | Pass: OAuth through Keycloak with CIMD |
| 25 | A user asks the Coordinator to act in their own GitHub or Microsoft 365 account through an MCP server. | 034 | **Gap:** ADR-034 forbids token passthrough and says the gateway uses "its own credentials". Per-user delegated credentials (each user's own OAuth grant, stored and refreshed by the Coordinator) are not decided. → ADR-044 |
| 26 | An organisation installs with no internet access. | 036, 041, 034 | Pass: offline bundle; MCP clients pre-registered because CIMD fetching needs the internet |
| 27 | An auditor asks who approved an agent's payment last March, with which model. | 038 | Pass |
| 28 | A Coordinator three minor releases behind upgrades itself. | 041 | Pass |
| 29 | An expert corrects an answer, and the adapter is retrained overnight on office GPUs; someone arrives at 06:00. | 039, `node-host-safety.md` | **Gap:** training must checkpoint and resume. → R14 |
| 30 | A third-party developer builds an app on the SDK, using an application key, and lists it on the marketplace. | 032, 037 | **Gap:** application keys. → ADR-044 |

**Totals:** 14 pass (use case 22 only once ADR-043 is accepted), 16 gaps. Every gap maps to one of R1–R15 or to the four new ADRs below.

## 4. Missing decisions (proposed ADRs)

ADR-042 is reserved for Agent Studio and ADR-043 for the Odoo exit (`odoo-exit-plan.md` §9), so the new ADRs start at ADR-044. Their full text is prepared for the maintainer, because `DECISIONS.md` is human-only.

| ADR | Title | Closes |
|---|---|---|
| **ADR-044** | **Application access: keys, workspaces and MCP.** Application keys on the NODE and on the Coordinator: named, hashed, scoped, with expiry, quota and workspace, and revocable. The NODE serves the local network only with a key and TLS. The NODE's chat is an MCP host for local MCP servers, off by default, approved per server. The Coordinator's MCP server uses OAuth (ADR-034). Outbound MCP: the Coordinator's own credentials, or each user's delegated grant, kept in OpenBao and never passed through. Workspaces inside a tenant. | use cases 2, 4, 9, 11, 12, 25, 30; R8, R11 |
| **ADR-045** | **Inference providers, model identity and placement** (revises ADR-007 and ADR-024). **Providers** are NODE replicas, RPC clusters, registered data-centre engines (NVIDIA Dynamo, vLLM, SGLang) behind an authenticating gateway with their credential in OpenBao, federated peers and external APIs. Placement follows policy (data class, mode, workspace, priority), not a fixed order. **Model identity** = model family + version + weights checksum + quantisation class; failover only to the same identity, or to an equivalent the organisation has declared. **Affinity** is per turn: a conversation can move between turns. **Priority classes:** interactive, agent, batch, training. Quotas per key and workspace. | use cases 10, 12, 14, 15, 16; R1, R12 |
| **ADR-046** | **NODE host safety and idle capacity.** Records `node-host-safety.md`: always-on safety limits, three modes, no record of anyone's activity, settings on the Coordinator and in the Launcher. | use cases 3, 6; R14 (with an ADR-039 amendment) |
| **ADR-047** | **One NODE daemon for every NODE role.** The Go daemon runs the engine, the GPU worker (`rpc-server`) and modules; `spoke-agent.py` is retired once the daemon covers it. The Go detector is the runtime source of truth; `scripts/lib/detect.py` remains for installer-time manifests only. | use cases 17, 18; R3, R4 |
| **ADR-048** | **NODE fleet: discovery, enrolment at scale, shared computers and the model cache.** NODEs find the Coordinator by configuration, a DNS service record or mDNS. Unenrolled NODEs show in the dashboard. They are added by pairing code, fleet token (group, maximum uses, expiry) or single-use token. Enrolment checks both sides: tokens are bound to the Coordinator's key, and the NODE pins the Coordinator's certificate. The service and model store are machine-wide on every OS. NODEs download models from the Coordinator's cache. | `use-case-large-organisation.md` steps 1 and 2 |

**The large-organisation walk-through** (`use-case-large-organisation.md`) also adds:

- ADR-031: a single site is normally one network, so it has one Coordinator with workspaces;
- ADR-034: SAML brokering in the first identity release;
- ADR-037: reserved and interruptible listings;
- ADR-045: overflow, money budgets, time windows, no self-trade, and external AI providers.

**Amendments to existing ADRs:** ADR-008 (R5), ADR-009 (R6), ADR-013 (R7), ADR-017 (R9, superseded by ADR-043), ADR-019 and ADR-030 (R3), ADR-022 (R8), ADR-023 (R4), ADR-032 (R13), ADR-034 (R15), ADR-036 (R10), ADR-039 (R14).

## 5. Recommended order

1. **Finish the NODE** (ADR-025, ADR-033, ADR-046): host safety phases, VRAM admission (#102), application keys on the NODE (ADR-044), signed installers.
2. **The Coordinator's core path:** enrolment (done, #167), ADR-047 (one daemon), the operational mode in the Coordinator (R2, #185), the Connector Gateway (ADR-043), Keycloak (ADR-034), application keys and workspaces (ADR-044), providers and priorities (ADR-045), the small profile (R10).
3. **Expert loop stages A to C** (ADR-039).
4. **Then** federation (ADR-040) and the HUB marketplaces (ADR-037).

Doing 4 before 1 and 2 are finished would spread the work across too many unfinished parts.

## Sources

- NVIDIA Dynamo secure deployment (the frontend has no client authentication; use a gateway): https://docs.nvidia.com/dynamo/dev/security/secure-deployment-guidelines
- LM Studio server authentication and MCP over its API: https://lmstudio.ai/docs/developer/core/server/settings, https://lmstudio.ai/docs/developer/core/mcp
- llama.cpp server (API keys; the MCP proxy is experimental): https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- Ollama authentication (local server has none): https://docs.ollama.com/api/authentication
