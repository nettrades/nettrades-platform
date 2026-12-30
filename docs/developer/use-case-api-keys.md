# Use case: a NETTRADES API key instead of a Claude or ChatGPT key

**Status:** analysis, 17 December 2026. Tested against `DECISIONS.md`
(including ADR-044 and ADR-045) and the code on `main`.

**The goal.** An organisation's developers use NETTRADES the way they use
Anthropic's or OpenAI's API: in VS Code, in coding agents, in scripts and in
the apps they build. They get a NETTRADES API key, change the base URL, and
carry on. The requests run on the organisation's own spare GPU and CPU
capacity, pooled by NETTRADES AI Fabric, so the organisation pays less for
external API keys. Paid APIs remain available as an overflow, under rules
and budgets.

Each step lists:
- **Decisions:** what the ADRs say;
- **Code:** what `main` does today;
- **Gap:** what is missing, and the decision or issue that closes it.

## Step 1: a developer on their own computer, with a standalone NODE

The developer installs the NODE, downloads a coding model, and wants to use
it from VS Code.

| | |
|---|---|
| **Decisions** | ADR-032: the Inference API is OpenAI-compatible. ADR-044: application keys created in the Launcher, required on every call. ADR-044 decision 5: the same three API shapes as the big providers. |
| **Code** | The daemon serves `POST /v1/chat/completions` on 127.0.0.1 and streams tokens as they arrive. Only the Launcher's own token is accepted, so no other application can call it. It doesn't forward `/v1/responses` or `/v1/messages`, although the pinned llama.cpp (b13047) serves both. Tool calling works in the engine (`--jinja` is on by default in b13047). `/v1/models` returns names only, without context length or tool support. |
| **Gap** | Application keys on the NODE (#178). Forwarding `/v1/responses` and `/v1/messages`, and capabilities in `/v1/models`, so editors know which models can call tools (#184). |

These API formats are served by the NODE's own model. Choosing the Anthropic
or OpenAI format sends nothing to Anthropic or OpenAI, so they work in 🔴 100%
Sovereign AI too. The administrator can switch each format on or off (#184).

**After the gaps:** in VS Code, the developer adds a model provider of type
**Custom Endpoint**. They choose the API type (Chat Completions, Responses or
Anthropic Messages), paste `http://127.0.0.1:<port>/v1` and the key, and use
chat and agent mode. VS Code keeps the key in the OS keychain.

## Step 2: developers in an organisation with a Coordinator

Forty developers each want a key, without filing a ticket.

| | |
|---|---|
| **Decisions** | ADR-044: self-service keys in the Coordinator's user portal, within limits the workspace admin sets; a "Connect an editor or app" page with copy-ready settings; scopes, quotas, revocation, deprovisioning. ADR-034: people sign in through Keycloak. |
| **Code** | The [inference API](inference-api.md) serves Chat Completions (#26) and Anthropic Messages (#619). People make their own [keys](application-keys.md), with scopes, workspaces and quotas (#179, #369), and the page shows the address for each format. |
| **Gap** | OpenAI Responses (`/v1/responses`) on the Coordinator. A certificate editors trust: the organisation's CA or a public CA (ADR-044). |

## Step 3: a large model on pooled spare capacity (AI Fabric)

The model is too large for any one desktop. The Coordinator splits it across
GPU workers, or runs replicas across NODEs.

| | |
|---|---|
| **Decisions** | ADR-024: replicas first, splitting as an advanced mode. ADR-045: every pool is a provider; the developer's key names a model, and placement picks the provider. ADR-046: workers keep a memory reserve and give way to the person at the computer. |
| **Code** | The RPC cluster (`rpc_scheduler.py`) serves LangGraph's `/invoke`, not an OpenAI-compatible API. GPU workers keep a memory reserve (#176, #182). |
| **Gap** | Route the Coordinator's inference API to the RPC cluster and to NODE replicas (#26, #180). |

## Step 4: agent mode and tool calls

Coding agents in VS Code, Cline or Continue depend on tool calls and
streaming.

| | |
|---|---|
| **Decisions** | ADR-032: tool calling and JSON-schema output are part of the Inference API. ADR-045: model identity, so a conversation isn't moved to a model that can't call tools. |
| **Code** | The NODE streams. Tool calls pass through to llama.cpp unchanged. |
| **Gap** | A test suite that runs real VS Code-style requests (with tools, streaming, the three API shapes) against the NODE and the Coordinator, in CI. Third-party reports say some "OpenAI-compatible" servers reject the exact request shapes editors send, so this must be tested, not assumed. |

## Step 5: the administrator decides where work runs

Sovereignty comes first and is never traded for cost. One organisation's
data must not leave. Another may allow the marketplace, or Claude for one
task on a few computers, at peak times.

| | |
|---|---|
| **Decisions** | **The operational mode is the hard limit**, unchanged from today and set only by the administrator (ADR-045 decision 8): 🔴 **100% Sovereign AI** (all requests to local GPUs; external APIs disabled; the default for a new installation), 🟡 **Hybrid Mode** (local first; GPU marketplace when local capacity is exceeded), 🟢 **Cloud** (local GPUs → GPU marketplace → external APIs, user-selectable). "Local GPUs" means all the organisation's own computing: the GPUs and CPUs in its PCs, and the servers in its own data centre (for example H100, H200 or RTX 6000). In Cloud mode the user picks among the providers the administrator allows, by performance and price. Data classes, and the allowed jurisdictions (where data may be processed, for example "EU/EEA only", #203), narrow the mode, never widen it. Use of the organisation's data for NETTRADES model training is possible only in Cloud mode, with a separate opt-in that is off by default (decision 10). A different mode per workspace is possible, and workspace admins can only make theirs stricter. The Coordinator stores the mode, and a Coordinator that can't read it works as 100% Sovereign AI. **An enrolled NODE follows its Coordinator:** settings on the computer can only be stricter, and the Launcher shows the organisation's values greyed out, with "Set by your organisation". If a NODE loses contact with its Coordinator, its permission to send work outside lapses after 15 minutes by default; local work carries on. No preference, rule, budget, key, agent or LangGraph workflow can loosen the mode; when nothing allowed is available, the request waits or fails loudly. **Within the mode**, the administrator's preferences for cost, model quality and speed, and rules per workspace, NODE group, task and time window, choose the provider (decision 9). The admin screens show the mode first, then the rules, with a "what would happen" preview. Provider keys sit on the Coordinator per NODE group, or on chosen computers where the administrator allows it, and are used only in Cloud mode. Money budgets, and a view of what own capacity saved. With this, the Coordinator is the organisation's **one control panel** for all its AI: its own computing, the GPU marketplace and external providers. |
| **Code** | The three modes are kept by the Odoo proxy today; #185 moves the mode into the Coordinator and applies it to routing and providers. The Launcher does not show the mode yet. One external provider, with its key in an environment variable. No per-workspace mode, preferences, admin screens or savings view. |
| **Gap** | The mode in the Coordinator (#185), then applied at the single point where requests leave for a provider (ADR-043, ADR-045, #180). Enrolled NODEs follow it (#184). Then the preferences, the admin screens and budgets. |

**After the gaps**, three organisations on the same software:
- organisation A stays in **100% Sovereign AI**: its PCs and its own data
  centre's servers serve everything, nothing leaves, and at peaks requests
  queue or fail loudly;
- organisation B chooses **Cloud**, with a rule that only five computers may
  use Claude, only for code review, up to a monthly budget; everything else
  stays local;
- organisation C sets one department to **100% Sovereign AI** and another to
  **Hybrid Mode**: `shareable` work goes to the marketplace when local queues
  are long.

Each administrator sees what own capacity saved, and what paid providers
cost.

## Step 6: a key leaks

A developer commits their key to a public repository.

| | |
|---|---|
| **Decisions** | ADR-044: `ntk_` prefix so secret scanners find it; only a hash stored; scopes, quota and workspace limit the damage; revoked on its own. |
| **Code** | Not built. |
| **Gap** | #178, #179. Registering the `ntk_` prefix with GitHub secret scanning's partner programme is a later step. |

## What NETTRADES doesn't replace

- **Inline code completion in GitHub Copilot.** Third-party guides say a
  custom key in VS Code covers chat and agent mode, and inline completions
  still use Copilot's own models. Continue and similar extensions can use a
  NETTRADES model for completion (llama.cpp's `/infill`), which would be a
  further, separate decision.
- **The quality of the largest hosted models.** The organisation chooses
  which tasks run locally and which may overflow, by rule (ADR-045).

## Summary

| Step | Works today? | After the decisions and issues |
|---|---|---|
| 1 NODE key in VS Code | No: only the Launcher can call the NODE | Yes: #178, #184 |
| 2 Self-service keys on the Coordinator | Yes: keys, workspaces and quotas (#179); Chat Completions and the model list (#26) | Yes: #26, #179 |
| 3 Large model on pooled capacity | Only through `/invoke` | Yes: #26, #180 |
| 4 Agent mode | Partly: the NODE streams and passes tools | Yes, with a compatibility test suite |
| 5 Administrator decides: operational mode first, then cost, quality and speed | Partly: the three modes are set by the administrator and applied to every request (#185, #428); cost, quality and speed are not weighed yet | Yes: ADR-045 decisions 8 and 9, #185, #184, #180 |
| 6 Leaked key | No | Yes: #178, #179 |

The proposed decisions cover the whole use case. The work is in the issues
listed, plus #184 for the two extra API shapes and model capabilities.

## Sources

- VS Code, add model providers (Custom Endpoint: Chat Completions, Responses,
  Anthropic Messages): https://code.visualstudio.com/docs/agent-customization/model-providers
- VS Code, use your own language model key (June 2026): https://code.visualstudio.com/blogs/2026/06/18/byok-vscode
- GitHub changelog, bring your own key in VS Code: https://github.blog/changelog/2026-04-22-bring-your-own-language-model-key-in-vs-code-now-available/
- Continue, OpenAI-compatible providers: https://docs.continue.dev/customize/model-providers/top-level/openai
- llama.cpp b13047 `llama-server --help` (`--jinja` on by default) and its
  routes (`/v1/chat/completions`, `/v1/responses`, `/v1/messages`), checked
  on the pinned release binary.
