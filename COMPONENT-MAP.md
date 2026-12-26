# NETTRADES Platform — Component Map

**Purpose:** Flat navigation aid. File → purpose. Model → module. Route →
handler. Find things fast without reading directory trees.

**Companion:** [architecture.md](docs/developer/architecture.md) for the
structure, this document for the map.

---

## 1. Odoo modules

Odoo is an optional connector, and these modules leave the repository with it
(ADR-043, #269). `scripts/lib/odoo-modules.sh` says which of them are
installed.

| Module | Installed | Primary models |
|---|---|---|
| `nettrades_core` | by default | `nettrades.field`, `nettrades.secrets`, `nettrades.vote` |
| `nettrades_queue` | by default | (adapter over `queue_job`) |
| `nettrades_notifications` | by default | `user.notification` |
| `nettrades_llm_config` | by default | `nettrades.llm.company.config` |
| `nettrades_gpu_admin` | by default | `gpu.cluster`, `gpu.node`, `gpu.cluster.subnet`, `gpu.credit`, `gpu.pricing`, `gpu.registration.token`, `gpu.sharing.schedule`, `gpu.token.economics`, `multimodal.config` |
| `nettrades_wireguard` | by default | `wireguard.peer` |
| `nettrades_onboarding` | by default | (onboarding flows) |
| `nettrades_ask_someone` | only with `--with-parked` | `expert.session`, `expert.agreement`, `escrow.hold`, `ask.someone.config` |
| `nettrades_good_answer` | only with `--with-parked` | `good.answer.vote`, `user.field.reputation`, `qualified.professional`, `ft.dataset`, `ft.training.job`, `llm.feedback` |
| `nettrades_fairness` | only with `--with-parked` | `nettrades.fairness.config`, `nettrades.fairness.field.config`, `nettrades.fairness.audit`, `nettrades.fairness.flag`, `nettrades.fairness.evaluator`, `nettrades.fairness.metrics` |
| `nettrades_data_collection` | only with `--with-parked` | `data.episode`, `data.annotation`, `data.feedback`, `data.metric`, `data.edge_case`, `data.collector`, `simulation.dataset` |
| `nettrades_self_improving` | only with `--with-parked` | `trigger.config`, `trigger.event`, `training.pipeline`, `loop.cycle`, `loop.orchestrator`, `self.improving.config` |
| `nettrades_bridge` | never (retired) | `nettrades.bridge.config`, `nettrades.bridge.company.config`, `nettrades.bridge.routing` |

The parked modules are the prototype of the expert loop, frozen as a
reference (ADR-039). The loop is rebuilt on the Coordinator (#238, #239).

---

## 2. What the Coordinator keeps itself

Computers, clusters, WireGuard peers, notifications, keys and settings are in
the Coordinator's own database, `nettrades_infra`, not in Odoo. The tables are
in `deploy/docker/migrations/nettrades_infra/`, and
[database-schema.md](docs/developer/database-schema.md) describes them.

---

## 3. `src/core/` — Map

| File | Purpose |
|---|---|
| `app.py` | FastAPI application. Lifespan starts the health monitor. `/nodes`, `/nodes/{id}/health` endpoints. |
| `supervisor.py` | LangGraph supervisor graph: `bridge_route` (chooses the inference track; the name is from a retired bridge), `classify`, `medical_screening`, `route`, `post_process`. |
| `scripts/lib/detect.py` + `scripts/vendor/*` | Installer-time hardware detection. Writes the hub manifest. Two-phase PCI/software probe. |
| `nettrades-node/internal/gpu` + `internal/worker` | Runtime NODE detection in the Go NODE daemon (ADR-047): `gpu` finds the GPUs (nvidia-smi, rocm-smi, sysfs, system_profiler); `worker` gives each GPU its own `rpc-server` port and device pinning, and the HSA override. |
| `node_health.py` | `NodeHealthMonitor` — asyncio, Prometheus metrics, hysteresis. |
| `self_improving_integration.py` | `SelfImprovingService` — writes episodes to `data.episode` via proxy. |
| `discovery/gpu_scanner.py` | Subnet scan for GPU discovery. **Written as Odoo `AbstractModel` — needs restructuring.** |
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
| `routes/wireguard.py` | `/api/wireguard/*`: add, list and revoke WireGuard peers, and the `[Peer]` text for the interface. |
| `wireguard_peers.py` | WireGuard peers in `nettrades_infra` (migration 0015). |
| `notifications.py`, `routes/notifications.py` | Notifications in `nettrades_infra` (migration 0016); `/notifications` for the signed-in principal. |
| `routes/_shared.py` | `get_graph()`, `record_metrics()`. |
| `placement.py` | The AI Router: which model answers, on which engine. The graph and every agent ask a model with `placement.ask()`. |
| `engine_kinds.py` | What each kind of engine can do with models, in words for the administrator. |
| `tools/llm_factory.py` | The chat client for the Coordinator's own engine (`LLM_BASE_URL`), used by `placement.py`. |
| `tools/ros2_tools.py` | ROS2 telemetry. **Uses `self.env` outside a model — needs restructuring.** |
| `odoo_proxy/main.py` | FastAPI proxy. **Whitelist not enforced in `/jsonrpc`.** |
| `odoo_proxy/auth.py` | `/auth/login`, `/auth/logout`, `/auth/status`. Sessions are kept in Valkey for 24 hours. |
| `odoo_proxy/requirements.txt` | Dependencies. |
| `operational_mode.py` | The operational mode (100% Sovereign AI, Hybrid Mode, Cloud), stored in `nettrades_infra` and checked for every request that leaves. |

---

## 4. `src/core/odoo_proxy/connectors/` — Map

| File | Purpose |
|---|---|
| `__init__.py` | Exports `AbstractConnector`, `ConnectorRegistry`, and the concrete connectors |
| `base.py` | `AbstractConnector` — the interface all connectors implement |
| `registry.py` | `ConnectorRegistry` — resolves connector classes by name |
| `exceptions.py` | `ConnectorError`, `ConnectorNotFoundError`, `ConnectorAuthenticationError`, `ConnectorConnectionError` |
| `odoo.py` | `OdooConnector` — JSON-RPC to Odoo via the proxy |
| `salesforce.py` | `SalesforceConnector` — OAuth 2.0, SOQL. **Incomplete.** |
| `sap.py` | `SAPConnector` — stub. |

---

## 5. Docker Compose Services

| Service | Container | Published port | Purpose |
|---|---|---|---|
| `traefik` | `docker-traefik-1` | 80, 443 | Reverse proxy |
| `postgres` | `docker-postgres-1` | internal 5432 | PostgreSQL 16 + pgvector |
| `postgres-exporter` | `docker-postgres-exporter-1` | internal 9187 | Prometheus metrics for Postgres |
| `valkey` | `valkey` | internal 6379 | In-memory store |
| `infra-migrate` | `infra-migrate` | — | Updates the databases at every start, then ends |
| `openbao`, `openbao-unseal` | the same | internal 8200 | Key vault, and its unsealing after a start |
| `keycloak` | `keycloak` | 127.0.0.1:8081 | Sign-in |
| `odoo` | `odoo` | 8069 | Odoo CE 19 |
| `langgraph-server` | `langgraph-server` | 8000 | LangGraph supervisor |
| `nettrades-ui` | `nettrades-ui` | 3002 | First page, chat and administration |
| `odoo-proxy` | `odoo-proxy` | 8090 | Enterprise Gateway |
| `dynamo` | `dynamo` | 8001 | NVIDIA Dynamo frontend |
| `llama-cpp` | `llama-cpp` | 8080 | Single-node llama.cpp |
| `llama-rpc-master` | `llama-rpc-master` | internal 8082, 8083 | Engine of the RPC cluster; idle until one is started |
| `self-improving` | `self-improving` | (profile) | Unsloth training |
| `prometheus` | `prometheus` | 9090 | Metrics |
| `alertmanager` | `alertmanager` | 127.0.0.1:9093 | Alerts |
| `asr`, `llama-asr` | the same | 127.0.0.1:9000, 127.0.0.1:8083 | Speech to text |
| `grafana` | `grafana` | 3001 | Dashboards |
| `node_exporter` | `node_exporter` | internal 9100 | System metrics |

---

## 6. Scripts

| File | Purpose |
|---|---|
| `scripts/nettrades-setup.sh` | Installs a Coordinator, a GPU worker or the development environment (phases 0–6) |
| `scripts/prepare-odoo-addons.sh` | Copies modules to build context; validates manifests |
| `scripts/install-modules.sh` | Installs modules one at a time in dependency order |
| `scripts/audit-views.py` | Scans views for field-reference errors |
| `scripts/smoke-test-module.sh` | Runtime smoke test for a module |
| `scripts/download-model.sh` | Downloads a model from Hugging Face or ModelScope, and checks its SHA-256 |
| `scripts/backup.sh` | Backup |
| `scripts/restore.sh` | Restore |
| `scripts/wireguard-manager.sh` | WireGuard peer management on the host |
| `scripts/install-spoke.sh` | Installs a GPU worker ([gpu-worker.md](docs/developer/gpu-worker.md)) |
| `scripts/status.sh`, `scripts/verify-deployment.sh`, `scripts/doctor.sh` | Is the installation healthy? One line per part, every check, every check with a fix |

---

## 7. Documentation Files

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

## 8. Where to Find Things Fast

- **"How do agents ask a business system?"** → `common.read()` in
  `src/core/agents/common.py`, through `src/core/connections.py` and the
  Connector Gateway (`nettrades-connectors/`).
- **"Where is the model whitelist?"** → `src/core/odoo_proxy/main.py`,
  `ALLOWED_MODELS` set.
- **"How does a computer join?"** → `POST /nodes/enrol` in `src/core/app.py`
  and `src/core/node_enrolment.py`; its row in the node list is in
  `src/core/node_store.py`.
- **"Where does the health monitor run?"** → `src/core/node_health.py`,
  started in `src/core/app.py` lifespan.
- **"Which model answers, and on which engine?"** → `placement.py` (`plan()`), under the rule of `model_rules.py`.
- **"Where is the self-improving loop?"** → `odoo-modules/nettrades_self_improving/`,
  primarily `models/loop_orchestrator.py`.
- **"Where does the fairness module integrate with episodes?"** →
  `nettrades_fairness/models/fairness_evaluator.py`, `_store_evaluation()`
  writes `fairness_score` to `data.episode`.
- **"Where is the training pipeline?"** → `nettrades_self_improving/models/training_pipeline.py`,
  `create_dataset()` and `submit_training_job()`.