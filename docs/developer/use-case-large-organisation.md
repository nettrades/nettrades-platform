# Use case: a large organisation with its own data centre

**Date:** 2026-12-17. **Companion to:** `architecture-review-2026-12.md`.
**Method:** each step of the story below is tested three ways:

- **Decisions:** what `DECISIONS.md` says should happen;
- **Code:** what `main` does today;
- **Gap:** what is missing, and the decision that closes it (ADR numbers from the review; ADR-048 is new here).

**The organisation:**

- many departments, with staff computers in offices and shared computer rooms;
- a large data centre with thousands of NVIDIA H100 and H200 GPUs, used for its own research and as its own data centre;
- API keys from Anthropic, OpenAI and Google, and GitHub Copilot licences.

**The story:**

1. Computer room → NODEs on their own.
2. A Coordinator → finds and adds the NODEs.
3. A second department on another network.
4. The data centre runs NVIDIA Dynamo through NETTRADES.
5. Departments use local GPUs first and Dynamo at peak demand.
6. Spare data-centre capacity is sold on the NETTRADES marketplace.
7. The organisation buys from the marketplace during daytime peaks.
8. Claude, OpenAI, Google and Copilot are used on some machines, for some tasks.

## Step 1: NODEs in a computer room, on their own

| | |
|---|---|
| **Decisions** | ADR-025 and ADR-033: a NODE installs like LM Studio and works alone. ADR-046: it never takes over the computer. People use it in the day; at night it is Available. |
| **Code** | Works today: the daemon, the bundled llama.cpp, local chat, and the always-on safety limits (#176). On Windows the service keeps its models in `C:\ProgramData\NETTRADES`, shared by everyone who signs in. |
| **Gaps** | **a.** On Linux the daemon installs as a systemd **user** unit, with models in the user's home. On a shared computer each person gets their own copy of every model, and the service stops when they sign out. → ADR-048: a machine-wide service and a shared model store on Linux too. **b.** Shared computers are often re-imaged nightly, which deletes downloaded models. → ADR-048: models from the Coordinator's cache (step 2). **c.** Mass installation needs a silent installer that the IT team can push with its device-management tools (Intune, Configuration Manager, Ansible). Signed installers are still open (#10). |

**Answer:** yes, each NODE works on its own, after gap **a** is closed on Linux.

## Step 2: a Coordinator finds the NODEs, and an administrator adds more

| | |
|---|---|
| **Decisions** | ADR-034 decision 9: an admin issues a single-use enrolment token; the NODE makes a key pair; requests are signed. |
| **Code** | The Coordinator side is merged (#167): tokens, enrolment, signed heartbeats, revocation. The NODE daemon enrols with a join token and pins the Coordinator (#181, #192), and GPU workers are installed with it (#322). No NODE can discover a Coordinator yet (DNS or mDNS), and the dashboard can't find computers. |
| **Gap** | One token typed per computer doesn't work for a room of 40 computers, and nothing lets an admin see computers that are not yet enrolled. |

**ADR-048 (new): NODE fleet: discovery, enrolment at scale, shared computers and the model cache**

- **The NODE finds the Coordinator** by, in order:
  - its configuration (set by the installer or device management);
  - a DNS service record (`_nettrades._tcp.<organisation domain>`), which works across subnets;
  - mDNS on the local subnet.
- **The Coordinator finds NODEs.** A NODE that isn't enrolled announces itself on its subnet. It sends only the computer name, the NODE version and a key fingerprint, never anything about its users. The dashboard lists these as "found, not enrolled".
- **Three ways to add a NODE:**
  1. **Pairing code:** the NODE shows a short code (in the Launcher, or in the log of a headless machine). The admin types it in the dashboard, checks the computer name and fingerprint, and approves. The NODE fetches its credential by polling. The Coordinator never needs to connect to the NODE.
  2. **Fleet token**, for device-management roll-outs: a token that names a group (for example "Computer room 2"), allows a maximum number of uses, and expires. It is installed with the NODE. Each use is audited and can be revoked. This extends #167's single-use tokens.
  3. **Single-use token** (#167), for one-off machines.
- **The model cache.** The Coordinator keeps the models its NODEs use, content-addressed by SHA-256 (ADR-041 2g), and NODEs download from it over the LAN. A re-imaged lab downloads from the Coordinator in minutes, never 40 times from the internet.
- **Shared computers:** a machine-wide service and model store on every OS. People's chats belong to their signed-in account (ADR-034), never to the machine.

**Answer:** after ADR-048, yes. The dashboard shows found computers, and an admin adds them by code, or a whole room by fleet token.

## Step 3: another department, on another network

| | |
|---|---|
| **Decisions** | ADR-031: one Coordinator **per network**, where a network is a routing and trust domain within 50 ms. It is not a subnet or VLAN. ADR-040: Coordinators of one organisation federate. ADR-028: a Coordinator is single-tenant. |
| **Code** | One Coordinator, one tenant. No workspaces. Federation not built. |
| **Analysis** | A single site is usually **one network** in ADR-031's sense: the department subnets are routed to each other with a few milliseconds of latency. So the right shape is **one Coordinator for the site** (the high-availability tier, ADR-036), with each department as a **workspace** (ADR-044), and the department's own admins managing their workspace. |

**When a department should have its own Coordinator** (federated, as one organisation, ADR-040):

- it's on another site, beyond 50 ms;
- it's a separate legal entity, for example a subsidiary or a spin-out;
- it must hold its own keys and administration, for example classified or export-controlled research.

**Gap:** ADR-034's roles apply to the whole tenant. → ADR-044 adds **workspace roles**: a workspace admin manages members, keys, quotas and NODE groups for that workspace only.

**Answer:** yes, at most one Coordinator per network, and a single site is normally one network. Separate Coordinators are for separate sites, entities or security domains, and they federate.

## Step 4: the data centre runs NVIDIA Dynamo through NETTRADES

| | |
|---|---|
| **Decisions** | ADR-007 names Dynamo as a track. ADR-045 (proposed): Dynamo is a registered provider behind an authenticating gateway, with its credential in OpenBao. |
| **Code** | The Compose stack has one `dynamo` service on one host. Its key is read from `DYNAMO_API_KEY`, falling back to `OPENAI_API_KEY`. Routing knows Dynamo only as `dynamo_vram_mb` from a manifest. There is no provider registry (#180). |
| **What NETTRADES should and shouldn't do** | Thousands of H100s and H200s belong to Kubernetes and Slurm, not to NODEs. Dynamo runs on Kubernetes with NVIDIA's operator. Research jobs run on Slurm; NVIDIA's Slinky runs Slurm on Kubernetes so both share the hardware. **NETTRADES doesn't replace that scheduling.** It manages **inference**: it installs Dynamo deployments with the authenticating gateway (a NETTRADES Helm package), registers them as providers, routes to them under policy, and meters and audits use. How many GPUs go to inference rather than research stays with the data-centre team, through Kubernetes quotas or Slurm partitions. |
| **Gap** | #180 (provider registry); the Helm package with the gateway; the data-centre team's limits shown to the Coordinator, so it never asks for more than it may use. → ADR-045 |

## Step 5: local GPUs first, Dynamo at peak demand

| | |
|---|---|
| **Decisions** | ADR-045 (proposed): placement by policy, priority classes, affinity per turn. |
| **Code** | `supervisor.py` picks a track by whether the model fits in GPU memory, a static check. It doesn't look at queues or load, so it can't overflow at peak times. The RPC cluster's failover policy is read from `nettrades_infra` (`cluster_store.py`, #24). |

**Gaps**

**a. An overflow rule.** ADR-045 adds:

- a workspace's policy can say "prefer local providers; overflow to the data-centre provider when the expected wait for this priority class exceeds a target (for example 2 s to the first token for interactive chat), and come back when the local queue clears";
- per-turn affinity lets a conversation move between turns.

**b. Model identity.** The departments' NODEs run Q4 GGUF files and Dynamo runs FP8. They are different identities (ADR-045). An admin declares them equivalent for overflow, ideally after the evaluation suite shows they agree; otherwise a conversation stays with its identity and waits or fails loudly.

**c. Showback.** Each workspace's use of Dynamo is counted (GPU-seconds, tokens) and can have a quota.

## Step 6: selling spare capacity on the NETTRADES marketplace

| | |
|---|---|
| **Decisions** | ADR-037: the organisation is a "verified data centre" provider. H100 and H200 support NVIDIA confidential computing, so it could later offer the `confidential-provider` tier, if buyers' work can still run in gVisor inside the confidential VM (#201, to test). NETTRADES never holds money; a licensed payments provider does. The HUB is roadmap M6. |
| **Code** | Not built. The marketplace prototypes are frozen in Odoo (ADR-037). |

**Gaps**

**a. Reserved or interruptible.** The organisation wants its own users first. ADR-037 adds two listing types:

- **reserved:** a fixed amount for a fixed period, with a service level, which can't be reclaimed;
- **interruptible:** cheaper, and reclaimed when local demand returns. The buyer's next request goes elsewhere, and a request in progress finishes or fails loudly.

**b. The buyer's data in the seller's data centre.** The seller becomes a processor for the buyer, so a data-processing agreement is part of the listing.

**c. Licence question for the maintainer.** Whether selling capacity on the marketplace is within an organisation's free-use grant (ADR-016) is a licensing question for the maintainer and `LEGAL/`. It is not decided here.

**d. Selling and the operational mode.** The mode limits where the organisation's own requests go. Selling spare capacity is a separate choice for the administrator, off by default and possible in any mode, including 🔴 100% Sovereign AI: buyers' requests come in to run on the organisation's computers, and none of the organisation's own requests go out (ADR-037, ADR-045 decision 8, proposed). Selling is limited to what the sandbox can protect, because security and data privacy come before selling. Buyers' work always runs in a gVisor sandbox, and gVisor runs GPU work only on Linux with NVIDIA GPUs whose driver it supports. So only dedicated Linux computers with NVIDIA GPUs on the tested list can be sold, here the data-centre servers. Windows and macOS computers, other GPUs and computers people use are never sold. A computer serves the organisation or buyers, never both at once: the organisation's data is cleared from it before it is sold, and it is cleaned and verified before it comes back. Within those limits it can be sold at any time the administrator chooses (a fixed window, or whenever capacity is spare), and the organisation's own work always comes first. Requests to catalogue models are sold first, and later batch and fine-tuning work in containers that NETTRADES builds and signs; buyers' own container images and code are never run. Sold work has no route to the organisation's internal network. Design: [selling spare capacity](marketplace-selling-capacity.md) (#201).

## Step 7: buying from the marketplace during daytime peaks

| | |
|---|---|
| **Decisions** | ADR-037 data classes: only `shareable` work, or `trusted-provider` and `confidential-provider` work under their agreements, may go to the marketplace. Sovereign classes (`network`, `organisation`) never do. ADR-007: never silently. |
| **Code** | Not built (tier 4 "marketplace" exists only as a policy flag). |

**Gaps**

ADR-045 adds:

- **money budgets** for paid providers (marketplace and external APIs), per workspace, per day and per month, alongside token and GPU-second quotas;
- **time windows** in the placement policy (for example "marketplace only 08:00–18:00 on weekdays");
- **no buying from yourself:** placement never buys from the same organisation's own listing.
- **where the data may be processed:** a request carries the organisation's allowed jurisdictions (for example "EU/EEA only"), and the HUB places it only on listings whose machines are verified to be inside them, or fails loudly (ADR-040 decision 7, ADR-037, #203).

Buying in the day and selling at night is then two policies on two providers, with costs and income shown per workspace.

**The administrator decides, operational mode first** (ADR-045 decisions 8 and 9):
- **The operational mode is a hard limit**, unchanged from today, set only by the administrator, per workspace if needed:
  - 🔴 100% Sovereign AI: all requests to local GPUs; external APIs disabled;
  - 🟡 Hybrid Mode: local first; GPU marketplace when local capacity is exceeded;
  - 🟢 Cloud: local GPUs → GPU marketplace → external APIs (user-selectable).
- A workspace admin can only make it stricter. No rule, budget, agent or workflow can loosen it.
- **Within the mode**, the administrator's preferences for cost, model quality and speed, and rules per workspace, NODE group, task and time window, choose the provider. A "what would happen" preview shows the result.

"Local GPUs" means all the organisation's own computing: the GPUs and CPUs in its PCs, and its own data centre's H100, H200 and RTX 6000 servers. So a department in 100% Sovereign AI uses the departments' NODEs and the data centre's Dynamo, and at peaks its requests queue or fail loudly rather than leave. Another department can choose Hybrid Mode (adding the marketplace) or Cloud (adding Claude, ChatGPT or Gemini, picked by performance and price).

In Cloud mode only, the organisation may also let NETTRADES use its data for model training. That needs a separate opt-in, which is off by default and limited to the data classes the administrator selects (ADR-045 decision 10).

## Step 8: Claude, OpenAI, Google and Copilot, on some machines, for some tasks

| | |
|---|---|
| **Decisions** | ADR-007 track 4, "remote API", subject to the operational mode: external APIs only in 🟢 Cloud (ADR-045 decision 8). ADR-022: secrets in OpenBao. #25: move provider configuration to OpenBao. |
| **Code** | One external provider per cluster policy, read from Odoo, defaulting to OpenAI `gpt-4o`. External calls go through the Odoo bridge. Keys come from environment variables. |

**ADR-045 adds external AI providers:**

- **Where the keys live is the administrator's choice:**
  - **on the Coordinator, limited to a NODE group** (recommended): the key stays in OpenBao, and requests go through the Coordinator, which adds the key. A stolen lab computer holds no provider key.
  - **on chosen computers**, where the administrator allows it: the key is in that NODE's keychain and used only by it. The NODE still applies the Coordinator's mode and data classes, so outside Cloud mode the key is not used. If the NODE loses contact with its Coordinator, its permission to use the key lapses after 15 minutes by default; local models carry on. It reports usage counts (never content), and the key can be removed remotely.
- **Who may use which model, for what:** a policy rule names the provider and model, and limits it by:
  - workspace, role or NODE group ("some machines");
  - agent or task type ("some tasks", for example "code review agent may use Claude");
  - data class. External APIs count as data leaving the organisation, so they are used only in Cloud mode, and only for the classes the policy allows.
- **Budgets and metering** per workspace, as in step 7.
- **A NODE with no Coordinator** can hold a provider key in the OS keychain, entered by the person using it, for their own use.
- **Terms:** organisational API keys are used under each provider's commercial terms. Anthropic's commercial terms, for example, give the customer ownership of outputs and don't allow training on customer content unless the customer opts in. Consumer subscriptions (Claude Pro, ChatGPT Plus) are not API keys and can't be used.

**Copilot is different:**

- GitHub Copilot has no general model API that a Copilot licence unlocks. The Copilot SDK (generally available June 2026) embeds Copilot's agent, using the Copilot quota or the user's own keys.
- The useful direction is the reverse: Copilot in VS Code connects **to** NETTRADES through NETTRADES' MCP server (ADR-032, ADR-034), so Copilot can use NETTRADES tools, knowledge and governed models.
- NETTRADES doesn't route requests to Copilot as a model provider.

## Cross-cutting

| Topic | Finding |
|---|---|
| **Sign-in** | Many organisations sign in through SAML identity federations. ADR-034 puts SAML "later". SAML brokering should come with the first identity release. Keycloak supports it without extensions. |
| **Address ranges** | One Coordinator for a large site means thousands of NODEs: the fixed /24 ranges (R6) must go. |
| **Host safety in labs** | Computer rooms are idle at night and in holidays: the organisation schedule (ADR-046, #174) suits them, with "keep awake during quiet hours" for the labs IT chooses. |
| **Training** | The expert loop's fine-tuning (ADR-039) belongs on the data centre's GPUs or on labs at night. It must be pre-emptible (R14). |

## Summary

| Step | Works today | After the proposed decisions |
|---|---|---|
| 1 NODEs on their own | Yes (Windows); Linux needs a machine-wide service | Yes |
| 2 Coordinator finds and adds NODEs | No: no NODE enrolment client, no discovery | Yes: ADR-048 |
| 3 Second department | One Coordinator only | Yes: one site Coordinator with workspaces, or federation for separate sites (ADR-044, ADR-040) |
| 4 Dynamo in the data centre | One Compose service, key from the environment | Yes: ADR-045, #180, Helm package with gateway |
| 5 Local first, Dynamo at peaks | No: static routing, policy in Odoo | Yes: ADR-045 overflow rule and model identity |
| 6 Sell capacity | No (HUB is M6) | Yes: ADR-037 reserved and interruptible listings; licence question open |
| 7 Buy at peaks | No | Yes: ADR-045 budgets, time windows, no self-trade |
| 8 Claude, OpenAI, Google; Copilot | One provider, keys in the environment | Yes: ADR-045 external providers; Copilot through MCP |

## Sources

- NVIDIA Dynamo secure deployment: https://docs.nvidia.com/dynamo/dev/security/secure-deployment-guidelines
- NVIDIA Slinky (Slurm on Kubernetes): https://www.nvidia.com/en-us/software/slinky, https://developer.nvidia.com/blog/running-large-scale-gpu-workloads-on-kubernetes-with-slurm/
- GitHub Copilot SDK, generally available: https://blog.github.com/changelog/2026-06-02-copilot-sdk-is-now-generally-available/
- No public Copilot model API (community answer, 2025): https://github.com/orgs/community/discussions/156263
- Anthropic commercial terms: https://www.anthropic.com/legal/commercial-terms
- OAuth device authorization grant (the pairing pattern), and its cross-device caveat: https://datatracker.ietf.org/doc/html/rfc8628, https://www.ietf.org/archive/id/draft-ietf-oauth-cross-device-security-06.html
