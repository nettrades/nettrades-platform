# NETTRADES Developer Documentation

**Audience:** anyone who starts working on NETTRADES without knowing it, a person or an AI agent.

**Purpose:** which page answers which question. The pages hold the details.

---

## Where to look for the truth

| Question | Where |
|---|---|
| What does the platform do today? | The code on `main`. [Capabilities and use cases](capabilities-and-use-cases.md) lists what works, what is partly there and what is planned. |
| What has been decided, and why? | [`DECISIONS.md`](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md). Each decision (ADR) has a status line: accepted, proposed or superseded. |
| What is built next, and in which order? | [Strategic roadmap](STRATEGIC-ROADMAP.md), and the [issues](https://github.com/nettrades/nettrades-platform/issues). |
| What is somebody working on right now? | The assigned issues and the open pull requests. |
| How was it in the demo of autumn 2026? | [`docs/archive/`](https://github.com/nettrades/nettrades-platform/tree/main/docs/archive). Records of that time, not a description of today. |

A page that shows an earlier design says so in a **Status** note at its top.

---

## Reading order

1. [Handoff](HANDOFF.md): how the work is organised, and the rules that every change must keep.
2. [Architecture](architecture.md): the tiers, the parts, and how they talk to each other. Its section 0 says what has changed since the diagrams were drawn.
3. The issue you work on, and the ADRs of its area.
4. The page for that area, from the table below.

Do not read the whole codebase before acting. Read the files that the issue and these pages name.

---

## "What do I want to do?" table

| Goal | Read |
|---|---|
| Install NETTRADES | [Getting started](getting-started.md) |
| Know which computer does what | [Deployment roles](ROLES.md) |
| Check that an installation works | [`VERIFICATION.md`](https://github.com/nettrades/nettrades-platform/blob/main/VERIFICATION.md) |
| Add computers with GPUs | [Adding computers with GPUs](gpu-node-deployment.md) |
| Split a big model across computers | [RPC clusters](rpc-clusters.md) |
| Understand which engine answers | [AI Router](ai-router.md) |
| Understand failover | [Failover hierarchy](FAILOVER-HIERARCHY.md) |
| Call the platform from an application | [Inference API](inference-api.md), [Application keys](application-keys.md) |
| Work on the NODE | [NODE architecture](node-architecture.md), [Launcher architecture](launcher-architecture.md) |
| Work on the database | [Database schema](database-schema.md) |
| Work on sign-in and rights | [Identity and sign-in](identity.md) |
| Build an agent | [Building agents](building-agents.md) |
| Bring a change into `main` | [Workflow](WORKFLOW.md), [`CONTRIBUTING.md`](https://github.com/nettrades/nettrades-platform/blob/main/CONTRIBUTING.md) |
| Find a known fault | [Issues with the label `bug`](https://github.com/nettrades/nettrades-platform/issues?q=is%3Aissue+is%3Aopen+label%3Abug) |

[Developer documentation](index.md) has the pages sorted by what you build.

---

## Path convention

The canonical path for developer docs is `docs/developer/`.

---

## Invariants — never violate without explicit developer direction

1. **Never silently downgrade to a smaller model.** A request for the RPC cluster's model that finds the cluster unreachable either goes to another engine with the same model, or to a fallback that the administrator has allowed, or fails loudly with HTTP 503. Local single-node llama.cpp is not a failover tier.
2. **Fail loudly, not quietly.** `ClusterRecovering` propagates straight to the client and does not open the circuit breaker.
3. **Odoo is the single source of truth for *business* entities — only when the Odoo connector is enabled.** Platform entities (node, cluster, session, person, agent run) are **not** business entities: they live in the Coordinator database (`nettrades_infra`), not in Odoo. `checkpoints` holds LangGraph execution state. Odoo is an optional connector, never the platform core (ADR-002, ADR-011, ADR-020, ADR-028).
4. **Administrators control every fallback that could leak data.** `allow_external_api_fallback` is False by default and is opt-in per cluster and per model.
5. **Session affinity preserves KV cache locality.** The next turn of a conversation prefers the engine that answered the last one. It may move to another engine with the same model, never to another model (ADR-045, decision 4).
6. **Every externally facing endpoint requires authentication.** No anonymous control-plane endpoints.
7. **No manual steps in the build.** Every artifact the installer depends on is produced by a script that runs as part of the build.
8. **The administrator has the last word on the model.** The [rule for the models](model-rules.md) holds for every request, on every way in, and no preference, `auto` included, goes past it.

If an ADR doesn't cover a design decision, ask in the issue before implementing it.

---

## Anti-patterns to avoid

- **Documentation that drifts from code.** Update the page in the same pull request as the code.
- **Assuming a service is healthy because the container started.** Run `scripts/verify-deployment.sh`.
- **Treating `.env.example` as authoritative.** The live `.env` plus the code that reads it is authoritative.
- **Hardcoding service names or URLs.** Read from environment variables.
- **Catching broad exceptions to hide failures.** Every `except` clause either handles its specific exception or re-raises.
- **Writing new code before fixing the known bugs.** Issues labelled `p0` and `bug` come first.
- **Adding features on top of a broken foundation.** Prove the current milestone before extending.

---

## When you complete work

1. Correct every page that describes what you changed, in the same pull request.
2. Write the progress into the issue, not into a page. The next person reads the issue.
3. A new decision about the architecture is a proposal in the issue. Only the maintainer changes `DECISIONS.md`.
4. A milestone is done when its exit criteria in the [roadmap](STRATEGIC-ROADMAP.md) are met.
