# Capabilities and use cases: everything a hosted AI assistant does, on your own hardware, and more

**Date:** 2026-12-23. **Companions:** `architecture-review-2026-12.md`, `use-case-large-organisation.md`, `use-case-api-keys.md`, `odoo-parity-and-architecture-refinement.md`.

## 1. The goal

A person or an organisation using NETTRADES should not need a hosted assistant: Claude, ChatGPT or DeepSeek. Everything those products do, NETTRADES does on hardware the user controls. NETTRADES then adds what a hosted assistant can't:

- **Sovereignty.** The data stays where its data class allows (ADR-037). 100% Sovereign AI 🔴 never leaves the organisation. What people type into a [web chat](../user/web-search.md) does, if an administrator allows those.
- **Pooled hardware.** A gaming PC, an office of NODEs and a data centre work as one (ADR-024, ADR-045). The **GPU marketplace** adds capacity when needed and sells spare capacity safely (ADR-037, #201).
- **People in the loop.** **Ask Someone** brings an expert in the organisation, or a paid outside expert, to review or finish an answer. Their reviews train the organisation's own models (ADR-039, the expert loop).
- **Connected systems.** Odoo, SAP, Salesforce and others are reached through the Connector Gateway, with transaction control (ADR-029, ADR-043).
- **A path to autonomy.** The platform grows from an assistant into an **Autonomous Enterprise Platform** (§5), one supervised step at a time.

**What "parity" means here.** It means the same *functions*: a user can do the same tasks, the same way or more easily. Answer quality depends on the model. Open-weight models run on the NODE. Larger ones run on pooled or rented GPUs through RPC clusters, data-centre engines or the marketplace. Over time, the expert loop tunes the organisation's models on its own reviewed work. When a task truly needs a model the organisation doesn't have, Hybrid Mode 🟡 and Cloud 🟢 can use an external provider, but only for data classes that allow it, and always visibly.

## 2. Capability parity

The status column covers NETTRADES today: **have** (on `main`), **partly**, **planned** (an issue exists) or **new** (an issue is opened with this page; numbers in §7). "Tier" is where the capability runs: N = NODE, C = Coordinator, H = HUB.

### 2.1 What the hosted assistants offer

| Capability | Hosted assistants (late 2026) | NETTRADES approach | Tier | Status |
|---|---|---|---|---|
| Chat with reasoning, long context | Yes; up to 1M tokens | Open-weight models on llama.cpp and data-centre engines; context limited by the model and VRAM; admission by VRAM (#102) | N, C | partly |
| Model choice | Yes, also automatic | Model catalogue with model identity (ADR-045). The administrator [decides which model answers](model-rules.md) in the admin console or the Launcher: one for everything, a list, or any; for everyone or per workspace (#437, #445). Automatic: the model `auto` lets the [AI Router](ai-router.md) choose from the administrator's list (#435) | N, C | partly: the NODE doesn't follow the rule yet |
| Files and documents in chat | Yes | PDF, Word, Excel, PowerPoint and OpenDocument files go with a question in the web chat ([Reading documents](documents.md)). Files are kept in the [file store](files.md). On a NODE alone the same files go with a question to a model there (#296, pictures #933). Next: answers from the files of a project, with citations (#281) | C | partly |
| **Projects** with shared files and instructions | Yes | Workspaces (#29) plus [projects](projects.md) inside them: files, instructions, members, chats, in the web chat under **📁 Projects** (#281). Next: the Launcher's own chat, agents in a project. Not the old Odoo `nettrades.project`, which becomes an *engagement* (ADR-043 decision 10) | C | partly |
| **Knowledge base and search** over the organisation's documents (RAG) | Yes, through connectors and projects | The documents of a workspace are found [by their words and by what they mean](documents.md#finding-passages), with an engine of the Coordinator's own. Next: answers with citations in the chat, documents from connected systems | C | partly |
| **Memory** across conversations | Yes; summaries and import | [Per-person memory](memory.md), visible and editable, off by default per workspace, never shared across workspaces, export and import (including from other assistants). The Coordinator has it; a NODE by itself doesn't yet | C, N | partly |
| **Web search and deep research** | Yes | [A chat of its own](../user/web-search.md) searches the web through a service that the administrator connects, such as a SearXNG of their own, and shows its sources. Nothing of the organisation is in it. Off until it is allowed (#283). Next: searching beside internal data with checks, copies of chosen sites inside, a deep-research agent that plans, reads, cites and reports | C | partly |
| **Code execution and data analysis** | Yes | A sandboxed runner (gVisor, no network by default, CPU, memory and time limits) for Python and charts over the user's files | C, N | new |
| **Canvas / artifacts** (documents, apps, diagrams) | Yes | Live documents and small apps rendered in a sandboxed frame, versioned, shareable within the workspace | C | new |
| **Voice**: speech to text, talking back, live conversation | Yes | Speech to text exists (the `asr` service); add text to speech and a live voice mode, all local | C, N | partly |
| **Vision**: images in, screenshots, documents | Yes | `vision_agent.py`; multimodal open-weight models on the NODE | N, C | partly |
| **Image generation and editing** | Yes | Open image models on local GPUs as a provider type; content credentials on outputs | C | new |
| **Video generation** | Yes (some) | Later, through the marketplace's batch capacity (#207) | C, H | new (later) |
| **Custom assistants, skills, plugins** | Yes | Agent Studio (ADR-042): instructions, tools, knowledge and a model per assistant; shared in the workspace; skills as versioned packages. [Instructions, starter questions, a model, documents, versions and sharing](agent-studio.md) are there, on the screen and over the API; tools and skills aren't yet | C | partly |
| **Connectors and MCP** | Yes | Connector Gateway (#267) and MCP: the Coordinator is an [MCP server](mcp-server.md) (#31); as MCP host it is to come (ADR-044) | C | partly |
| **Agent mode**: browser and computer use | Yes | A browser agent in a sandboxed browser container; computer use on a person's own computer only through the Launcher, with each action shown and approvable | C, N | new |
| **Desktop agent on local files** | Yes | The Launcher and the NODE: work on folders the person chooses, with a dry-run and undo | N | new |
| **Workflows built without code** | Some | [Steps in a picture](workflows.md): ask a model, look in documents, ask a connected system, decide, do something for each entry. Runs in the background with the rights of the person who begins it, and changes nothing yet | C | partly |
| **Scheduled and background tasks** | Yes | The job scheduler (#273) runs assistants on a schedule; results go to notifications (#266) | C | planned |
| **Meeting notes** (transcribe, summarise, action items) | Yes (some) | Local speech to text, plus summaries and action items, with consent shown to every participant | C, N | new |
| **Coding agents** | Yes | OpenAI-, Anthropic- and Responses-compatible endpoints, so existing coding tools work with local models (`use-case-api-keys.md`, ADR-044) | N, C | partly |
| **API for developers** | Yes | Application keys, quotas and the compatible endpoints (ADR-044, ADR-045) | N, C | partly |
| Team admin: SSO, roles, audit, retention, data controls | Yes (business plans) | Keycloak with the customer's IdP brokered (#261), roles and workspaces (#29), audit (#275), retention (#277) | C | partly |
| **Mobile apps** | Yes | A progressive web app first, then native apps, all reaching the Coordinator through its public address or VPN | C | new |
| Sharing chats and results | Yes | Within the workspace, by link with the workspace's access rules; outside only by an export the data class allows | C | new |

### 2.2 What only NETTRADES offers

| Capability | Why it matters | Status |
|---|---|---|
| Works fully offline, on hardware you own | No data leaves; no outage or price change from a vendor | have (NODE) |
| Data classes that decide where work may run (ADR-037) | One rule for people, agents and the marketplace | partly: NODEs and data-centre engines (#250) |
| An AI router over all of the organisation's engines | The quickest engine that may serve a request, and the next one when it fails ([AI Router](ai-router.md)) | have (C, #435) |
| Pooling hardware: NODEs, RPC clusters, data-centre engines | A big model across several ordinary computers ([RPC clusters](rpc-clusters.md)) | partly: the AI Router uses RPC clusters and data-centre engines; single NODEs as its engines are next |
| **GPU marketplace**: buy capacity, sell spare capacity safely | Lower cost; idle GPUs earn money; strict isolation (gVisor, data residency) | planned (#201–#212) |
| **Ask Someone**: an expert in the organisation, or a paid outside expert | Human judgement where AI isn't enough | partly: experts in the organisation ([expert review](expert-review.md)); outside experts are planned (HUB) |
| **The expert loop**: reviews become training data, evaluated fine-tunes | The organisation's own models improve on its own work | partly: reviews (#238); training is planned (#239) |
| Connected business systems with transaction control | Agents act safely in ERP and CRM | partly: they read and propose (#267, #268); changes come with #293 |
| Organisation-owned API keys replacing paid API keys | Existing tools, local cost (`use-case-api-keys.md`) | partly |
| **Agent marketplace**: buy, sell and share agents that run on the buyer's own NETTRADES | Good agents spread without any data leaving; works without a connection | planned (#430, after #288) |
| Federation between sites and organisations (ADR-040) | Share capacity and models without sharing data | planned |
| A path to an Autonomous Enterprise Platform (§5) | From answering questions to running processes, under policy | new |

## 3. Use cases

Each use case names the people involved, what they do, and what the platform needs to support it. Requirements refer to §2 and §7.

### 3.1 People and small offices

- **UC-1: Private assistant on a laptop.** A person installs the NODE. They chat, attach a PDF, ask by voice and get an answer read aloud, all offline. *Needs:* chat, files, voice in and out, a model picked by the hardware (have/partly).
- **UC-1a: Installed as easily as LM Studio.** The same person downloads one signed installer and opens it. The NODE checks the hardware, recommends the best model that fits, and downloads it with one click; they are chatting within minutes. They see only Chat, Models, Local server and Settings until they choose Advanced. A developer does the same headless with `nettrades get` and `nettrades chat`. There is no account, no Docker and no terminal. *Needs:* first-run welcome, Simple and Advanced modes, model search with a fit estimate, a CLI and headless service, automatic runtime selection (#296).
- **UC-2: Personal knowledge.** The same person points the NODE at a folder of notes. They ask questions and get answers with citations, and the index stays on the laptop. *Needs:* local RAG on the NODE.
- **UC-3: Memory that the person controls.** The assistant remembers their preferences and projects. The person sees each memory, edits it, turns memory off, and imports their memory from another assistant. *Needs:* memory.
- **UC-4: A small office.** Eight people share one Coordinator on a desktop that is also a NODE. They have projects with shared files, and a meeting is transcribed and summarised. *Needs:* projects, the small profile (R10), meeting notes.
- **UC-5: Replacing a paid API key.** A developer points their coding tool at the NODE's compatible endpoint with a NETTRADES key. *Needs:* compatible endpoints, application keys (partly).

### 3.2 Organisations

- **UC-6: Company knowledge with permissions.** Documents from the file store and from connected systems are indexed. Each answer shows only what the person may read, with citations. *Needs:* RAG with per-document access, connectors.
- **UC-7: Custom assistants.** A team builds a "contract reviewer" in Agent Studio: instructions, a knowledge set, tools and a model. They share it in the workspace and see how it is used. *Needs:* Agent Studio.
- **UC-8: Deep research.** An analyst asks for a report. The research agent searches the allowed sources, reads them, cites each one and produces a document; the analyst edits it as a live document. *Needs:* search gateway, deep research, artifacts.
- **UC-9: Data analysis.** A person uploads a spreadsheet. The assistant runs code in a sandbox, makes charts and explains them. *Needs:* code execution.
- **UC-10: Scheduled work.** Every Monday an assistant summarises last week's tickets from the connected system and posts the summary. *Needs:* scheduler (#273), connectors, notifications.
- **UC-11: Ask an expert inside the organisation.** An AI answer about a regulation is marked "needs review". A qualified colleague reviews and corrects it; the corrected answer goes into the knowledge base and the training set. *Needs:* expert loop stage A (#238).
- **UC-12: The organisation's own model improves.** Monthly, the reviewed answers train a LoRA adapter. It passes the evaluation gate and is rolled out to one workspace first. *Needs:* expert loop B–C (#239).
- **UC-12a: Only the organisation's own model.** The administrator lets the model trained on the organisation's own data answer everything, so that answers stay consistent. An old application still asks for another model by name; the organisation's model answers it, and the record shows both names. When a new version is ready, the administrator tries it in one workspace, then switches everyone, and can switch back. *Needs:* [the rule for the models](model-rules.md) (have), a trained model (#239).
- **UC-13: Acting in business systems.** "Create the quote in the ERP for customer X." The agent drafts it, shows the change, asks for approval, writes it with an idempotency key, and can undo it. *Needs:* Connector Gateway with transaction control (#267, #268), approvals.
- **UC-14: Several sites.** Two sites peer their Coordinators, sharing models and spare capacity, while data stays at each site. *Needs:* federation (ADR-040).

### 3.3 The GPU marketplace (HUB)

- **UC-15: Selling spare capacity.** An organisation offers its idle GPUs at night. Only dedicated Linux servers with NVIDIA GPUs run buyers' work, inside NETTRADES' gVisor containers, never on computers people use (#201, #205–#207).
- **UC-16: Buying capacity for a large job.** A team needs to fine-tune a model larger than its own GPUs can handle. It buys capacity in the jurisdictions it allows, on certified sites if the work is confidential (#203, #212). The data is encrypted in transit and at rest, and deleted afterwards with a record.
- **UC-17: Burst for interactive use.** At peak hours, chat for one workspace overflows to rented capacity, but only for data classes that allow it. *Needs:* placement policy (ADR-045), the buyer side of the marketplace.

### 3.4 Ask Someone: the expert marketplace (HUB)

- **UC-18: A paid outside expert.** Nobody in the organisation can answer. The person asks the marketplace: an expert with the right verified skills accepts, sees only the shared excerpt, answers, and is paid from escrow. *Needs:* HUB expert profiles, verification, matching, escrow and payments, ratings, disputes.
- **UC-19: An expert earns.** A professional lists their skills, sets prices and availability, answers requests and builds a reputation. With consent, their answers can train shared models. *Needs:* expert onboarding (the onboarding decision in #278), reputation, payouts.
- **UC-20: An agent asks a person.** An autonomous process reaches a decision above its authority and asks a named person or the marketplace. It waits, or carries on with a safe default, as its policy says. *Needs:* the Ask Someone API for agents.

### 3.5 Toward the Autonomous Enterprise Platform

- **UC-21: Supervised process.** "When an invoice arrives, match it to the order, check it, and prepare payment." The agent does every step and a person approves the payment. After 1,000 approved runs with no corrections, the organisation raises the approval limit. *Needs:* process definitions, approvals, limits that change with evidence, audit.
- **UC-22: Goals, not tasks.** "Keep stock of item X between 100 and 200." The agent watches the connected systems, orders within budget and reports. *Needs:* goals, budgets, event triggers, a kill switch.
- **UC-23: Simulation first.** A new pricing policy runs against last quarter's data in a sandbox before it is switched on. *Needs:* simulation over a copy of the data.
- **UC-24: Agents across organisations.** A buyer's agent and a supplier's agent agree delivery dates through signed, logged messages, within limits each side sets. *Needs:* agent-to-agent protocol with identity, federation.

### 3.6 The agent marketplace (HUB)

The design is in [Agent standards and marketplace](agent-standards-and-marketplace.md).

- **UC-25: Buying an agent.** An administrator finds an agent that checks invoices, reads what it asks for and how it did in its tests, and buys it. It is installed in one workspace, runs on the organisation's own models, and asks before it acts. Nothing about its use goes to the HUB or the seller. *Needs:* Agent Studio (#288), the autonomy kernel (#293), the sandbox (#284), the HUB (#430).
- **UC-26: Selling an agent.** Somebody who built a good agent publishes it. They see every file that leaves; knowledge, memory and passwords are never part of it. NETTRADES checks each version before it is listed, and a licensed provider pays the seller. *Needs:* the signed package (#288), review and payments on the HUB (#430).
- **UC-27: Without a connection.** An organisation in 100% Sovereign AI 🔴 brings the agent, its licence and its updates as files. *Needs:* signatures and licences that can be checked offline.

## 4. Principles that apply to every capability

1. **Local first.** Every feature works on the NODE alone, or on one Coordinator, before it uses anything outside.
2. **Visible and adjustable.** Every behaviour is visible and can be adjusted by the person or the administrator (the adjustable-settings rule).
3. **Security and privacy before features.** A feature ships only when the technology can protect the data it touches. There is no weaker fallback to save cost.
4. **Data classes everywhere.** Search, memory, connectors, the marketplace and agents all obey ADR-037.
5. **Humans in charge.** An agent acts only within its authority. Above that, it asks; and everything it does is recorded and can be undone where the system allows.
6. **Easy to upgrade and enhance.** New capabilities are added as providers, tools, skills or agents behind stable interfaces, with no forks.

## 5. The Autonomous Enterprise Platform: how it evolves

Autonomy grows in levels. An organisation chooses a level per process, never globally.

| Level | What the platform does | What is needed first |
|---|---|---|
| **L0 Assist** | Answers questions, drafts | Chat, knowledge, files (§2) |
| **L1 Act on request** | Does a task when asked, shows the change, needs approval | Connector Gateway with transactions, approvals, undo |
| **L2 Delegated tasks** | Runs scheduled or triggered tasks within limits | Scheduler, event triggers, budgets, notifications |
| **L3 Supervised processes** | Runs whole processes; people approve exceptions and above limits | Process definitions, policy engine, limits that rise with evidence, audit |
| **L4 Goal-driven** | Pursues goals, plans and adapts within policy | Goals, simulation, evaluation of outcomes, kill switch |
| **L5 Self-improving enterprise** | Proposes process changes, tests them in simulation, rolls them out under review | All of the above, plus the expert loop applied to processes |

**The foundations every level needs (the "autonomy kernel", ADR-049):**

- **Agent identity.** Each agent is a service principal (#29, ADR-044) with its own roles and limits, never a person's credentials.
- **Policy engine.** Declarative rules (who, what, how much, when, which data class), checked before every action and versioned.
- **Approvals and limits.** Approval chains, money and quantity limits, and time windows. The limits rise only with recorded evidence.
- **Events.** An event bus from connectors and the platform. Agents subscribe to events; they don't poll.
  - **Transport, Coordinator:** the PostgreSQL outbox (ADR-029), written in the same transaction as the change; `LISTEN/NOTIFY` to wake listeners; Valkey Streams (already in the stack) where a durable queue with consumer groups is needed.
  - **No Kafka on the Coordinator.** One organisation's event volume doesn't need it, and a Kafka cluster (three brokers for HA, gigabytes of memory) would undo the small-office profile (R10) and complicate upgrades.
  - **The HUB** may later need a dedicated event platform, for marketplace metering and events from many organisations. NATS JetStream or a Kafka-compatible broker is chosen then, by measured load.
  - **The interface is fixed now:** one event envelope (CloudEvents), written through the outbox, so the transport can change without changing producers or consumers.
- **Budgets.** Compute, money and API spend per agent, per process and per workspace (ADR-045 quotas).
- **Explainability and audit.** Why each action was taken (inputs, policy, model and version), in the hash-chained audit (ADR-038).
- **Kill switch and safe stop.** A per-agent and global stop that halts new actions and finishes or compensates the ones in flight (ADR-029 compensation).
- **Simulation.** Run a process against a copy of the data before it acts on real systems.
- **Evaluation.** Each process has outcome metrics. A change to an agent, model or policy must not make them worse (the evaluation gate of ADR-039, applied to processes).

## 6. Looking further ahead

These are possible enhancements in later years. Each is weighed against the principles in §4 before it is planned.

- **Smaller, better local models.** Distillation from reviewed answers; speculative decoding; models chosen per task (router models); on-device models for phones.
- **Confidential computing.** GPU trusted execution, so marketplace buyers can run confidential work on rented GPUs with attestation (#208).
- **Federated learning.** Organisations improve a shared model without sharing data, with consent and differential privacy.
- **Verifiable compute.** Proof of which model and which weights produced an answer (model identity, ADR-045, signed).
- **Process templates on the agent marketplace.** Once whole processes run under policy (§5, L3), organisations can also share and sell those, reviewed and signed like agents (§3.6).
- **Robotics and the physical world.** The existing ROS 2 and IoT tools (`ros2_tools.py`, `iot_tools.py`) grow into supervised control of machines, with the same policy and kill switch.
- **Real-time multimodal.** Live voice and video conversation with local models, and screen understanding.
- **Energy and carbon.** Scheduling batch work when power is cheap or clean, shown in the dashboard.
- **Regulatory automation.** Evidence for AI Act, ISO 27001 and similar frameworks collected from the audit as a by-product.
- **Digital twin of the organisation.** The simulation of §5, grown into a model of processes, used to test changes safely.
- **Inter-company agent networks.** UC-24 at scale: suppliers, customers and partners negotiate through signed agent messages.

## 7. Issues opened with this page

| Issue | Epic |
|---|---|
| #281 | Projects and a knowledge base (RAG) with per-document access, offline |
| #282 | Memory the person controls |
| #283 | Search gateway and deep research with citations |
| #284 | Code execution and data analysis in a gVisor sandbox |
| #285 | Artifacts, live documents and small apps |
| #286 | Text to speech, live voice and meeting notes |
| #287 | Image generation and editing (video later) |
| #288 | Agent Studio: custom assistants and skills (ADR-042) |
| #289 | Browser agent and computer use |
| #290 | Progressive web app and sharing |
| #291 | HUB: Ask Someone expert marketplace |
| #292 | HUB: GPU marketplace buyer side |
| #293 | Autonomy kernel (L1–L2) |
| #296 | NODE as easy to install, set up and use as LM Studio |
| #430 | HUB: agent marketplace |

Each epic starts with its own design note and acceptance criteria before code. The order follows ADR-039:
1. The NODE's ease of use (#296), then the Coordinator's core path (identity, providers, Connector Gateway, scheduler, file store).
2. The assistant features: #281, #282, #284, #286 first, because the others build on them.
3. The autonomy kernel (#293).
4. The HUB marketplaces (#291, #292, #430).
