# RPC fabric: how a cluster computes

How one model is split across the graphics cards of several computers with
llama.cpp, for developers and for whoever looks for a fault. How an
administrator sets a cluster up is in [RPC clusters](rpc-clusters.md).

## The parts

```mermaid
flowchart LR
    subgraph C["Coordinator"]
        S["Scheduler<br/>rpc_scheduler.py"]
        F["Order<br/>rpc.env"]
        subgraph M["llama-rpc-master (container)"]
            P["run.py<br/>port 8083"]
            E["llama-server<br/>port 8082"]
        end
        S -->|writes| F
        F -->|read every second| P
        P -->|starts, stops| E
        S -.->|"what has become of it"| P
        S -.->|"ready? places? model?"| E
    end
    subgraph W1["GPU worker"]
        R1["rpc-server :50052<br/>GPU 0"]
        R2["rpc-server :50053<br/>GPU 1"]
    end
    subgraph W2["GPU worker"]
        R3["rpc-server :50052<br/>GPU 0"]
    end
    E --> R1
    E --> R2
    E --> R3
```

- **Workers.** A GPU worker is a NODE that runs one `rpc-server` for each of
  its graphics cards, on port 50052, 50053 and so on
  ([Installing a GPU worker](gpu-worker.md)). They hold their part of the model
  in graphics memory and do the computing. Their heartbeats name the addresses
  and the memory of each card.
- **The engine**, `llama-rpc-master`: llama.cpp's server
  (`deploy/docker/Dockerfile.cluster-engine`). It reads the model file, sends
  each worker its layers, and answers requests on port 8082 of the internal
  network. It needs no graphics card, and about 50 MB of memory while no
  cluster runs.
- **The scheduler** in the Coordinator (`src/core/rpc_scheduler.py`) decides
  which computers take part, when to start again and when to wait.

The Coordinator has no access to Docker. It starts, changes and stops the
engine with an **order**: `cluster_engine.py` writes it into
`deploy/docker/rpc.env`, and the only program of the container,
`deploy/docker/cluster-engine/run.py`, follows it.

| In the order | Meaning |
|---|---|
| `RPC_BACKENDS` | The workers, `10.0.0.5:50052,10.0.0.6:50052`. None: the engine is off |
| `RPC_MEMORY` | What each of them offers, in MiB |
| `RPC_NEEDS` | What the model needs, in MiB |
| `RPC_MODEL_FILE`, `RPC_MODEL_NAME` | The model's file below the models folder, and the name it answers to |
| `RPC_GENERATION` | The order's number, always in the last line. A new number is a new order |

Don't change this file by hand: the scheduler writes it again. An order starts
the engine once. When the engine ends, it stays off until the next order, so
that it can't fill the workers' queues by starting again and again; a worker
serves one connection at a time.

## How the model is split

Just before each start the program asks every worker how much memory is free
(`llama-server --list-devices`), because a person may be using the card for
something else. Each worker counts with that, at most with what it offers, and
the layers are divided in this proportion (`--tensor-split`). When all of it
together is less than the model needs, the engine isn't started and the
Coordinator says so.

The engine starts only when every worker of the order answers. Left to itself,
llama.cpp goes on without a worker it can't reach, and without any worker it
computes everything on the Coordinator's processor. So the program names the
workers it found with `--device`, which llama.cpp then uses exactly.

A computer with six cards contributes six workers, not one large one, and each
has its own `rpc-server`. A card that ROCm doesn't support officially, such as
the RX 6700 XT (`gfx1031`), is used only with `HSA_OVERRIDE_GFX_VERSION` set.
The installer writes it into the worker's service
([AMD GPUs that ROCm doesn't list](gpu-worker.md#amd-gpus-that-rocm-doesnt-list)).

## The same release everywhere

**The engine and every worker must be the same release of llama.cpp.** The
protocol between them changes from release to release. Three files name it, and
they change together:

| Who | Where the release is named |
|---|---|
| The engine | `deploy/docker/Dockerfile.cluster-engine` (the official build, with its checksum) |
| GPU workers | `scripts/install-spoke.sh` (`LLAMA_CPP_TAG` and its commit) |
| NODEs | `launcher/node-runtime.lock.json` |

`src/core/tests/test_cluster_engine_run.py` and `test_gpu_worker_installer.py`
fail when they differ. A worker with another release makes the start fail, and
the reason is "a computer of the cluster has another release of llama.cpp than
this Coordinator": install the GPU worker there again.

## Finding a fault

1. **What the Coordinator says**: `GET /rpc-clusters`, `engine.state` and
   `engine.why`, or the Cluster tab. It names computers that are missing or
   can't be reached.

2. **The engine's own words**: `docker logs llama-rpc-master --tail 60`. The
   line `Starting:` shows the whole command, with the workers and the split.

3. **What the program last did**: `docker exec llama-rpc-master python3 -c
   'import urllib.request as u; print(u.urlopen("http://127.0.0.1:8083").read())'`
   answers with the order's number, the state, the memory that was free on each
   worker and, after a failure, the engine's last lines.

4. **The worker**: `systemctl status nettrades-node` and
   `ss -ltn | grep 5005` on that computer. Its firewall must admit the
   Coordinator, and only the Coordinator ([Installing a GPU worker](gpu-worker.md)).

5. **Only one card works during an answer**: that is normal for a moment. The
   workers take turns, each for its own layers. Over a longer answer every card
   of the cluster should show some load.

## Pinning a request to the cluster

A new conversation goes to the cluster when it can answer, and to another
engine when it can't. With `_force_track` a test behaves like a conversation
that has used the cluster before: the cluster answers, or
[the failover settings](FAILOVER-HIERARCHY.md) decide.

```bash
curl -s -X POST http://localhost:8000/invoke \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $LANGGRAPH_API_KEY" \
  -d '{
    "input": {
      "messages": [{"role": "user", "content": "Write a short paragraph."}],
      "company_id": 1,
      "_force_track": "rpc"
    },
    "config": {"configurable": {"thread_id": "test-rpc"}}
  }'
```

## Building the worker on ROCm 6.3

A build of an earlier llama.cpp against ROCm 6.3 needed three changes to header
files. Look here only when `install-spoke.sh` stops with an error in one of
them; with ROCm 6.4 or later they should not be needed. In each case a CUDA
compatible template with two parameters has no counterpart in HIP:

| File | Original | Change |
|---|---|---|
| `ggml/src/ggml-cuda/vendors/hip.h` | `HIP_ENABLE_WARP_SYNC_BUILTINS` after `hip_runtime.h` | Between `hip_version.h` and `hip_runtime.h` |
| `/opt/rocm-6.3.0/include/hip/amd_detail/amd_hip_bf16.h` | `__shfl_down_sync<ull>(mask, v, delta, width)` | `__shfl_down(v, delta, width)` |
| `/opt/rocm-6.3.0/include/hip/amd_detail/amd_hip_cooperative_groups.h` | `__ballot_sync<ull>(mask, pred)` | `__ballot(pred)` |

Keep a copy of each header before you change it.
