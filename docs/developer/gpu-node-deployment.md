# Adding Computers with GPUs

There are three ways to put more graphics cards to work. Which one fits depends on the computer.

| The computer | Use | Guide |
|---|---|---|
| Someone works at it, on Windows, Linux or a Mac | The **NODE**, from the Launcher's installer. The person can use its models at once, also without a Coordinator | [Getting started, Path A](getting-started.md#path-a-the-desktop-node-mass-market) |
| A Linux computer that only calculates | A **GPU worker**. Several of them together can run a model that is too big for one | [Installing a GPU worker](gpu-worker.md), [RPC clusters](rpc-clusters.md) |
| Servers that already run NVIDIA Dynamo, vLLM or SGLang | Register the engine with the Coordinator. Nothing is installed on the servers | [Data-centre inference providers](inference-providers.md) |

## How a computer joins

1. An administrator makes a one-time token on the Coordinator, in the Launcher under **Computers, Add a computer**, or with `scripts/create-join-token.sh`.
2. The new computer uses the token once. It makes a key pair of its own and pins the Coordinator's certificate.
3. From then on it reports every 10 seconds, signed with its own key. The Coordinator sends it no work while it is silent.

A lost or stolen computer is removed on the Coordinator, and its key stops working at once. [Joining a Coordinator](node-architecture.md#joining-a-coordinator-and-the-gpu-worker-role-181) has the details.

## Which graphics cards

- **NODE:** NVIDIA, AMD and Intel cards through Vulkan, Apple silicon through Metal. Without a card it uses the processor.
- **GPU worker:** NVIDIA (CUDA), AMD (ROCm) and Intel (oneAPI). The installer finds the cards and installs the toolkit they need.

[System requirements](system-requirements.md) lists memory and disk space.
