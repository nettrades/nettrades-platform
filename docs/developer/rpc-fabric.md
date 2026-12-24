# RPC Fabric (Distributed llama.cpp Inference)

**Status:** Active. Used by the Coordinator when the RPC track is selected.
**Related:** `node_health.md`, `rpc_scheduler.py`, `nettrades-rpc-build/Dockerfile`.

---

## 1. How the fabric is structured

- **Master** — `llama-rpc-master` container on the Coordinator. Runs
  `llama-server` linked statically against `ggml` with `-DGGML_RPC=ON`.
  Holds the model file and shards it across workers.
- **Workers** — `rpc-server` processes on remote GPUs (one per GPU), started
  by the NODE daemon in the worker role ([Installing a GPU worker](gpu-worker.md)).
  Listen on `50052`, `50053`, … (one per GPU).
- **Split** — `rpc.env` lists `host:port` pairs and a fractional `RPC_SPLIT`
  that must sum to 1.0.

## 2. The protocol version rule (most important)

**The master and every worker must be built from the same llama.cpp commit.**
The RPC wire protocol is not stable across commits. A mismatch does not error —
it silently falls back to CPU mmap.

| Master build | Worker build | Result |
| :--- | :--- | :--- |
| same commit | same commit | Weights transfer. Load time **10–40 s** on a 7 B model. |
| different commits | — | Silent CPU fallback. Load time **~1.3 s**. All worker GPUs idle. |

### Verification (load-time test)

The only reliable check is the gap between two log lines in the master:

```bash
docker logs llama-rpc-master --tail 40 | grep -E 'load_model|server_on_li'
```

| Gap	| Meaning |
| :--- | :--- |
| ~1.3 s	| Not working. Master loaded to CPU, workers unused. |
| 10–40 s	| Working. Weights transferred. |

A second check, during a request:

```bash

# On the worker host
watch -n1 'rocm-smi --showuse | grep GPU'
# all GPUs must spike, not just one
```

## 3. Building the master image

The master must not link CUDA. It is a coordinator. Use a static build:

```dockerfile

FROM nvidia/cuda:12.4.1-devel-ubuntu22.04   # base only, unused at runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
    git cmake build-essential libssl-dev curl ca-certificates libcurl4-openssl-dev && \
    rm -rf /var/lib/apt/lists/*

RUN git clone https://github.com/ggml-org/llama.cpp /app && \
    cd /app && \
    cmake -B build \
        -DBUILD_SHARED_LIBS=OFF \
        -DGGML_RPC=ON \
        -DGGML_CUDA=OFF \
        -DLLAMA_CURL=OFF \
        -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --config Release -j$(nproc)
```

Two non-obvious requirements:

* `BUILD_SHARED_LIBS=OFF` — a shared build needs `GGML_BACKEND_PATH` to point
    at files, not a directory. Static linking removes the requirement entirely.

* **Pin the git commit** to the worker build. Do not `--depth 1` on `master`.

## 4. Building the worker binary on ROCm 6.3 (AMD)

The AMD worker build against ROCm 6.3 needs three header patches. The pattern
is always the same: a **two-parameter CUDA-compat template call** has no HIP
equivalent, so patch it to the plain intrinsic.

| File	| Original	| Patched |
| :--- | :--- | :--- |
| `ggml/src/ggml-cuda/vendors/hip.h`	| `HIP_ENABLE_WARP_SYNC_BUILTINS` after `hip_runtime.h`	| Move it between `hip_version.h` and `hip_runtime.h` |
| `/opt/rocm-6.3.0/include/hip/amd_detail/amd_hip_bf16.h`	| `__shfl_down_sync<ull>(mask, v, delta, width)`	| `__shfl_down(v, delta, width)` |
| `/opt/rocm-6.3.0/include/hip/amd_detail/amd_hip_cooperative_groups.h`	| `__ballot_sync<ull>(mask, pred)`	| `__ballot(pred)` |

The `mask` parameter is CUDA-compat and ignored by HIP. Back up each ROCm
header to `*.pre-nettrades.bak` before patching. If ROCm is upgraded to 6.4+
or 7.x, the patches may no longer be needed — check first.

## 5. Request routing — how to pin a request to the RPC track

The supervisor routes most `general` intents to vLLM by default. To force the
RPC track (for testing or for a specific tenant), pass `_force_track`:

```bash

curl -s -X POST http://localhost:8000/invoke \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $LANGGRAPH_API_KEY" \
  -d '{
    "input": {
      "messages": [{"role":"user","content":"Write a short paragraph."}],
      "_force_track": "rpc"
    },
    "config": {"configurable": {"thread_id": "test-rpc"}}
  }'

```

`_force_track` is handled in `src/core/routes/invoke.py`.

## 6. Diagnosis order

When the RPC track is suspected broken, check in this order:

1. **Master load time** (§2). If it is ~1.3 s, stop here — the protocol is mismatched and nothing else matters.

2. **Workers listening**. On each worker host:

```bash

    ps aux | grep rpc-server | grep -v grep | wc -l    # expect one per GPU
    ss -ltnp | grep -E '5005[0-9]'                     # six LISTEN, Recv-Q=0
    /usr/local/bin/rpc-server --version                # must not say "unknown argument"
```

3. **Reachability**. From the Coordinator:

```bash

    curl -sv telnet://<worker-host>:50052 </dev/null 2>&1 | grep -E 'Connected|refused'
```

4. **rpc.env contents**. Does the `RPC_BACKENDS` list match the workers actually listening? (The supervisor rewrites `rpc.env` when it rebuilds — see `rpc_scheduler.py`.)

`rpc_backends` in `/nodes`. The health monitor only TCP-probes workers when `rpc_backends` is present in the node inventory.

```bash

    curl -s -H "X-API-Key: $LANGGRAPH_API_KEY" http://localhost:8000/nodes \
      | python3 -m json.tool | grep -A 8 rpc_backends
```

6. **GPU activity during a request**. If load time is 10–40 s but only one GPU spikes, the split is wrong — sum RPC_SPLIT must equal 1.0 and its arity must equal the number of RPC_BACKENDS.

## 7. Rollback (back to CPU-only)

If a worker rebuild fails and the demo cannot wait:

```bash

# On each worker host — restore the previous binary
sudo cp /usr/local/bin/rpc-server.b1355.bak /usr/local/bin/rpc-server
sudo systemctl restart nettrades-spoke

# On the Coordinator — leave the master image alone; it will fall back to CPU
```

The system degrades to single-node CPU inference. All other claims still pass.