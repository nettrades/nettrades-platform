# Environment Variables

What the installation reads from `deploy/docker/.env`, and what each name does. **You rarely need this page.** The installation writes the file, makes the passwords and asks for the web address. Most behaviour is set on the screens instead: [settings](settings-and-retention.md), [which model answers](model-rules.md), [people](identity.md), [connections](../user/business-systems.md).

- Change a line, then run `cd deploy/docker && docker compose up -d`. Only the services it concerns start again.
- Keep the file to yourself: it holds passwords. It is never part of the repository.
- A name that isn't in `.env` has its default. `deploy/docker/.env.example` is the template.

## Where secrets are

| Where | What |
|---|---|
| **OpenBao** (Coordinator) | Keys of inference engines and of connected business systems, and the keys that protect uploaded files. An administrator enters them on the screen; nobody reads them back |
| `deploy/docker/secrets/` | Files that one service each may read: the database passwords, OpenBao's unseal keys, the NODE authority. The [recovery kit](backup-and-restore.md#recovery-kit) keeps a copy |
| `deploy/docker/.env` | The passwords of the services themselves (below) |
| **Keychain of the operating system** (NODE) | What the Launcher stores on a person's computer |

## The address and the first administrator

| Name | What it does | Default |
|---|---|---|
| `DOMAIN` | The web address: a public domain name, an IP address of this computer, or `localhost`. Change it with `./scripts/nettrades-setup.sh coordinator --domain=ADDRESS` | asked for |
| `WEB_BIND_IP` | The address of this computer on which the web address answers (ports 80 and 443). Set one when the computer has several and another program uses these ports on one of them | every address |
| `ADMIN_EMAIL` | The first administrator's account, and the e-mail address for Let's Encrypt | asked for |
| `NETTRADES_ID_HOST` | Host of the sign-in pages; set together with `DOMAIN` ([details](identity.md#the-address-of-the-sign-in-pages)) | `id.DOMAIN` |
| `NETTRADES_MONITORING_ON_WEB` | `true` gives Grafana and Prometheus an address on the web ([details](monitoring.md)) | empty: only on the server itself |
| `ENVIRONMENT` | `production` or `development`. In production, `DISABLE_AUTH=true` is refused and updating asks before it stops the services | `development` |

## Passwords and keys

The installation makes all of them. `./scripts/nettrades-setup.sh coordinator --regenerate-secrets` fills in what is empty or still has the template's value.

| Name | What it does |
|---|---|
| `POSTGRES_PASSWORD` | PostgreSQL's administrator. [How to change it](faq.md#how-do-i-change-the-database-password) |
| `LANGGRAPH_API_KEY` | The service key of the Coordinator's API, for its own services. Programs use [application keys](application-keys.md) |
| `UI_API_KEY` | The key with which the web pages ask the speech-to-text service |
| `SESSION_SECRET` | Signs the web session, 32 characters or more. Without it, everyone signs in again after a restart |
| `GRAFANA_PASSWORD`, `PROMETHEUS_PASSWORD` | Sign-in to Prometheus, and to Grafana when Keycloak is away (name `admin`) |
| `DYNAMO_API_KEY` | The key of the engine at `LLM_BASE_URL` |

## Who may use it

| Name | What it does | Default |
|---|---|---|
| `AUTH_ENABLED` | `true`: each visitor of the web pages signs in | `false` |
| `ALLOW_ANONYMOUS_UI` | `false`: without `AUTH_ENABLED`, only this computer may use the web pages. `true` lets in anyone who reaches them, for a demonstration only | `false` |
| `DISABLE_AUTH` | `true`: the API asks for no key. Refused in production | `false` |
| `COOKIE_SECURE` | Empty: decided by the address. `true` or `false` forces it | empty |
| `MAX_UPLOAD_BYTES` | The largest file the chat takes | 10 MiB |

## Network

| Name | What it does | Default |
|---|---|---|
| `HUB_BIND_IP` | The address on which NODEs and GPU workers reach the Coordinator (ports 8443 and 8000): this computer's address in the private network or in WireGuard. Never `0.0.0.0` | `127.0.0.1` |
| `NODE_TLS_NAMES` | More addresses or host names for the certificate of port 8443, comma-separated | empty |
| `KEYCLOAK_ADMIN_PORT` | Port of Keycloak's own console, on this computer only | `8081` |
| `LLAMA_ASR_HOST_PORT` | Port of the speech-to-text engine, on this computer only | `8083` |

The Coordinator takes these from the [WireGuard](wireguard.md) interface of the server by itself. To set others, add them to the `environment` of `langgraph-server`:

| Name | What it does | Default |
|---|---|---|
| `NETTRADES_WG_SUBNET` | The addresses given to peers: a private IPv4 network, /16 to /30 | the interface's network, or `10.10.10.0/24` |
| `NETTRADES_WG_SERVER_ADDRESS` | The server's own address, never given to a peer | the interface's, or the first of the subnet |
| `NETTRADES_WG_SERVER_PUBLIC_KEY`, `NETTRADES_WG_ENDPOINT` | The server's public key and its `host:port`, which a new peer is told | the interface's key, and `DOMAIN` with its port |
| `NETTRADES_WG_NODES_SUBNET` | The [network for NODEs and GPU workers](wireguard.md#a-network-of-their-own-for-nodes-and-gpu-workers): a private IPv4 network, /16 to /30, apart from the one above | `10.100.0.0/16` |

## Modules

| Name | What it does | Default |
|---|---|---|
| `COMPOSE_PROFILES` | The [modules](modules.md) that are on, with commas between them. `nettrades modules` changes it | all but `scanner` |

## Models and the AI Router

| Name | What it does | Default |
|---|---|---|
| `LLM_BASE_URL` | The engine that comes with the installation. Phase 6 sets it | `http://llama-cpp:8080/v1` |
| `MODEL_NAME`, `MODEL_FILE` | The model it starts with: the name it answers to, and its file in `deploy/docker/dynamo-data/models` | the best one of our catalogue for this computer (`scripts/choose-model.py`) |
| `MODEL_SIZE_BYTES` | Size of the model on a data-centre engine, compared with the memory there | the size of the model that was chosen |
| `INFERENCE_ENGINE` | `auto` is llama.cpp, on the graphics card when there is one. `vllm` starts vLLM, `dynamo` is for an NVIDIA Dynamo that you start. Both download the full weights | `auto` |
| `LLAMA_N_GPU_LAYERS` | How many layers llama.cpp puts on the graphics card | `0` |
| `LLAMA_CPP_IMAGE`, `LLAMA_ASR_IMAGE` | Another build of llama.cpp | the tested one |
| `NETTRADES_DEFAULT_MODEL` | The model of a request that names none. `auto` lets the router choose. An administrator's [rule](model-rules.md) comes first | the running one |
| `NETTRADES_LOCAL_MODELS` | The models the NODEs serve, comma-separated. Only if their engine can't list them | asked every 5 seconds |
| `NETTRADES_LOCAL_QUEUE_TARGET` | Requests at once from which the NODEs count as busy, so the [AI Router](ai-router.md) uses a registered engine first | `4` |
| `NETTRADES_MAX_CHAT_BODY_MB` | The largest request of the [inference API](inference-api.md), pictures included | `32` |
| `NETTRADES_LOCAL_INFERENCE_HOSTS` | Your own engines whose host names have dots, comma-separated. Every other name with dots counts as outside, which 100% Sovereign AI doesn't allow | empty |
| `ASR_SERVICE_URL` | The service that turns the recordings of the chat's microphone into text | `http://asr:9000` |
| `ASR_MODEL_FILE`, `ASR_PROJECTOR_FILE` | The two files of its model, in `dynamo-data/models`. The page **Voice & Speech** [writes them](models-on-the-server.md#the-speech-model) | the first model of `speech-models.json` |

## Background work and files

| Name | What it does | Default |
|---|---|---|
| `NETTRADES_JOB_SLOTS` | How many [background jobs](background-jobs.md) one replica does at a time (0 to 100) | `4` |
| `NETTRADES_FILE_SCANNER` | The malware scanner for [uploads](files.md), as `host:port`. Empty: uploads aren't scanned | empty |
| `NETTRADES_SCAN_MAX_MB` | The largest file it checks. Larger ones are refused | `512` |
| `NETTRADES_CLAMAV_MIRROR` | Where it gets its signatures | `database.clamav.net` |
| `LOG_LEVEL` | How much the Coordinator writes to its log | `info` |

## Backups

`BACKUP_ENCRYPT=true` [encrypts the archive on this computer](backup-and-restore.md#encrypted-backups) too, so that you can copy it anywhere. The default is `false`.

[Backups](backup-and-restore.md) are uploaded when the first two are set. The administrator's page [sets them for you](backup-and-restore.md#on-the-administrators-page).

| Name | What it does |
|---|---|
| `BACKUP_REPOSITORY` | Where to, in [restic's notation](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html): `s3:…`, `sftp:…`, a folder |
| `BACKUP_UPLOAD` | `false`: nothing is uploaded for now. The page sets it in 100% Sovereign AI, when the place isn't one of your own computers |
| `BACKUP_PASSWORD` | Encrypts the upload. Without it the upload can't be read |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `B2_ACCOUNT_ID`, `B2_ACCOUNT_KEY`, `RESTIC_REST_USERNAME`, `RESTIC_REST_PASSWORD` | Sign-in to the storage, if it needs one |

## Isolation

`RUNTIME_LANGGRAPH` and `RUNTIME_UI` set to `runsc` run these services in gVisor. Leave `RUNTIME_DYNAMO`, `RUNTIME_POSTGRES` and `RUNTIME_VALKEY` empty: the graphics cards don't work in gVisor for these, and the databases get slower.

## Set by Compose

`docker-compose.yaml` sets these for the services. They are for people who work on the code or run the services in another way.

| Name | What it is | Read by |
|---|---|---|
| `INFRA_DATABASE_URL`, `CHECKPOINT_DATABASE_URL` | The two databases, without a password | `db.py` |
| `NETTRADES_DB_PASSWORD_FILE` | File with the password of `nettrades_app` (#262) | `db.py`, `schema_migrate.py` |
| `MIGRATIONS_DATABASE_URL`, `MIGRATIONS_CHECKPOINT_DATABASE_URL`, `MIGRATIONS_KEYCLOAK_DATABASE_URL` | The databases with PostgreSQL's administrator, only for `infra-migrate` | `schema_migrate.py` |
| `NETTRADES_KEYCLOAK_DB_PASSWORD_FILE`, `NETTRADES_KEYCLOAK_DB_PASSWORD_OWNER` | File with the password of `nettrades_keycloak`, and who owns it | `schema_migrate.py` |
| `NETTRADES_OIDC_ISSUER`, `NETTRADES_OIDC_AUDIENCE`, `NETTRADES_OIDC_JWKS_URL` | Whose access tokens the API accepts, for which audience, and where the signing keys are (#261) | `identity/tokens.py` |
| `NETTRADES_KEYCLOAK_URL`, `NETTRADES_PEOPLE_SECRET_FILE` | How the Coordinator [makes and closes accounts](identity.md) | `accounts.py` |
| `NETTRADES_PROVIDERS_SECRET_FILE` | File with the secret that lets the Coordinator connect the [organisation's own sign-in](identity.md#the-organisations-own-sign-in) | `providers.py` |
| `NETTRADES_WEB_URL` | The web address in links and answers | `people.py`, `application_keys.py`, the web pages |
| `NETTRADES_TENANT_NAME` | The organisation's name at the first start | `app.py` |
| `NETTRADES_FILES_DIR` | The folder of the [file store](files.md). Empty: none | `file_store.py` |
| `NETTRADES_GATEWAY_URL`, `NETTRADES_GATEWAY_KEY_FILE`, `GATEWAY_KEY_FILE` | Where the [Connector Gateway](connector-architecture.md) is, and the key that opens it | `connections.py`, `connector-gateway` |
| `NETTRADES_READER_URL` | Where the [document reader](documents.md) is | `documents.py` |
| `READER_AT_ONCE` | How many documents it reads at the same time (2) | `document-reader` |
| `NETTRADES_EMBEDDER_URL` | The engine that finds [passages of documents](documents.md#finding-passages) by what they mean. Empty: by their words only | `embeddings.py` |
| `EMBEDDER_THREADS` | How many processor threads it uses (4) | `embedder` |
| `OPENBAO_ADDR`, `OPENBAO_TOKEN_FILE` | OpenBao, and each service's own token | `secret_provider.py`, `connector-gateway` |
| `NODE_TLS_DIR`, `NODE_TLS_HOST`, `NODE_TLS_PORT` | The listener for NODEs | `app.py`, `node_tls.py` |
| `MAX_REQUEST_BODY_BYTES` | The largest request of every other route, 256 KiB | `security/prompt_injection.py` |

## Next

- [Database schema](database-schema.md)
- [Backup and restore](backup-and-restore.md)
- [Troubleshooting](troubleshooting.md)
