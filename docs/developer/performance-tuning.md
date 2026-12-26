# Performance Tuning

Where the time goes, and what changes it. Measure first: **Routing** in the administration shows how long each engine takes to begin and how fast it writes, and [Usage](usage.md) shows how much is asked.

## The engine

It is nearly always the engine that decides how fast an answer is.

- **Graphics memory.** A model answers quickly when it is wholly in the memory of one graphics card. Choose a smaller model or a smaller quantisation before you let a part of it run on the processor.
- **Many people at once.** vLLM, SGLang and NVIDIA Dynamo answer many requests together. llama.cpp is for a few at a time. [Register the engine](inference-providers.md), and the [AI Router](ai-router.md) uses it.
- **More engines with the same model** share the requests. The router prefers the one that begins soonest.
- **An [RPC cluster](rpc-clusters.md)** makes a larger model possible, not faster answers.
- **llama.cpp on a graphics card:** `LLAMA_N_GPU_LAYERS=99` in `.env` puts all layers on it. Phase 6 of the installation sets it.

## The router

| Setting | When to change it |
|---|---|
| `wait_target_ms` | Lower: requests go to a second engine sooner. Higher: they stay on the preferred one longer |
| `first_token_limit_seconds` | Higher for models that take long to read a long text |
| `NETTRADES_LOCAL_QUEUE_TARGET` | Higher when the NODEs' engine answers more requests at once |

The first two are on the screen ([settings of the router](ai-router.md#settings)), the third is in [`.env`](environment-variables.md#models-and-the-ai-router).

## The Coordinator

- **Background work:** `NETTRADES_JOB_SLOTS` limits how many [jobs](background-jobs.md) run beside the requests.
- **Records:** [how long they are kept](settings-and-retention.md) decides how large the database grows.
- **Disk:** PostgreSQL needs a fast one. An SSD makes more difference than more memory.
- **gVisor** (`RUNTIME_LANGGRAPH=runsc`) costs a little time and adds a wall. Keep it off for PostgreSQL, Valkey and the engines.
