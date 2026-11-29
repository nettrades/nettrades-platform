## `docs/developer/FUTURE-STATE.md`

# Future State — The Roadmap Beyond the Demo

**Purpose:** This document describes what will be build in the future.


---

## The five-year trajectory

Already tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover. Ran on three machines on a trusted LAN, with one user, one model, one tenant.

Now addresses five additional problems, in dependency order:

1. **Database separation** — split business state (Odoo), execution state (LangGraph checkpoints), and operational telemetry (heartbeats, saga log, idempotency) into three databases so that the "swap Odoo for Salesforce" story is a connection-string change, not a data migration.
2. **Multi-tenant federation** — two sub-hubs on the same network, one federation registry, cross-tenant marketplace listings.
3. **Marketplace** — a real booking lifecycle for renting GPU capacity, with payment, so the "overflow Tier 4" failover tier is exercised against real capacity.
4. **Multi-tenancy at the platform level** — one `nettrades.ai` hub, many tenants, each with isolated data and isolated fallback policies.
5. **Compliance and certification** — SOC 2, ISO 27001, GDPR data-residency guarantees, sovereign-AI attestations.

Each of the five is a substantial project. Doing them in this order means the earlier work is not invalidated by later work.

---

## D1 — Data separation (Phase 2 in TRANSITIONS.md)

**Goal:** three databases, each with a single responsibility.

| Database | Holds | Source of truth |
|---|---|---|
| `odoo` | Business entities, GPU registry, LLM policy, LangGraph threads (until split) | Odoo ORM |
| `nettrades_infra` | Heartbeats, failure log, saga log, idempotency keys, session bindings | `init-infra.sql` (exists, never applied) |
| `checkpoints` | LangGraph `checkpoints`, `checkpoint_writes`, `checkpoint_blobs` | LangGraph |

**Why it matters:** the current architecture has one database. If a customer wants to swap Odoo for Salesforce, the swap is a migration of every row in `odoo`, including LangGraph execution state that has nothing to do with Odoo. The split makes it a connection-string change.

**Verification:** a `test-swap-erp.sh` script that runs the demo against an Odoo backend, swaps the ERP connection string to a mock, and re-runs the demo. If both runs pass with identical output, the separation is real.

---

## D2 — Multi-tenant federation

**Goal:** two sub-hubs, one federation registry, cross-tenant marketplace.

The current architecture has one hub. The demo has one hub (V100) and one spoke (AMD). The future has N hubs, each with its own Odoo instance, discovering each other over mDNS or gossip, exchanging signed invites, and (optionally) sharing capacity through a marketplace.

**Design invariants:**

- Data stays within the tenant by default.
- Cross-tenant traffic only flows through the marketplace or through explicit admin-configurable federation.
- Every spoke belongs to exactly one sub-hub; migration is possible but never simultaneous.
- The hub does not hold tenant business data. Federation metadata only.

**Verification:** a scripted scenario where two sub-hubs, each with one spoke, agree to a marketplace listing and one rents capacity from the other.

---

## D3 — Marketplace booking lifecycle

**Goal:** a real user can rent a GPU and it actually serves inference.

**Components:**

- **Listing.** A `gpu.sharing.schedule` record that names the availability window and the price.
- **Booking.** A customer reserves the slot with credits, fiat, or tokens. The `gpu.node` transitions to `reserved` for the booked window.
- **Routing.** The supervisor's Tier 4 fallback consults the marketplace when local capacity is exhausted. The rented node appears in `/nodes` with `role=rpc_worker` and is routable by the health monitor.
- **Settlement.** At the end of the booking, payment settles to the node owner, minus the platform fee (default 5%, see `gpu.cluster.platform_fee_percent`).
- **Fail-loud.** If the rented node fails mid-request, the request fails with 503 and a refund is issued per the SLA in `UPSTREAM-TECHNICAL-SLA.md`.

**Verification:** an end-to-end script that books capacity from a fresh sub-hub, routes a request to it, and settles payment. This is the first milestone where the marketplace is real.

---

## D4 — Multi-tenancy at the platform level

**Goal:** a single `nettrades.ai` hub serving many tenants, each with isolated data and isolated fallback policies.

**What changes:**

- Odoo becomes a multi-company, multi-database deployment with per-tenant connection pools.
- LangGraph threads are routed to the correct tenant's checkpointer based on an OIDC claim or an API key.
- The health monitor tracks nodes across tenants but isolates the routing decisions per tenant.
- The Launcher becomes a multi-tenant admin console with role-based access.

**What does not change:**

- Every invariant in `README.md` §Invariants.
- The six-tier failover hierarchy.
- The database separation from D1.

---

## D5 — Compliance and certification

**Goal:** the artifacts required by sovereign customers and enterprise procurement.

- **SOC 2 Type II** — annual audit, controls mapped to the platform's operational procedures.
- **ISO 27001** — information-security management system.
- **GDPR / UK GDPR** — data-residency guarantees for EU/UK tenants; per-tenant data-localisation controls.
- **Qatar QFC regulatory alignment** — for the Foundation itself, which is the licensing entity. The Foundation owns the IP; the operating subsidiaries hold the compliance certificates for their respective jurisdictions.

**Why after D1–D4:** certification requires a stable platform. It is the last of the five because it is the only one that becomes easier when the others are done.

---

## What the roadmap does not include

- A native mobile app. The Launcher is desktop; a mobile client is out of scope.
- Fine-tuning as a first-class product. The self-improving loop exists in the codebase; whether it becomes a product is an open question.
- Federation with non-NETTRADES platforms. The federation protocol is proprietary; interoperation with external systems is a separate, later conversation.

---

## How to use this document

If you are reading this your next milestone is D1 (data separation). Do not attempt D2–D5. Each depends on the previous one. Work through them in order.

If you are reading this you are in the wrong document. Return to `HANDOFF-YYYY-MM-DD.md`.