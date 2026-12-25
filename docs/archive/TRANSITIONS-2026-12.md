# Transitions

> **Status: archived on 25 December 2026.** T1 is the demo of autumn 2026 and is done. T2 and T3 are an earlier plan. The current plan is the [strategic roadmap](../developer/STRATEGIC-ROADMAP.md).

**Purpose:** Numbered checklists for moving from one documented state to the next. Each step has a verification command. If a verification fails, do not proceed.

**Three transitions:**
- **T1: Demo** (DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover) - DONE
- **T2: Demo → Future Phase 1** (data separation, per `FUTURE-STATE.md` D1)
- **T3: Future Phase 1 → Future Phase 2+** (federation and beyond)

---

## T1: DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE

**Definition of done:** `rehearse-demo.sh` exits 0 with all four claims passing.

### T1.1 — V100: Ubuntu, network, GPU

- [ ] `nvidia-smi` reports 4× Tesla V100-SXM2-16GB
- [ ] `nvidia-smi nvlink --status | grep -c Active` returns > 0

### T1.2 — V100: Coordinator deployment

- [ ] `./scripts/deploy-v100-hub.sh` prints `V100 hub is READY`
- [ ] `docker compose -f deploy/docker/docker-compose.yaml ps` shows 15 containers, all Up
- [ ] `curl -s -o /dev/null -w "%{http_code}" http://localhost:8069/web/health` returns 200
- [ ] `curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/health` returns 200
- [ ] `docker compose exec -T postgres psql -U odoo -d odoo -tAc "SELECT COUNT(*) FROM ir_module_module WHERE name LIKE 'nettrades_%' AND state='installed';"` returns 14

### T1.3 — V100: vLLM

- [ ] `VLLM_PORT=8001 ./scripts/deploy-v100-vllm.sh` exits 0
- [ ] `curl -s -H "Authorization: Bearer $DYNAMO_API_KEY" http://localhost:8001/v1/models` returns JSON with the model

### T1.4 — V100: LLM_BASE_URL wired

- [ ] `.env` contains `LLM_BASE_URL=http://xxx.xxx.x.xxx:8001/v1`
- [ ] `docker compose up -d --force-recreate langgraph-server` exits 0
- [ ] `curl -s -H "X-API-Key: $LANGGRAPH_API_KEY" -X POST http://localhost:8000/invoke -d '{"input":{"messages":[{"role":"user","content":"hi"}]},"config":{"configurable":{"thread_id":"t14"}}}' -H "Content-Type: application/json"` returns a JSON body with an `analysis` field that is not the fallback message

### T1.5 — V100: NODE token generated

- [ ] `./scripts/configure-hub-for-spokes.sh` prints a token starting with `nt-`
- [ ] Token is recorded in a password manager or a local file outside the repo

### T1.6 — AMD: GPU-worker NODE deployed

- [ ] `sudo ./scripts/deploy-amd-spoke.sh --hub-host=xxx.xxx.x.xxx --token-file=<FILE>` prints `AMD spoke is READY`
- [ ] `systemctl status nettrades-spoke` reports `active (running)`
- [ ] `journalctl -u nettrades-spoke -n 20` shows "registered with hub" and the six GPUs with `HSA_OVERRIDE=10.3.0`
- [ ] `ss -ltnp | grep 5005` shows six `rpc-server` processes on 50052–50057

### T1.7 — V100: NODE visible

- [ ] `curl -s -H "X-API-Key: $LANGGRAPH_API_KEY" http://localhost:8000/nodes` returns one node with `gpu_count=6`, `vram_total_mb=73728`
- [ ] After 30 seconds, `is_healthy=true`

### T1.8 — V100: Launcher

- [ ] `cd launcher && npm install && npm run build:linux` exits 0
- [ ] `~/.config/nettrades-launcher/config.json` exists with the correct `langgraph_url`, `dynamo_url`, `odoo_url`, `proxyUrl`
- [ ] AppImage runs and shows the Dashboard
- [ ] Dashboard shows "Active Track: …" (any value; not "no activity")
- [ ] Nodes tab shows the AMD rig

### T1.9 — V100: rehearsal scripts added

- [ ] `scripts/test-system.sh` exists, is executable, exits 0 when the stack is healthy
- [ ] `scripts/rehearse-demo.sh` exists, is executable, and completes all four claims

### T1.10 — Windows PC: not advertising

- [ ] `docker compose down` was run on the Windows PC after the last `docker compose up`
- [ ] NETTRADES Launcher is closed on the Windows PC
- [ ] From the V100: `avahi-browse -t _nettrades._tcp` shows exactly one line

**When all ten steps pass, the demo is ready.** Record the date and the version number of the codebase; the next session picks up from T2.

---

## T2: Demo → Future Phase 1 (data separation)

**Pre-condition:** T1 complete. The demo has passed at least one real rehearsal.

**Definition of done:** the demo runs identically against the split databases, and `test-swap-erp.sh` proves the separation is real.

### T2.1 — `nettrades_infra` exists

- [ ] `init-infra.sql` applied to a new database `nettrades_infra`
- [ ] `\l` in `psql` lists it
- [ ] Four tables exist: `nettrades_rpc_cluster`, `nettrades_rpc_node`, `nettrades_session_binding`, `nettrades_failure_log`
- [ ] Two additional tables created: `nettrades_saga_log`, `nettrades_idempotency_keys`

### T2.2 — code updated to use the new database

- [ ] `app.py` holds three connection pools (`odoo`, `nettrades_infra`, `checkpoints`)
- [ ] `node_health.py` writes to `nettrades_infra`
- [ ] `rpc_scheduler.py` reads and writes to `nettrades_infra` (cluster state) and `odoo` (business records)
- [ ] Checkpointer instantiated against `checkpoints` database

### T2.3 — verification

- [ ] The four demo claims pass unchanged
- [ ] `test-swap-erp.sh` runs the demo against Odoo, then against a mock ERP, and gets identical output for the mock's responses
- [ ] No code path in `supervisor.py`, `rpc_scheduler.py`, or `app.py` reads business data from `nettrades_infra`

**When T2 passes, the platform is ready for federation.**

---

## T3: Future Phase 1 → Future Phase 2+ (federation and beyond)

**Pre-condition:** T2 complete.

This transition is not fully specified because it is the future, not the current milestone. The high-level shape is:

### T3.1 — second Coordinator provisioned

- [ ] Second V100 or equivalent is deployed as a Coordinator
- [ ] It has its own Odoo instance, its own `nettrades_infra`, its own `checkpoints`
- [ ] It advertises on mDNS with a distinct hostname

### T3.2 — federation registry

- [ ] Design and implement a signed-invite flow (mTLS + WireGuard)
- [ ] Two Coordinators discover each other through mDNS
- [ ] Each trusts the other's signed invite
- [ ] Cross-tenant checkpoint sync is designed (this is the hard part)

### T3.3 — marketplace

- [ ] `gpu.sharing.schedule` can be created on Coordinator A
- [ ] Coordinator B can see the listing
- [ ] Coordinator B can book capacity
- [ ] A request on B routed to A's spare capacity succeeds
- [ ] Settlement happens

### T3.4 — payment

- [ ] Internal credits path (simplest, demo-first)
- [ ] Fiat path (Stripe)
- [ ] Token path (USDC on Solana)

**When T3 passes, the platform is a commercial multi-tenant marketplace.** This is the future-state ceiling described in `FUTURE-STATE.md`.

---

## What to do when a step fails

Each step has a verification. If a verification fails:

1. **Do not proceed to the next step.** A failed verification in T1.4 will cascade into failures in T1.7 and T1.9, and you will spend twice as long debugging the symptom rather than the cause.
2. **Read the corresponding section of `HANDOFF-YYYY-MM-DD.md`** for context. The current handoff documents the common failure modes and what to check.
3. **If the handoff does not cover the failure**, add the failure mode to the next handoff. Do not silently work around it.

## Recording a completed transition

When T1, T2, or T3 completes, append a file `TRANSITIONS-COMPLETED-YYYY-MM-DD.md` at the repository root with:

```markdown
# Transition completed — [T1 / T2 / T3] — YYYY-MM-DD

**Completed by:** [name]
**Codebase version:** [git commit SHA]

## Verifications (copy from the checklist, tick each)

- [x] T?.1: ...
- [x] T?.2: ...

## What changed since the previous completion

[short list]

## Outstanding concerns

[list, or "none"]

```
