# NETTRADES Platform — Component Map

**Purpose:** Flat navigation aid. File → purpose. Model → module. Route →
handler. Find things fast without reading directory trees.

**Companion:** [architecture.md](docs/developer/architecture.md) for the
structure, this document for the map.

---

## 1. What the Coordinator keeps itself

Computers, clusters, WireGuard peers, notifications, keys and settings are in
the Coordinator's own database, `nettrades_infra`. The tables are
in `deploy/docker/migrations/nettrades_infra/`, and
[database-schema.md](docs/developer/database-schema.md) describes them.

---

## 2. `src/core/` — Map

| File | Purpose |
|---|---|
| `app.py` | FastAPI application. Lifespan starts the health monitor. `/nodes`, `/nodes/{id}/health` endpoints. |
| `supervisor.py` | LangGraph supervisor graph: `bridge_route` (chooses the inference track; the name is from a retired bridge), `classify`, `medical_screening`, `route`. |
| `scripts/lib/detect.py` + `scripts/vendor/*` | Installer-time hardware detection. Writes the hub manifest. Two-phase PCI/software probe. |
| `nettrades-node/internal/gpu` + `internal/worker` | Runtime NODE detection in the Go NODE daemon (ADR-047): `gpu` finds the GPUs (nvidia-smi, rocm-smi, sysfs, system_profiler); `worker` gives each GPU its own `rpc-server` port and device pinning, and the HSA override. |
| `node_health.py` | `NodeHealthMonitor` — asyncio, Prometheus metrics, hysteresis. |
| `agents/common.py`, `agents/asker.py` | What the agents share: reading from the connected business systems, and who asks. |
| `agents/recruitment_agent.py` | Compares the applicants for a position, without their names. |
| `agents/freelance_agent.py` | Describes who a project needs. |
| `agents/lead_gen_agent.py` | Says which open leads to talk to first. |
| `agents/gpu_management_agent.py` | The state of the organisation's computers, for administrators and operators. |
| `agents/gpu_marketplace_agent.py` | Says that renting GPUs isn't there yet. |
| `agents/ask_someone_agent.py` | An expert's earlier answer, and how to ask one. |
| `agents/good_answer_agent.py` | Says where to rate an answer. |
| `agents/vision_agent.py` | Multimodal + robotics sub-agent. |
| `agents/action_agent.py` | Robotic action sub-agent. |
| `middleware/metrics.py` | Prometheus metrics middleware. |
| `middleware/auth.py` | JWT auth middleware (unused in current deployment). |
| `security/prompt_injection.py` | Prompt-injection sanitization. |
| `routes/__init__.py` | Router registry. |
| `routes/health.py` | `/health`. |
| `routes/metrics.py` | `/metrics`. |
| `routes/invoke.py` | `/invoke` — main inference endpoint. |
| `routes/threads.py` | `/threads`, `/threads/{id}/state`, `/threads/{id}/runs`, `/runs`. |
| `routes/assistants.py` | `/assistants`. |
| `assistants.py`, `routes/studio.py` | Assistants that people build without code (migration 0061): versions, sharing, checks. |
| `workflow_format.py`, `workflow_runs.py`, `workflow_examples.py`, `routes/workflows.py` | Workflows (migration 0091): an assistant with steps. What the steps are, how LangGraph runs them in the background, and examples to begin with. The page is `launcher/workflow*.js`. |
| `routes/wireguard.py` | `/api/wireguard/*`: add, list and revoke WireGuard peers, the administrator's page, and the `[Peer]` text for the interface. |
| `wireguard_peers.py` | WireGuard peers in `nettrades_infra` (migrations 0015 and 0052), and what the server's program brings and gets. |
| `notifications.py`, `routes/notifications.py` | Notifications in `nettrades_infra` (migration 0016); `/notifications` for the signed-in principal. |
| `routes/_shared.py` | `get_graph()`, `record_metrics()`. |
| `training.py`, `training_examples.py`, `routes/training.py` | Trainings on the server: the examples, the orders and how far they are (migration 0084). |
| `learning.py` | The answers of experts as examples, whose they are, and who may ask a model that learned from them. |
| `comparison.py` | A new model beside the one in use: experts judge, and only a better one goes on. |
| `learning_rounds.py` | Training and comparing by itself, where an administrator turned it on. |
| `model_record.py` | What a trained model came from, as a page to keep. |
| `placement.py` | The AI Router: which model answers, on which engine. The graph and every agent ask a model with `placement.ask()`. |
| `engine_kinds.py` | What each kind of engine can do with models, in words for the administrator. |
| `tools/llm_factory.py` | The chat client for the Coordinator's own engine (`LLM_BASE_URL`), used by `placement.py`. |
| `tools/ros2_tools.py` | Reads a robot's ROS 2 topics and hands what it collected to a function of the caller. |
| `operational_mode.py` | The operational mode (100% Sovereign AI, Hybrid Mode, Cloud), stored in `nettrades_infra` and checked for every request that leaves. |
| `private_text.py` | Recognises keys, passwords, addresses and numbers of people by their form, for training, learning from experts and the web search. |
| `web_search.py` | Answers from the web, in a chat that holds nothing of the organisation ([Search the web](docs/user/web-search.md)). |

---

## 3. `nettrades-connectors/` — Map

The Connector Gateway, a container of its own that asks the organisation's business systems ([connector-architecture.md](docs/developer/connector-architecture.md)).

| Folder | Purpose |
|---|---|
| `gateway/` | The service: what may be asked, limits, errors |
| `adapters/` | One file for each kind of business system, and `web_search.py` for the services that search the web |

`nettrades-reader/` is the document reader, also a container of its own: it opens the PDF and office documents that people upload, and gives back their text ([documents.md](docs/developer/documents.md)).

---

## 4. Docker Compose Services

| Service | Container | Published port | Purpose |
|---|---|---|---|
| `traefik` | `docker-traefik-1` | 80, 443 | Reverse proxy |
| `postgres` | `docker-postgres-1` | internal 5432 | PostgreSQL 16 + pgvector |
| `postgres-exporter` | `docker-postgres-exporter-1` | internal 9187 | Prometheus metrics for Postgres |
| `valkey` | `valkey` | internal 6379 | In-memory store |
| `infra-migrate` | `infra-migrate` | — | Updates the databases at every start, then ends |
| `openbao`, `openbao-unseal` | the same | internal 8200 | Key vault, and its unsealing after a start |
| `keycloak` | `keycloak` | 127.0.0.1:8081 | Sign-in |
| `langgraph-server` | `langgraph-server` | 8000 | LangGraph supervisor |
| `nettrades-ui` | `nettrades-ui` | 3002 | First page, chat and administration |
| `dynamo` | `dynamo` | 8001 | NVIDIA Dynamo frontend |
| `llama-cpp` | `llama-cpp` | 8080 | Single-node llama.cpp |
| `llama-rpc-master` | `llama-rpc-master` | internal 8082, 8083 | Engine of the RPC cluster; idle until one is started |
| `prometheus` | `prometheus` | 9090 | Metrics |
| `alertmanager` | `alertmanager` | 127.0.0.1:9093 | Alerts |
| `asr`, `llama-asr` | the same | 127.0.0.1:9000, 127.0.0.1:8083 | Speech to text |
| `embedder` | `embedder` | — | llama.cpp with a small model that finds passages of documents by what they mean |
| `grafana` | `grafana` | 3001 | Dashboards |
| `node_exporter` | `node_exporter` | internal 9100 | System metrics |

---

## 5. Scripts

| File | Purpose |
|---|---|
| `scripts/nettrades-setup.sh` | Installs a Coordinator, a GPU worker or the development environment (phases 0–6) |
| `scripts/download-model.sh` | Downloads a model from Hugging Face or ModelScope, and checks its SHA-256 |
| `scripts/backup.sh` | Backup |
| `scripts/restore.sh` | Restore |
| `scripts/training-console.py` | The server's side of the page "Train a model" |
| `scripts/train.py`, `deploy/training/` | The command `nettrades train`, and what runs in its container: [Train a model](docs/user/train-a-model.md) |
| `scripts/wireguard-console.py` | The server's side of the page "Private network" (#626) |
| `scripts/wireguard-manager.sh` | WireGuard peers of its own on the host, for the command line |
| `scripts/install-node.sh` | Installs a GPU worker ([gpu-worker.md](docs/developer/gpu-worker.md)) |
| `scripts/status.sh`, `scripts/verify-deployment.sh`, `scripts/doctor.sh` | Is the installation healthy? One line per part, every check, every check with a fix |

---

## 6. Documentation Files

| File | What it holds |
|---|---|
| [docs/developer/overview.md](docs/developer/overview.md) | Which page answers which question. Start there. |
| [HANDOFF.md](docs/developer/HANDOFF.md) | How the work is organised, and the rules every change must keep |
| [DECISIONS.md](DECISIONS.md) | The architecture decisions (ADRs), each with its status |
| [STRATEGIC-ROADMAP.md](docs/developer/STRATEGIC-ROADMAP.md) | What is built next |
| [VERIFICATION.md](VERIFICATION.md) | How to check that an installation works |
| [ENVIRONMENT.md](ENVIRONMENT.md) | The development environment |
| [README-AGENT.md](README-AGENT.md) | The operational manual for AI agents |
| [sitemap.md](sitemap.md) | Raw addresses of the documents |
| [GitHub Issues](https://github.com/nettrades/nettrades-platform/issues) | Faults and planned work |

---

## 7. Where to Find Things Fast

- **"How do agents ask a business system?"** → `common.read()` in
  `src/core/agents/common.py`, through `src/core/connections.py` and the
  Connector Gateway (`nettrades-connectors/`).
- **"How does a computer join?"** → `POST /nodes/enrol` in `src/core/app.py`
  and `src/core/node_enrolment.py`; its row in the node list is in
  `src/core/node_store.py`.
- **"Where does the health monitor run?"** → `src/core/node_health.py`,
  started in `src/core/app.py` lifespan.
- **"Which model answers, and on which engine?"** → `placement.py` (`plan()`), under the rule of `model_rules.py`.
- **"Where is the expert loop?"** → `reviews.py` (questions to experts), `knowledge.py`
  (their answers, found again) and `ratings.py` (good or bad) in `src/core/`.
- **"Where are the fairness checks?"** → `src/core/governance/fairness.py`.
