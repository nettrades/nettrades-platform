## `docs/archive/DEMO-STATE.md`

THIS IS JUST FOR REFERENCE PURPOSES

# DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE

THE TEXT BELOW IS NOW OLD
THE DEMO / TESTING HAS BEEN DONE.
THIS IS JUST FOR REFERENCE PURPOSES. 


**Purpose:** The exact architecture, hardware, and demoable claims for the demo. 


---

THIS DEMO HAS BEEN COMPLETED AND WE ARE MOVING ON 


## 1. Topology


```


┌──────────────────────────────────────────────────────────────────┐
│ V100 SERVER (single host, dual role)                             │
│ 4 × Tesla V100 16 GB (NVLink, 64 GB total VRAM)                  │
│ 4 × E7-8890 v4 · 256 GB RAM                                      │
│ OS: Ubuntu Desktop 24.04                                         │
│                                                                  │
│                                                                  │
│                                                                  │
│ Role A — Sub-hub (governance plane):                             │
│ Odoo :8069, LangGraph :8000, Postgres, Valkey,                   │
│ llama.cpp :8080, RPC master, odoo-proxy :8090,                   │
│ Prometheus :9090, Grafana :3001, Launcher                        │
│                                                                  │
│ Role B — Hub (dynamo track):                                     │
│ vLLM :8001/v1 with --tensor-parallel-size 4,                     │
│ --dtype half, --enforce-eager                                    │
└──────────────────────────────────────────────────────────────────┘
                              │
                              │ rpc://50052..50057 over trusted LAN
                              │
┌─────────────────────────────▼────────────────────────────────────┐
│ SPOKE · AMD MINING RIG                                           │
│ 6 × Radeon RX 6700 XT (12 GB each, 72 GB total)                  │
│ OS: Ubuntu Desktop 24.04                                         │
│ LAN IP: DHCP                                                     │
│ Runs: rpc-server × 6 (ports 50052..50057) + heartbeat agent      │
└──────────────────────────────────────────────────────────────────┘


```


Retired for the demo:

* WSL sub-hub on Windows 10 PC (stopped via docker compose down)



All traffic was plain TCP over trusted LAN. WireGuard was **not** a demo claim.

---

## 2. Hardware mapping

| Machine | Role | GPU(s) | VRAM | Software |
|---|---|---|---|---|
| V100 (DL580 Gen9) | Sub-hub + Hub | 4× Tesla V100 | 64 GB NVLink | Ubuntu Desktop 24.04, full stack + vLLM on :8001 |
| AMD mining rig | Spoke | 6× RX 6700 XT | 72 GB | Ubuntu Desktop 24.04, ROCm, `rpc-server` × 6 |

The RX 6700 XT ships with 12 GB, not 16 GB. The AMD rig's total VRAM is 72 GB, not 96 GB. Trust `rocminfo`, not the marketing spec sheet.

---

## 3. V100 Volta constraints

Three constraints that silently break vLLM on V100:

1. **No bfloat16.** Volta does not support bf16. `VLLM_DTYPE=half`.
2. **No FlashAttention 2.** FA2 requires SM 8.0 or newer. `VLLM_ATTENTION_BACKEND=XFORMERS`.
3. **Image support for `sm_70`.** Newer vLLM tags have dropped Volta kernels. `deploy-v100-vllm.sh` verifies this before committing to a tag.

The script handles all three. Do not override the flags.

---

## 4. The four demoable claims

All commands ran on the V100, with `.env` sourced from `deploy/docker/`.

### Claim 1 — Single-machine llama.cpp baseline

```bash
curl -s http://localhost:8080/v1/chat/completions \
    -H "Content-Type: application/json" \
    -d '{"model":"deepseek-7b","messages":[{"role":"user","content":"Say hello in one sentence."}],"max_tokens":32}'
```

Expected: a JSON body with a real completion from llama-cpp.

Talking point: "The baseline. One machine, CPU only."

### Claim 2 — Distributed RPC across six AMD GPUs

```bash

docker compose -f deploy/docker/docker-compose.yaml logs llama-rpc-master --tail 20 | grep Connected
# Expect: six "Connected to <amd-ip>:500XX" lines

curl -s --max-time 300 -X POST http://localhost:8000/invoke \
    -H "Content-Type: application/json" \
    -H "X-API-Key: $LANGGRAPH_API_KEY" \
    -d '{"input":{"messages":[{"role":"user","content":"Explain pipeline parallelism in one paragraph."}]},"config":{"configurable":{"thread_id":"demo-distributed"}}}'
```
Expected: `Selected inference track: rpc` in the LangGraph logs; `rocm-smi --showuse` on the AMD rig shows all six GPUs at >0%.

Talking point: "The model is being served across six machines, in a pipeline."

### Claim 3 — Heavy centralised V100 vLLM

```bash

curl -s http://localhost:8001/v1/models -H "Authorization: Bearer $DYNAMO_API_KEY"

curl -s -X POST http://localhost:8001/v1/chat/completions \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $DYNAMO_API_KEY" \
    -d '{"model":"deepseek-r1-distill-qwen-7b","messages":[{"role":"user","content":"Summarise the sovereign AI thesis in three sentences."}]}'
```

Expected: a high-quality answer served from the V100 cluster on port 8001.

Talking point: "The data-centre tier. The full model, entirely in VRAM, tensor-parallel across four NVLink-connected GPUs."

### Claim 4 — Fail-loud failover

Setup: three terminals on the V100. Terminal C on the AMD rig (or SSH from the V100).

```bash

# Terminal A
docker compose -f deploy/docker/docker-compose.yaml logs -f llama-rpc-master

# Terminal B
docker compose -f deploy/docker/docker-compose.yaml logs -f langgraph-server

# Terminal C (on AMD rig)
sudo systemctl stop nettrades-spoke
```

Command from the V100:

```bash

curl -s -X POST http://localhost:8000/invoke \
    -H "Content-Type: application/json" \
    -H "X-API-Key: $LANGGRAPH_API_KEY" \
    -d '{"input":{"messages":[{"role":"user","content":"hello"}]},"config":{"configurable":{"thread_id":"demo-failover"}}}'
```

Expected, in order of preference:

*  Warm spare promoted (if one exists — unlikely on the two-machine demo).

* Tier 2 fallback to V100 vLLM on :8001 (requires `allow_dynamo_fallback=True` and `dynamo_vram_mb>0`; both satisfied once vLLM is registered).

* Tier 6 fail-loud — HTTP 503 with `Retry-After: 30`.

Talking point: "Never a silent downgrade. A warm spare, a same-model fallback, or a loud failure."

Recovery:

```bash

# On the AMD rig
sudo systemctl start nettrades-spoke
```


## 5. Success criteria

`scripts/rehearse-demo.sh` exits 0 with all four claims passing in a single 10-minute session, with no manual intervention beyond the documented commands.

## 6. Pre-demo verification

```bash

# 1. Containers up
docker compose -f deploy/docker/docker-compose.yaml ps
# Expected: 15 containers Up, postgres + langgraph-server healthy

# 2. Modules installed
docker compose -f deploy/docker/docker-compose.yaml exec -T postgres \
    psql -U odoo -d odoo -tAc \
    "SELECT COUNT(*) FROM ir_module_module WHERE name LIKE 'nettrades_%' AND state='installed';"
# Expected: 14

# 3. Endpoints
curl -s -o /dev/null -w "Odoo:      %{http_code}\n" http://localhost:8069/web/health
curl -s -o /dev/null -w "LangGraph: %{http_code}\n" http://localhost:8000/health
curl -s -o /dev/null -w "llama.cpp: %{http_code}\n" http://localhost:8080/health
curl -s -o /dev/null -w "vLLM:      %{http_code}\n" -H "Authorization: Bearer $DYNAMO_API_KEY" http://localhost:8001/v1/models
# Expected: all 200

# 4. AMD spoke visible
curl -s -H "X-API-Key: $LANGGRAPH_API_KEY" http://localhost:8000/nodes | python3 -m json.tool
# Expected: one node, gpu_count=6, vram_total_mb=73728, is_healthy=true

# 5. No WSL advertising
avahi-browse -t _nettrades._tcp
# Expected: exactly one line
```


If any check fails, do not proceed. Fix it first.

## 7. Out of scope

    WireGuard (present and testable; not a claim).

    Kubernetes.

    Federation.

    Marketplace booking.

    Multi-tenancy.

    Windows-native spoke.

    Self-improving / fine-tuning loop.

For the path from demo to these, see `FUTURE-STATE.md`.



```