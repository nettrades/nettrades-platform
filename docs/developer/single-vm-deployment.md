# Coordinator on One Server

What runs on a server after `./scripts/nettrades-setup.sh coordinator`, and how to look after it. To install it, follow [Getting started](getting-started.md#path-b-the-coordinator-enterprise-server); what the computer needs is in [System requirements](system-requirements.md).

## What runs

```mermaid
graph LR
    People["People: browser or Launcher"] -->|443| Traefik
    Programs["Programs with a key"] -->|443| Traefik
    Nodes["NODEs and GPU workers"] -->|8443| API

    subgraph Server["The server (Docker Compose)"]
        Traefik --> UI["nettrades-ui: chat and administration"]
        Traefik --> Keycloak["keycloak: sign-in"]
        Traefik --> API["langgraph-server: API, AI Router, agents"]
        UI --> API
        API --> Engine["llama-cpp or another engine"]
        API --> Gateway["connector-gateway"]
        API --> Reader["document-reader"]
        API --> Embedder["embedder"]
        API --> PG["postgres"]
        API --> Valkey["valkey"]
        API --> OpenBao["openbao: secrets"]
        Keycloak --> PG
        Prometheus["prometheus, alertmanager, grafana"]
    end

    Gateway --> ERP["Your ERP or CRM, if connected"]
```

| Service | Address on the server | What it does |
|---|---|---|
| `traefik` | 80, 443 | Takes the requests from outside, with a certificate from Let's Encrypt or its own. Which service gets which address: `deploy/docker/traefik/routes.yml` |
| `langgraph-server` | `HUB_BIND_IP`:8000, 8443 | The Coordinator: API, [AI Router](ai-router.md), agents, background jobs. NODEs connect to 8443 |
| `nettrades-ui` | 127.0.0.1:3002 | Chat, questions to experts and administration in the browser |
| `keycloak` | 127.0.0.1:8081 | [Sign-in](identity.md), also through your own identity provider |
| `connector-gateway` | none | Asks the [business systems](connector-architecture.md) that you connect |
| `document-reader` | none | Makes [text of documents](documents.md). It has no way to the internet |
| `embedder` | none | Finds [passages of documents](documents.md#finding-passages) by what they mean. It has no way to the internet |
| `postgres` | none | PostgreSQL 16 with [the databases](database-schema.md) |
| `valkey` | none | Short-lived data |
| `openbao`, `openbao-unseal` | none | Keys and passwords of other systems |
| `llama-cpp` | 127.0.0.1:8080 | Runs the model that comes with the installation. With `INFERENCE_ENGINE` in `.env` an administrator asks for vLLM or Dynamo |
| `asr`, `llama-asr` | 127.0.0.1:9000, 8083 | Speech to text for the chat |
| `prometheus`, `alertmanager`, `grafana` | 127.0.0.1:9090, 9093, 3001 | [Measurements, alerts, dashboards](monitoring.md) |

`llama-cpp`, `embedder`, the speech services and the measurements are [modules](modules.md): you can turn each of them off, and others on.

`HUB_BIND_IP` is `127.0.0.1` at first ([environment variables](environment-variables.md#network)). The addresses with `127.0.0.1` answer only on the server itself: from another computer, use an SSH tunnel.

There is no Odoo among them. If your organisation has one, [connect it](../user/business-systems.md).

## Look after it

Run these in the project's folder:

```bash
./scripts/nettrades status        # one line per part
./scripts/nettrades doctor        # every check, with a fix under each failure
./scripts/nettrades backup        # a backup now; one is made every night too
```

To see what one service says, or to start it again:

```bash
cd deploy/docker
docker compose logs --tail=100 langgraph-server
docker compose restart langgraph-server
```

## Update it

```bash
git pull
./scripts/nettrades-setup.sh coordinator --upgrade
```

It makes a backup first, and upgrades nothing if that fails. The data, the passwords and `.env` stay. [Coordinator updates](coordinator-updates.md) describes the automatic way, with signed releases.

To start from nothing, use `--reset-data`. It says what it deletes and asks first.

## How it is protected

- **Firewall:** Phase 0 opens SSH, 80, 443 and the administrators' VPN. Nothing else is reachable from outside.
- **SSH:** no sign-in as root, and passwords only from your own network. fail2ban blocks who tries too often.
- **People** sign in through Keycloak and have [roles](identity.md). Programs have a [key](application-keys.md) each, with only the rights they need.
- **NODEs** enrol once and then use a certificate of their own ([Adding computers](gpu-node-deployment.md)).
- **Each service** reads only its own secrets, and has its own rights in the database.
- **[Every change](changes-and-audit.md)** by an administrator is recorded.

## Next

- [Backup and restore](backup-and-restore.md)
- [Troubleshooting](troubleshooting.md)
- [Security policy](../governance/security.md)
