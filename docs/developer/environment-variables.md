
---

## 4. `docs/developer/environment-variables.md` — full replacement

Comprehensive, with the correct secret model (OS keychain / OpenBao / Hub-account), three tiers, and odoo-proxy still first-class.

```markdown
# Environment Variables Reference

**Three tiers. Three secret stores.**

| Tier | Secrets live in | `.env` used for |
| :--- | :--- | :--- |
| **Node** | OS keychain (DPAPI / macOS Keychain / Secret Service) | Non-secret config only |
| **Coordinator** | OpenBao (ADR-020) with 4-value bootstrap `.env` (ADR-022) | Bootstrap + non-secret config |
| **Hub** | Hub-managed (nettrades.ai account) | Not applicable to self-hosted installs |

If you are looking for `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `ODOO_PASSWORD`,
or `WIREGUARD_PRIVATE_KEY`: they are in the OS keychain (Node) or OpenBao
(Coordinator). They are **never** in `.env`.

---

## How to use this reference

| Column | Meaning |
| :--- | :--- |
| Variable | Name as read by the code |
| Default | Default if unset |
| Required | ✅ = must be set for the component to start |
| Used by | Which service(s) read it |

---

## 1. Node tier (desktop, zero-Docker)

The Node reads secrets from the OS keychain. The following variables are
read from the process environment (set by the Launcher) or from a local
`~/.nettrades/node.toml` config file. **None are secrets.**

| Variable | Purpose | Default | Required | Used by |
| :--- | :--- | :--- | :--- | :--- |
| `NETTRADES_MODE` | `local` or `coordinator` | `local` | ✅ | Launcher |
| `NETTRADES_COORDINATOR_URL` | URL when in `coordinator` mode | — | required in `coordinator` mode | Launcher |
| `NETTRADES_LOCAL_DB` | SQLite path | `~/.nettrades/node.db` | ⚠️ | Launcher |
| `NETTRADES_UI_PORT` | Local UI port | `3002` | ⚠️ | Launcher |
| `NETTRADES_MODELS_DIR` | Model cache directory | `~/.nettrades/models` | ⚠️ | Inference binaries |
| `NETTRADES_LOG_LEVEL` | Log level | `info` | ⚠️ | Launcher |

### Node secrets — **OS keychain only**

| Secret | Keychain entry | Notes |
| :--- | :--- | :--- |
| Provider API keys | `nettrades.provider.<name>` | One entry per provider |
| WireGuard private key | `nettrades.wireguard.private` | Written with `0600` before use |
| Coordinator API key | `nettrades.coordinator.api_key` | Issued by Coordinator on join |
| Hub session token | `nettrades.hub.session` | Issued by Hub on sign-in |

---

## 2. Coordinator tier (enterprise, Docker)

### 2.1 Bootstrap `.env` — exactly four values (ADR-022)

| Variable | Purpose | Required |
| :--- | :--- | :--- |
| `POSTGRES_PASSWORD` | PostgreSQL superuser password (read by the `postgres` container before OpenBao is up) | ✅ |
| `OPENBAO_UNSEAL_KEY` | OpenBao unseal key (read by the `openbao` container's bootstrap script) | ✅ |
| `DOMAIN` | The web address: a public domain name, this computer's IP address or `localhost`. The installation asks for it; `--domain=ADDRESS` changes it | ✅ |
| `ADMIN_EMAIL` | Let's Encrypt registration for a public domain name, and the first administrator's account | ✅ |

Everything else the Coordinator needs lives in **OpenBao** and is injected
into containers at runtime via AppRole (Phase 3) or a scoped token (current).

### 2.2 OpenBao-managed secrets

| Path | Contents | Read by |
| :--- | :--- | :--- |
| `secret/nettrades/db/infra_dsn` | PostgreSQL DSN for `nettrades_infra` | `src/core/` |
| `secret/nettrades/db/checkpoint_dsn` | PostgreSQL DSN for `checkpoints` | `langgraph-server` |
| `secret/nettrades-providers/<name>` | A registered inference provider's API key (ADR-045); its endpoint and models are in `nettrades_infra` | `src/core/inference_providers.py` |
| `secret/nettrades-connections/<name>/access`, `…/rules` | The address and credential of a connected [business system](connector-architecture.md), and what may be asked of it. The Coordinator writes them and can't read them | `connector-gateway` |
| `secret/nettrades/connectors/odoo` | `odoo-proxy` API key (`PROXY_API_KEY`) | `src/core/`, `nettrades-ui` |
| `secret/nettrades/langgraph/api_key` | `LANGGRAPH_API_KEY` | `src/core/app.py` |
| `secret/nettrades/wireguard/*` | WireGuard mesh keys | `wireguard` container |

`LANGGRAPH_API_KEY` is generated on first Coordinator start. `PROXY_API_KEY`
is generated on first Coordinator start. They are **not** the same value.

### 2.3 Coordinator env vars (non-secret)

| Variable | Purpose | Default | Used by |
| :--- | :--- | :--- | :--- |
| `ENVIRONMENT` | `development` / `production` | `development` | All |
| `LOG_LEVEL` | Log level | `info` (prod: `warn`) | All |
| `DOMAIN` | Public domain | — | Traefik, UI |
| `ADMIN_EMAIL` | Let's Encrypt e-mail, and the first administrator's account | — | Traefik, `init-keycloak.sh` |
| `NETTRADES_ID_HOST` | Host of the sign-in pages; set with `DOMAIN` ([details](identity.md#the-address-of-the-sign-in-pages)) | `id.DOMAIN` | Traefik, Keycloak, UI, `src/core/` |
| `ALLOW_EXTERNAL_API_FALLBACK` | Allow fallback to external LLM APIs | **`false`** (Invariant #2) | `src/core/` |
| `MAX_CONCURRENT_AGENTS` | Agent concurrency cap | `32` | FastAPI |
| `HEARTBEAT_TIMEOUT_SECONDS` | Mark node unhealthy after N s | `30` | `node_health` |
| `USE_UV` | Use `uv` for Python installs | `true` | setup scripts |
| `NETTRADES_TENANT_NAME` | Name of this Coordinator's tenant, set when it is created at first start; later changes don't rename it | empty | `src/core/tenancy.py` |
| `NETTRADES_DB_PASSWORD_FILE` | File with the database password of `nettrades_app` (#262); `INFRA_DATABASE_URL` and `CHECKPOINT_DATABASE_URL` then name the role without a password | `/run/db/nettrades_app_password` in compose | `src/core/db.py`, `infra-migrate` |
| `NETTRADES_OIDC_ISSUER` | Keycloak realm URL that issues access tokens (#261); https, or http only for localhost. Unset: the API accepts the service key only | `https://id.${DOMAIN}/realms/nettrades` in compose | `src/core/identity/tokens.py` |
| `NETTRADES_OIDC_AUDIENCE` | Audience access tokens must carry; required with the issuer | `nettrades-api` in compose | `src/core/identity/tokens.py` |
| `NETTRADES_OIDC_JWKS_URL` | Where the realm's signing keys are fetched, if not the issuer's public URL | `http://keycloak:8080/realms/nettrades/protocol/openid-connect/certs` in compose | `src/core/identity/tokens.py` |
| `MIGRATIONS_KEYCLOAK_DATABASE_URL` | Keycloak's database, with the bootstrap account; infra-migrate creates it and its role (#261) | set in compose | `src/core/schema_migrate.py`, `src/core/db_roles.py` |
| `NETTRADES_KEYCLOAK_DB_PASSWORD_FILE` | File with the password of `nettrades_keycloak`, generated once (0600) | `/run/keycloak-db/keycloak_db_password` in compose | `infra-migrate`, `keycloak` |
| `NETTRADES_KEYCLOAK_DB_PASSWORD_OWNER` | `uid:gid` the password file is handed to (the keycloak image's user) | `1000:0` in compose | `src/core/schema_migrate.py` |
| `KEYCLOAK_ADMIN_PORT` | Host port of Keycloak's admin console, bound to 127.0.0.1 only | `8081` | `docker-compose.yaml` |
| `LLAMA_ASR_HOST_PORT` | Host port of the speech-to-text server, bound to 127.0.0.1 only, for debugging; the `asr` service reaches it inside the network on 8081 | `8083` | `docker-compose.yaml` |
| `NETTRADES_LOCAL_QUEUE_TARGET` | Requests in flight on the NODEs (per service replica) from which they count as busy, so the [AI Router](ai-router.md) sends further requests to a registered data-centre engine first (#250); a positive whole number, or the service does not start | `4` | `src/core/placement.py` |
| `NETTRADES_LOCAL_MODELS` | Models the NODEs serve, comma-separated; a request for another model goes to a registered engine (#250). Unset: the service asks the NODEs' engine every five seconds (`GET /v1/models`); until it answers, `MODEL_NAME` counts. Set it only if the engine can't list its models | empty | `src/core/placement.py` |
| `NETTRADES_DEFAULT_MODEL` | The model a request uses when it names none, so any engine that has it can answer (#250). `auto` lets the router choose. Unset: the model of the [RPC cluster](rpc-clusters.md) that is started, or else the one the NODEs have loaded. The administrator's [rule](model-rules.md) comes first | empty | `src/core/placement.py` |
| `NETTRADES_MAX_CHAT_BODY_MB` | The largest request that the [inference API](inference-api.md) takes, in MB. Pictures are base64 text in the request, a third larger than the file (#447) | `32` | `src/core/inference_api.py` |
| `MAX_REQUEST_BODY_BYTES` | The largest request of the other routes, in bytes | `262144` | `src/core/security/prompt_injection.py` |

### 2.4 Inference engine env vars

| Variable | Purpose | Default | Used by |
| :--- | :--- | :--- | :--- |
| `DYNAMO_API_KEY` | NVIDIA Dynamo auth | — | `dynamo`, `langgraph` |
| `LLM_BASE_URL` | Primary inference endpoint | `http://dynamo:8000/v1` | `src/core/` |
| `MODEL_NAME` | The model the engine is started with, and the name it serves it under | `fanar-9b` in compose | `llama-cpp`, `dynamo`, `vllm`, `langgraph-server` |
| `VLLM_BASE_URL` | vLLM endpoint (second priority) | — | inference tools |
| `VLLM_API_KEY` | vLLM auth | `dummy` | inference tools |
| `VLLM_TARGET_DEVICE` | `cuda` / `cpu` | `cuda` | vLLM |
| `LLAMA_API_KEY` | llama.cpp auth | `dummy` | inference tools |
| `LLAMA_SERVER_MODEL` | Default GGUF path | — | llama.cpp |
| `LLAMA_SERVER_PORT` | llama.cpp port | `8080` | llama.cpp |
| `LLM_MODEL` | Model used by LangGraph agents | `deepseek-r1:1.5b` | LangGraph agents |

### 2.5 Connector env vars

| Variable | Purpose | Default | Used by |
| :--- | :--- | :--- | :--- |
| `ODOO_URL` | Odoo URL | `http://odoo:8069` | `odoo-proxy` |
| `ODOO_DB` | Odoo database name | `odoo` | `odoo-proxy` |
| `ODOO_USER`, `ODOO_PASSWORD` | Inside the containers: the service user's (`nettrades-service`) UID and password, mapped by `docker-compose.yaml` from `NETTRADES_SERVICE_UID` and `NETTRADES_SERVICE_PASSWORD`. Never the administrator: UIDs 1 and 2 are refused, and without the service user the Odoo calls answer 503 | empty until `configure-odoo-admin.sh` creates the service user | `langgraph-server`, `odoo-proxy` |
| `ODOO_API_KEY` | Service user API key (**OpenBao**) | — | `odoo-proxy` |
| `PROXY_API_KEY` | API key for callers of `odoo-proxy` (**OpenBao**) | — | `src/core/`, `nettrades-ui` |
| `ODOO_PROXY_URL` | Proxy URL | `http://odoo-proxy:8080` | LangGraph, UI |
| `USE_ODOO_PROXY` | Use `odoo-proxy` (default fast path) | `true` | LangGraph |

The [Connector Gateway](connector-architecture.md) needs no setting: an administrator connects the systems on the screen. These are set in `docker-compose.yaml`:

| Variable | Purpose | Value | Used by |
| :--- | :--- | :--- | :--- |
| `NETTRADES_GATEWAY_URL` | Where the gateway is | `http://connector-gateway:8080` | `langgraph-server` |
| `NETTRADES_GATEWAY_KEY_FILE`, `GATEWAY_KEY_FILE` | File with the key that opens the gateway, made by `init-openbao.sh` | `/run/gateway/key` | `langgraph-server`, `connector-gateway` |
| `OPENBAO_TOKEN_FILE` | File with the gateway's own OpenBao token | `/run/connectors/openbao_token` | `connector-gateway` |

### 2.6 Hub federation env vars (optional)

Set only when this Coordinator is federating with nettrades.ai.

| Variable | Purpose | Default | Used by |
| :--- | :--- | :--- | :--- |
| `NETTRADES_HUB_URL` | Hub API endpoint | `https://api.nettrades.ai` | Planned: `src/core/federation` (M5) |
| `NETTRADES_HUB_API_KEY` | Hub-issued tenant API key (**OpenBao**) | — | Planned: `src/core/federation` (M5) |
| `NETTRADES_HUB_MODE` | `off` / `marketplace` / `full` | `off` | Planned: `src/core/federation` (M5) |

`off` = no federation. `marketplace` = publish GPU inventory + receive jobs.
`full` = also route Ask Someone / Job Matching traffic through Hub.

### 2.7 Observability

| Variable | Purpose | Default | Used by |
| :--- | :--- | :--- | :--- |
| `GRAFANA_PASSWORD` | Grafana admin (**OpenBao**) | — | Grafana |
| `PROMETHEUS_URL` | Prometheus URL | `http://prometheus:9090` | Grafana |
| `LOG_LEVEL` | Log level | `info` | All |
| `NETTRADES_JOB_SLOTS` | How many [background jobs](background-jobs.md) one replica does at a time (0–100; 0: none) | `4` | `jobs.py` |
| `NETTRADES_FILES_DIR` | The folder of the [file store](files.md), a volume. Empty: no file store | `/app/files` in Compose | `file_store.py` |
| `NETTRADES_FILE_SCANNER` | The malware scanner for uploads (clamd), as host:port. Empty: uploads are not scanned | empty | `files.py` |
| `NETTRADES_SCAN_MAX_MB` | The largest file the `clamav` service checks; larger ones are refused | `512` | `docker-compose.yaml` |
| `NETTRADES_CLAMAV_MIRROR` | Where the `clamav` service gets its signatures | `database.clamav.net` | `docker-compose.yaml` |

### 2.8 WireGuard (when Coordinator runs a mesh)

| Variable | Purpose | Default | Used by |
| :--- | :--- | :--- | :--- |
| `WIREGUARD_LISTEN_PORT` | UDP listen port | `51820` | WireGuard |
| `WIREGUARD_MESH_SUBNET` | Mesh CIDR | `10.100.0.0/24` | WireGuard |
| `WG_ADMIN_PORT` | Admin VPN port | `51821` | WireGuard |
| `WG_ADMIN_SUBNET` | Admin VPN CIDR | `10.10.10.0/24` | WireGuard |
| `WG_ADMIN_SERVER_IP` | Admin VPN server IP | `10.10.10.1` | WireGuard |
| `NETTRADES_WG_SUBNET` | The subnet the Coordinator gives peer addresses from: a private IPv4 network, /16 to /30. Keep it equal to `WG_ADMIN_SUBNET` | `10.10.10.0/24` | `wireguard_peers.py` |
| `NETTRADES_WG_SERVER_ADDRESS` | The interface's own address, never given to a peer. Keep it equal to `WG_ADMIN_SERVER_IP` | the subnet's first address | `wireguard_peers.py` |
| `NETTRADES_WG_SERVER_PUBLIC_KEY` | The interface's public key, returned to a new peer so it can set up its side | — | `wireguard_peers.py` |
| `NETTRADES_WG_ENDPOINT` | The `host:port` peers connect to, returned to a new peer | — | `wireguard_peers.py` |

Keys themselves are in OpenBao (`secret/nettrades/wireguard/*`) or the Node
keychain — **not** here.

### 2.9 Feature flags

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `FEATURE_CORE` | Core features | `true` |
| `FEATURE_GPU_MARKETPLACE` | GPU marketplace | `true` |
| `FEATURE_GPU_ADMIN` | GPU administration | `true` |
| `FEATURE_CONNECTORS` | Connector layer | `true` |
| `FEATURE_GOOD_ANSWER` | Good Answer | `true` |
| `FEATURE_SELF_IMPROVING` | Self-improving loop | `true` |
| `FEATURE_TRAINING` | Training pipeline | `true` |
| `FEATURE_ASK_SOMEONE` | Ask Someone (Hub-routed) | `false` |
| `FEATURE_JOB_MATCHING` | Job Matching (Hub-routed) | `false` |
| `FEATURE_FEDERATION` | Hub federation | `false` |

---

## 3. Hub tier (nettrades.ai — managed SaaS)

The Hub is not self-hosted. Participants authenticate to it with an account
API key; the key is stored in the Node keychain or the Coordinator's OpenBao.
There are no Hub env vars in self-hosted installs beyond the three federation
variables in §2.6.

---

## 4. Deployment-specific

| Variable | Purpose | Default | Used by |
| :--- | :--- | :--- | :--- |
| `USE_UV` | Use `uv` for Python installs | `true` | setup scripts |

---

## 5. Deprecated variables (do not add to new code)

| Variable | Status |
| :--- | :--- |
| `NODE_LEGACY_HEARTBEAT`, `LANGGRAPH_HEARTBEAT_SECRET` | **Removed** (#322, ADR-047): the Coordinator accepts only signed heartbeats from enrolled NODEs. Delete them from `.env`. |
| `ADMIN_PASSWORD` | Renamed `DB_MANAGER_UI_PASSWORD` (BUG-055/056) |
| `ODOO_MASTER_PASSWORD` | Renamed `DB_MANAGER_UI_PASSWORD` |
| `HUB_MANIFEST_PATH` | Superseded by `nettrades_rpc_cluster` (Phase 1) |
| `BRIDGE_MODE` | Renamed `USE_ODOO_PROXY` |
| `NETTRADES_BRAIN_MODE` | Superseded by `NETTRADES_HUB_MODE` |
| `FORGEJO_DB_PASSWORD` | Retired (Forgejo out of default stack) |
| `FEATURE_BRIDGE` / `FEATURE_ROUTER` | Renamed `FEATURE_CONNECTORS` |

---

## 6. Security rules

1. **Never commit `.env`.** It is in `.gitignore`.
2. **Node secrets are in the OS keychain**, full stop. No `.env` fallback.
3. **Coordinator bootstrap `.env` has exactly four values** (ADR-022). If you
   are tempted to add a fifth, it belongs in OpenBao.
4. **Rotate `PROXY_API_KEY` and `LANGGRAPH_API_KEY` independently.** They are
   not the same value and must not be rotated together.
5. **`ALLOW_EXTERNAL_API_FALLBACK` is `false` by default.** Enabling it is a
   per-tenant admin action, not an env change.

---

## 7. Generating secure values

```bash
# PostgreSQL password (24 chars)
openssl rand -base64 24 | tr -d '+/=' | cut -c1-24

# API key (48 chars)
openssl rand -base64 48 | tr -d '+/=' | cut -c1-48

# WireGuard keypair
wg genkey | tee private.key | wg pubkey > public.key
```

## 8. Example files


Coordinator bootstrap .env (the only .env you edit)

```bash

POSTGRES_PASSWORD=<generated>
OPENBAO_UNSEAL_KEY=<generated, store separately>
DOMAIN=nettrades.your-domain.com
ADMIN_EMAIL=admin@your-domain.com
```

Everything else — seeded into OpenBao on first start
```bash

# After `docker compose up -d`, the bootstrap script writes:
#   secret/nettrades/db/infra_dsn
#   secret/nettrades/db/checkpoint_dsn
#   secret/nettrades/langgraph/api_key        (generated)
#   secret/nettrades/connectors/odoo          (PROXY_API_KEY generated)
#   secret/nettrades/providers/*              (operator supplies)
#   secret/nettrades/wireguard/*              (generated)
```

Use bao kv put to add provider keys after first boot:

```bash

docker compose exec openbao bao kv put secret/nettrades/providers/openai api_key=sk-...
```

### Next Steps

* (Connector Architecture)[connector-architecture.md]

* (Database Schema)[database-schema.md]

* (API Reference)[api-reference.md]

* (Troubleshooting)[troubleshooting].md


