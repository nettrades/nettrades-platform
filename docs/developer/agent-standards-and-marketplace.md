# Standards for AI agents, and a marketplace for agents on the HUB

Research and design for [#430](https://github.com/nettrades/nettrades-platform/issues/430), 25 December 2026. **Status: accepted as ADR-051** in [`DECISIONS.md`](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md#adr-051), which counts where the two differ. Nothing on the HUB is built before its milestone (roadmap M6).

An **agent** here is an assistant of Agent Studio (ADR-042): instructions, a model, tools, knowledge and skills, defined without code.

## Summary: what this proposes

1. **An agent is sold as a package of text and scripts, never as a program or a container image.** The package follows two open formats, Agent Plugins and Agent Skills, so nobody is tied to NETTRADES. NETTRADES adds what those formats leave out: permissions, tests, a signature and a licence.
2. **The buyer runs it, on the buyer's own NETTRADES** and with the buyer's own models. The HUB lists, sells and delivers packages. It never runs an agent, and neither the HUB nor the seller sees what an agent is used for.
3. **It works in 🔴 100% Sovereign AI.** An administrator downloads the package, or brings it as a file. Installing it, running it and checking its licence need no connection.
4. **Nothing runs without three approvals:** the seller's signature, a second signature by NETTRADES after a review, and the buyer's administrator, who sees in plain words what the agent may do.
5. **The agent stays inside the buyer's rules:** it has its own identity, limits and budget (ADR-049), its scripts run only in the NETTRADES gVisor sandbox (#284), and it can't widen the operational mode or a data class.
6. **NETTRADES never holds the money** (ADR-037). A licensed payment provider takes payments, pays sellers and checks who they are.
7. **Most of it is useful before the HUB exists.** If Agent Studio (#288) uses this package from its first version, an organisation can share agents between its own Coordinators, and with a partner, as signed files.

## 1. The use cases

| Who | What they do |
|---|---|
| **An administrator** looks for an agent that checks invoices | Reads what it does, what it needs and how it did in its tests, buys it, and installs it in one workspace. It starts by asking before every action |
| **A colleague** uses it | Opens it like any other assistant. The answers come from the organisation's own models |
| **Somebody who built a good agent** in Agent Studio | Presses "Publish". The screen lists every file that will leave. Knowledge, memory, chats and passwords are never part of it |
| **An organisation without internet access** | Brings the package, its licence and later its updates as files |
| **A seller finds a mistake** | Publishes a new version. A buyer sees what changed, and goes back to the old one with one press if needed |

## 2. Which standards to use

The field moved fast in 2026. Three foundations of the work are now stable: tools (MCP), skills (Agent Skills) and packages (Agent Plugins). Listing, identity and tracing are still moving.

### 2.1 Use now

| For | Standard | What it gives, and its state in December 2026 | In NETTRADES |
|---|---|---|---|
| Tools | [Model Context Protocol, 2026-07-28](https://blog.modelcontextprotocol.io/posts/2026-07-28/) | Requests carry no session, so any server can answer them. The issuer of a sign-in must be checked. Older parts stay for at least twelve months | The Coordinator as MCP server (#31) and the tools of agents (ADR-044) |
| Skills | [Agent Skills](https://agentskills.io/specification) | A folder with `SKILL.md`: a name, a description, instructions, and optional scripts and references. [Given to the Agentic AI Foundation in October 2026](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation); more than 70 platforms use it. It has no versions, signatures or hashes | The skill format of Agent Studio, both ways: import and export |
| Packages | [Agent Plugins 1.1](https://agent-plugins.org/specification) | A folder with `plugin.json`, `skills/` and `mcp.json`, with room for each vendor's own folder. Maintained by people from Amazon, Cursor, Microsoft, OpenAI and Vercel. It leaves permissions, trust, sandboxes, registries and marketplaces to the product | The package that is shared and sold (section 4) |
| Risks | OWASP [Top 10 for Agentic Applications](https://genai.owasp.org/2025-12-09/owasp-top-10-for-agentic-applications-the-benchmark-for-agentic-security-in-the-age-of-autonomous-ai/) and [Agentic Skills Top 10](https://owasp.org/www-project-agentic-skills-top-10/) | What can go wrong with agents and with shared skills, and what to do | The checklist for the review (section 7) |
| Contents | CycloneDX or SPDX | A machine-readable list of what is inside. Entries for agents and skills are [still being written](https://aos.owasp.org/spec/inspect/extend_cyclonedx/) | One file in the package, for the scripts and what they use |

### 2.2 Prepare, behind one module each

| For | Standard | State | In NETTRADES |
|---|---|---|---|
| A list of agents | [AI Catalog](https://github.com/Agent-Card/ai-catalog) | 0.9, a release candidate. One JSON list for skills, plugins, MCP servers and agents. Each entry can hold a hash and signed statements from several parties. MCP and A2A will vote on using it | The format of the HUB's catalogue and of a package's signed entry. The statements of the seller and of NETTRADES fit without a format of our own |
| Searching many lists | [Agentic Resource Discovery](https://raw.githubusercontent.com/ards-project/ard-spec/main/spec/ard.md) | 1.0 of 17 December 2026; adds a search interface to AI Catalog | Later, so other catalogues can find what the HUB lists |
| Agents that talk to agents | [A2A 1.0](https://a2a-protocol.org/latest/specification/) | Stable, at the Linux Foundation. An agent describes itself in a card that can be signed; its inner workings stay hidden | Later: an agent of another organisation, only where the operational mode and the data class allow it |
| Moving a whole definition | [Open Agent Specification](https://arxiv.org/abs/2510.04173) | A portable description of agents and flows, with an [adapter for LangGraph](https://docs.langchain.com/oss/python/integrations/providers/open_agent_spec) | An import and export format, if customers ask for it |

### 2.3 Watch

- **The identity of agents:** drafts at the IETF ([one](https://www.ietf.org/archive/id/draft-klrc-aiagent-auth-02.html), [another](https://datatracker.ietf.org/doc/html/draft-rosenberg-oauth-aauth-02)) and an [initiative at NIST](https://www.nist.gov/caisi/ai-agent-standards-initiative). NETTRADES gives each agent an identity of its own (ADR-034, ADR-049), and can take up a standard once there is one.
- **Tracing:** the [OpenTelemetry names for agents](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/invoke-agent.md) are still marked "Development".
- **Certificates:** [AIUC-1](https://www.aiuc-1.com/) certifies agents after an audit and thousands of test conversations, for one year, and changes every quarter. A listing could show such a certificate. We found no open licence for the text of the standard, so NETTRADES doesn't build on it.
- **Agents that pay by themselves** ([comparison](https://www.fireblocks.com/blog/agentic-payment-protocols-compared)): not needed. Here, people buy.

## 3. What marketplaces do today

| Marketplace | Where the agent runs | Review | Money |
|---|---|---|---|
| [AWS Marketplace](https://docs.aws.amazon.com/marketplace/latest/userguide/ai-agents-tools.html) | As a service of the seller, or as a container in the buyer's own cloud account | Every container version is scanned | Contract, usage, monthly, free |
| [Salesforce AgentExchange](https://developer.salesforce.com/docs/platform/isvforce/guide/appexchange-checkout-rev-share.html) | In Salesforce | Security review | 15 % to Salesforce |
| [Microsoft](https://learn.microsoft.com/en-us/legal/marketplace/certification-policies) | In Microsoft 365 | Published certification rules | [The seller's software checks the licence](https://techcommunity.microsoft.com/t5/marketplace-blog/integrate-marketplace-commerce-signals-to-enforce-entitlements/ba-p/4512083) |
| [MCP Registry](https://modelcontextprotocol.io/registry/about.md) | Anywhere; it only lists where to find a server | Checks who owns a name, not what the code does | None |
| [AgentSystems](https://github.com/agentsystems/agentsystems) (open source, not yet a stable release) | On the user's own computers, in containers | None, and its page says so | None |

**The gap.** We found no marketplace that sells agents which run entirely on the buyer's own computers, without a connection, with a review and with licences that can be checked offline. NETTRADES already has the hard part: the models, the engine and the rules are on the buyer's side.

## 4. The package

A valid Agent Plugin, with one folder for what NETTRADES adds. Another product can use the skills in it and ignore that folder.

```text
invoice-checker/
├── plugin.json               name, version, author, licence, links
├── skills/
│   └── check-invoice/
│       ├── SKILL.md          instructions for one task
│       ├── references/       text it may read
│       └── scripts/          run only in the sandbox
├── mcp.json                  tools it can use over HTTP (optional)
├── LICENSE
└── ai.nettrades/
    ├── assistant.json        the definition (ADR-042): instructions, starter
    │                         questions, what the model must be able to do
    ├── permissions.json      what it asks for (section 4.1)
    ├── tests/                questions, and what a good answer holds
    └── contents.cdx.json     what the scripts use
```

**What a package can't hold:** programs, container images, hooks (commands the product would run by itself), MCP servers that start as a program, passwords or keys, and knowledge of the organisation that built it. A package with one of these is refused, at publishing and again at installation. This is the rule of the GPU marketplace (#207) applied to agents: only containers that NETTRADES builds and signs run.

### 4.1 What it asks for

`permissions.json` is written for a person first. The administrator sees it as sentences, for example:

> **Invoice checker** wants to: read invoices in your accounting system; run its own scripts, without network access; work with data up to the class "organisation".
> It does not: change anything, send anything outside, or remember conversations.

- **Tools by what they do, not by product:** "read invoices". The administrator connects that to the organisation's own system through the Connector Gateway (#267). The package never names an address or an account.
- **Data classes** (ADR-037), **network** (none unless named) and **what the model must be able to do** (for example "calls tools, 32,000 tokens").
- **A package gets no more than it lists,** and what it lists must match what is inside. A script that opens a connection which isn't listed fails the review, and has no network in the sandbox anyway.

### 4.2 The signature

- The package has a SHA-256 hash. A signed entry (section 2.2) holds that hash, the version, the seller's statement and NETTRADES's statement: who checked it, when, and against which list.
- **Two signatures:** the seller's says "this is mine and unchanged"; the one of NETTRADES says "checked", not "made by us".
- The keys of NETTRADES come with every release, as for the Linux updates (`launcher/update-signature.js`), so checking needs no connection.
- **An organisation's own agents** are signed with the organisation's own key and need no second signature. They appear only in its own catalogue.

## 5. From the seller to the buyer

1. **Publish.** Agent Studio builds the package, shows every file in it and runs its tests. An administrator of the seller's organisation approves it, and it is signed.
2. **Automatic checks:** the format, passwords and keys, invisible characters, known weaknesses in what the scripts use, the permissions against the contents, and the licence. Then the tests run in the NETTRADES sandbox with common open-weight models, together with a set of questions that try to mislead the agent.
3. **Review by a person** when the agent can change something, may use the network, or may work with confidential data. Every new version goes through steps 2 and 3 again.
4. **List.** The listing names the seller, what the agent is for and not for, what it asks for, the tested models with their results, the price, and until when the seller will fix mistakes.
5. **Buy.** The administrator buys through the payment provider and gets the package and a licence file.
6. **Install.** The Coordinator checks both signatures, the withdrawal list and the licence. The administrator reads the permissions, connects the tools, chooses the workspace, the budget and the level of autonomy, and runs the tests on the organisation's own model. A new agent asks before it acts (level L1, ADR-049).
7. **Use.** Every run is in the organisation's own audit log, with the version of the package.
8. **Update.** Nothing updates by itself unless the administrator allows it, and an update that asks for more always waits for a new approval. Going back is one press.
9. **Withdraw.** NETTRADES publishes a signed list of withdrawn versions, packages and seller keys. A Coordinator with a connection reads it every day; one without gets it with its updates. A version withdrawn for safety stops, and the administrator is told why. A package that is only no longer sold keeps working for those who have it.

**On a NODE without a Coordinator** the same file works, with local models. Until the NODE has its own sandbox, it takes only packages without scripts.

## 6. Buying, selling and the law

### 6.1 Prices and licences

- **To begin with:** free, one payment, or a subscription, for the whole organisation or a number of people. Prices by usage come later, if at all, because they need a report to the HUB. The administrator would see that report before it is sent, and it would hold only a count.
- **The licence is a signed file:** the package, the versions, the organisation, the number of people, and the dates. The Coordinator checks it by itself, [as GitLab does for installations without a connection](https://docs.gitlab.com/administration/gitlab_duo_self_hosted/offline_deployment/).
- **When it ends,** the administrator is told in good time, and after a period of grace the agent takes no new work. The organisation's data, results and audit log stay as they are.
- **The administrator can read everything in a package.** An organisation must be able to see what works on its data. Sellers are protected by the licence, not by hiding the text.

### 6.2 What each side learns

| | Learns | Never learns |
|---|---|---|
| **The HUB** | Which organisation has which package and version, and the payment's reference | Questions, answers, files, names of users, how often it is used |
| **The seller** | The number of sales, and what an invoice needs | Anything about the use, unless the buyer writes to them |
| **The buyer** | Who the seller is, what is inside, the results of the review | |

### 6.3 Sellers

A seller is a person or company whose identity the payment provider has checked, who accepts the terms and the [ethical statement](https://github.com/nettrades/nettrades-platform/blob/main/ETHICAL-STATEMENT.md), and names a contact for support and one for security reports. Ratings come only from organisations that have the package. An agent can be offered together with help from the expert who built it, through Ask Someone (#291).

### 6.4 The law (not legal advice)

These points need a lawyer before the first sale. They already shape the design:

- **EU AI Act.** A business that supplies somebody else's AI system in the EU is a [distributor](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-3), and a marketplace most likely is one; the law doesn't mention marketplaces. For high-risk systems a distributor must [check the papers and act on risks](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-24), and whoever puts their own name on one, or changes its purpose, [becomes its provider](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-25). Those duties [start on 2 December 2027](https://www.europarl.europa.eu/legislative-train/package-digital-package/file-digital-omnibus-on-ai) for most uses. So: every listing names its seller and its purpose, and high-risk purposes are not accepted at the start.
- **Product liability.** For products sold after 9 December 2026 the EU rules [cover software](https://www.gibsondunn.com/eu-product-liability-directive-responding-to-software-ai-and-complex-supply-chains). A platform can be liable when a buyer could think that the platform itself is the seller, or when it doesn't name the seller in time. So the seller is always visible, and NETTRADES's signature says "checked".
- **Cyber Resilience Act.** Makers of software must report weaknesses that are being used [since 11 September 2026](https://commission.europa.eu/news-and-media/news/safer-and-more-secure-digital-products-2026-09-11_en); most other duties start on 11 December 2027. So a listing has a security contact and an end date for fixes.

## 7. The published risks, and the rule for each

The ten risks are those of the OWASP Agentic Skills Top 10.

| Risk | Rule here |
|---|---|
| Malicious skills | Two signatures, a review, and only text and scripts |
| A compromised supply chain | One hash over everything, the list of contents, checked again at installation |
| Too many rights | Permissions listed, matched with the contents, approved by the administrator, limited again by policy (ADR-049) |
| Misleading descriptions | The review compares the listing with what the package does |
| Outside instructions | Text a tool brings back is treated as data. An agent that can change something asks first |
| Weak isolation | Scripts only in the gVisor sandbox, without network unless approved |
| Updates that change the agent | Every version is pinned, checked and approved; more rights always ask again |
| Poor scanning | Automatic checks, tests that try to mislead the agent, and a person for the higher rights |
| No governance | One catalogue per organisation, with an owner for each agent, an audit log and a stop button (ADR-049) |
| Reuse on other platforms | The permissions are part of the package; NETTRADES refuses a package without them |

## 8. What exists, and what comes first

| Piece | Today | Needed |
|---|---|---|
| Agents | Written in code (`src/core/agents/`); [assistants without tools](agent-studio.md), with versions and sharing | Tools, skills and tests: Agent Studio (#288, ADR-042) |
| Identity, limits, approvals, budgets, stop button | Not built | The autonomy kernel (#293, ADR-049) |
| A sandbox for scripts | Not built | #284 |
| Tools by what they do | The Connector Gateway (#267), for reading | Writing, with the autonomy kernel (#293), and MCP (#31) |
| Checking signatures without a connection | Built for Linux updates of the Launcher | The same for packages |
| The operational mode | Enforced on every request (#185) | Nothing: a package can't change it |
| The HUB: accounts, catalogue, payments | Not built | Roadmap M6, with the expert (#291) and GPU (#292) marketplaces |

### Phases

1. **With Agent Studio (#288), no HUB needed:** the package format, export and import as a signed file, and the organisation's own catalogue. Agent Skills from elsewhere can be imported; they go through the same checks and approval.
2. **A catalogue from NETTRADES, no accounts needed:** packages that NETTRADES builds and signs, among them today's agents once they are definitions. It comes with each release, and as a file.
3. **On the HUB (M6), free packages from other publishers:** identity checks, review, second signature, withdrawal list, ratings.
4. **On the HUB, paid packages:** the payment provider, licence files, refunds, payouts and tax.
5. **Later, if wanted:** prices by usage, and agents of other organisations over A2A.

### How we will know it works

- A package bought on one computer is installed on another that has never had a connection, and runs there on a local model.
- A package with a changed byte, a missing signature, a hidden permission, a program, or a withdrawn version is refused, and the screen says why.
- An update that asks for more waits for the administrator.
- During installation and use in 🔴 100% Sovereign AI, nothing leaves the network (measured, not assumed).
- An exported agent holds no knowledge, memory, chat or password of the organisation that built it.
- A skill made for another product works after import, and an exported one passes `skills-ref validate`.

## 9. What was decided

1. **ADR-042 (Agent Studio) and ADR-049 (autonomy kernel)** are accepted. Both are built first.
2. **Everything in a package is readable** for the buyer's administrator.
3. **The publisher is the seller.** NETTRADES is the seller only of packages it publishes itself.
4. **The United Kingdom and the European Economic Area come first,** with agents of other publishers that only read and propose. ADR-051 lists the uses that aren't accepted.

Still open: the share that NETTRADES takes. A lawyer and a tax adviser confirm contracts and VAT before the first paid package.

## Sources

Read in December 2026. Specifications and official pages first, then others.

- MCP: [2026-07-28](https://blog.modelcontextprotocol.io/posts/2026-07-28/), [what changes](https://aaif.io/blog/mcp-2026-07-28-whats-changing-and-how-to-migrate), [registry](https://modelcontextprotocol.io/registry/about.md), [package types](https://modelcontextprotocol.io/registry/package-types.md)
- [Agent Skills specification](https://agentskills.io/specification), [Agent Plugins specification](https://agent-plugins.org/specification), and [why plugins](https://aaif.io/blog/from-skills-and-tools-to-portable-agent-plugins)
- [A2A specification](https://a2a-protocol.org/latest/specification/), [AI Catalog](https://github.com/Agent-Card/ai-catalog), [Agentic Resource Discovery](https://raw.githubusercontent.com/ards-project/ard-spec/main/spec/ard.md)
- OWASP: [Agentic Skills Top 10](https://owasp.org/www-project-agentic-skills-top-10/), [Agentic Applications Top 10](https://genai.owasp.org/2025-12-09/owasp-top-10-for-agentic-applications-the-benchmark-for-agentic-security-in-the-age-of-autonomous-ai/), [bill of materials for agents](https://aos.owasp.org/spec/inspect/extend_cyclonedx/)
- NIST: [agent standards initiative](https://www.nist.gov/caisi/ai-agent-standards-initiative), [identity and authorisation of agents](https://csrc.nist.gov/pubs/other/2026/02/05/accelerating-the-adoption-of-software-and-ai-agent/ipd)
- EU AI Act: articles [3](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-3), [24](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-24) and [25](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-25); [AI Agents Under EU Law](https://arxiv.org/pdf/2604.04604)
- [Checking signatures without a connection](https://www.chainguard.dev/docs/open-source/sigstore/cosign/verifying-in-air-gapped-environments)
- AWS: [agents and tools](https://docs.aws.amazon.com/marketplace/latest/userguide/ai-agents-tools.html), [container listings](https://docs.aws.amazon.com/marketplace/latest/userguide/listing-container-ai-agents.html)
- [AgentSystems](https://github.com/agentsystems/agentsystems) and its [introduction](https://dev.to/agentsystems/federated-app-store-for-self-hosted-ai-agents-apache-20-19ka)
