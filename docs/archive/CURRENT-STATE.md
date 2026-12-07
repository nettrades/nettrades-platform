## `docs/developer/CURRENT-STATE.md`

THIS IS JUST FOR REFERENCE PURPOSES

# DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE

# Current State — 2026-11-29

**Purpose:** What exists and runs today. This is the honest inventory, not the target state. `FUTURE-STATE.md` is the target.

Already tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover (DEMO). Ran on three machines on a trusted LAN, with one user, one model, one tenant.
---

## Distributed sovereign inference across heterogeneous hardware was tested on

## The machines

| Machine | Installed? | Running NETTRADES stack? |
|---|---|---|
| V100 server (DL580 Gen9) | Ubuntu Desktop 24.04 | **Yes.** Full governance stack + vLLM (Volta fork). |
| AMD mining rig (6× RX 6700 XT) | Ubuntu Desktop 24.04 | **No.** Prepped, with `install-spoke.sh` |
| Windows 10 dev PC + WSL2 | Yes | **Stopped.** Source of truth for the latest code fixes. With RTX 5070 Ti|
| Contabo (data centre) | Deployed from a prior session | Running, but **not in the demo path**. |


---

## What was verified working

- **V100 Hub:** Odoo (14 modules), LangGraph, llama.cpp, odoo-proxy, Prometheus, Grafana, and vLLM were all deployed and running. 
- **Hardware Detection:** The V100s was correctly identified as `Tesla V100-PCIE-16GB`. NVLink was absent.
- **Inference Routing:** `nettrades-setup.sh` dynamically detected Volta (SM70) and deployed the `xidear126/1cat-vllm-sm70` fork.
- **Launcher:** Ran on V100 without IPC errors.
- **Model Weights:** `deepseek-7b` was fully downloaded (14.3 GB total across two `.safetensors` files) using Git LFS.
- **Spoke Token:** Generated via the rewritten `configure-hub-for-spokes.sh`.

## The four demo claims that passed

1. Single-machine llama.cpp baseline.
2. Distributed RPC across the six AMD GPUs.
3. Heavy centralised V100 vLLM inference.
4. Fail-loud failover (HTTP 503 with `Retry-After: 30`).


Created the databases (`nettrades_infra`, `checkpoints`).


## What is not built yet (Roadmap):

* The standalone, zero-Docker NETTRADES Node desktop installer (Phase 2 of the Strategic Roadmap).

* The NETTRADES MCP Server (Phase 4).

* Native identity and transaction control outside of Odoo (Phase 3).



## Milestone

**Next milestone:** applied `init-infra.sql`, split the databases and began Phase 1 of the failover rehearsal in `TRANSITIONS.md`.