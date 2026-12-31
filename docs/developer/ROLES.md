# Deployment Roles

Which computer does what, and how it is installed. The names are ADR-031's.

| Role | What it does | Runs on | Install it with |
|---|---|---|---|
| **NODE** | Runs AI models for the person at that computer. Works without any other computer | Windows 10 and 11, Linux, macOS on Apple silicon ([tested platforms](node-architecture.md#supported-platforms-measured-december-2026)) | The Launcher's installer ([Path A](getting-started.md#path-a-the-desktop-node-mass-market)) |
| **GPU worker** | A NODE without a screen that lends its graphics cards to a Coordinator | Ubuntu 22.04 and 24.04, Debian 12 | `scripts/install-node.sh` ([Installing a GPU worker](gpu-worker.md)) |
| **Coordinator** | An organisation's control centre: sign-in, application keys, the operational mode, the AI Router, clusters, the web chat, the admin console | Ubuntu 24.04, on a server or in WSL 2 | `scripts/nettrades-setup.sh` ([Path B](getting-started.md#path-b-the-coordinator-enterprise-server)) |
| **Data-centre engine** | NVIDIA Dynamo, vLLM or SGLang, run by the organisation itself. NETTRADES sends it requests, but doesn't install it | Your GPU servers | An administrator registers it ([Data-centre inference providers](inference-providers.md)) |
| **HUB** | Where organisations meet: the marketplaces, and federation between Coordinators | nettrades.ai or a data centre | Nothing to install yet ([roadmap, M6](STRATEGIC-ROADMAP.md)) |
| **Development** | Editing the code. Starts no services | Linux or WSL 2 | `scripts/nettrades-setup.sh dev` ([Path C](getting-started.md#path-c-development)) |

## Which roles do I need?

- **One person, one computer:** a NODE. Nothing else.
- **An organisation:** one Coordinator for each network, and a NODE on each computer that people work at. Add GPU workers when a model is too big for one computer, and data-centre engines when you have them.
- **One computer with two roles:** a Coordinator with a graphics card of its own also answers requests, with its own llama.cpp engine. A GPU worker on the same computer isn't needed for that.

## Is there a Coordinator already?

For its own people an organisation needs one Coordinator. A second one that nobody planned splits people, documents, rules, API keys and computers. So before the first installation of a Coordinator, `nettrades-setup.sh` looks for one that is there:

1. **On this computer:** does a NODE here belong to a Coordinator? That is certain.
2. **In your DNS:** does it name one? This is what your DNS server says, so the installer shows the address and sends nothing there.

When it finds one, it asks: use the one that is there, or install another one, and why. Good reasons are a public website, another site or legal entity, data that have to be kept apart, a move to this computer, a test, or that the one it found isn't yours. With `--auto` it stops before anything is changed, unless `--another-coordinator=REASON` is there.

**To name your Coordinator in your DNS,** add this record for your internal domain. It helps everybody who installs something later:

```text
_nettrades._tcp.example.org.  3600  IN  SRV  0 0 443 ai.example.org.
```

## Old names

Some files and options still have the names from before ADR-031:

| Old name | Means |
|---|---|
| `sub-hub` | Coordinator |
| `hub` as a profile of `nettrades-setup.sh`, `--hub-host`, `HUB_BIND_IP` | Coordinator, not the HUB |
| `spoke` | GPU worker |
| `install-spoke.sh` | `install-node.sh` |
| `configure-hub-for-spokes.sh` | `create-join-token.sh` |

## Tesla V100 (Volta) cards

Current vLLM images no longer support these cards. `scripts/deploy-v100-vllm.sh` starts a vLLM image that does, on the cards it finds:

```bash
VLLM_PORT=8001 ./scripts/deploy-v100-vllm.sh
```

`INFERENCE_ENGINE=vllm` in the environment of the installer does the same during the installation, with the model `deepseek-7b`. Without it llama.cpp uses the cards.

- The port must not be 8000, which is the Coordinator's API.
- The script makes a key when `DYNAMO_API_KEY` isn't set, and writes it to `~/.nettrades/dynamo-api-key` (mode 600). It names the file and never shows the key.
- To let the Coordinator use the engine, set `LLM_BASE_URL=http://<address of this computer>:8001/v1` and `DYNAMO_API_KEY` in `deploy/docker/.env`, then run `docker compose up -d langgraph-server` in `deploy/docker`. Inside the container, `localhost` is the container itself, so use the computer's address.

## When an installation stops

1. Read the last lines on the screen. The setup names the step that failed.
2. Correct the cause: usually disk space, the network, or a driver that needs a restart.
3. Run the same command again. Finished phases are skipped.

Don't edit `deploy/docker/.env` or start containers by hand to get past an error: the next run would meet it again. If the script is wrong, [open an issue](https://github.com/nettrades/nettrades-platform/issues).
