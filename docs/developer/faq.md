# Developer FAQ – Frequently Asked Questions

This page answers common questions from developers contributing to or extending the NETTRADES.AI platform.

---

## General

### What technologies does the platform use?

- **Coordinator**: Python (FastAPI, LangGraph)
- **NODE**: Go (the daemon), Electron (the Launcher)
- **Inference**: llama.cpp; vLLM, SGLang and NVIDIA Dynamo can be connected
- **Database**: PostgreSQL 16 with pgvector
- **Caching**: Valkey (Redis-compatible)
- **Containerisation**: Docker and Kubernetes (Talos)
- **Networking**: TLS between NODEs and the Coordinator, WireGuard between networks
- **Security**: OpenBao for secrets, Keycloak for sign-in, gVisor to isolate containers
- **Business systems**: Odoo 19 CE as an optional connector

### How do I set up a development environment?

Follow the [Developer Getting Started Guide](getting-started.md). It has the steps for the NODE, the Coordinator and the code.

### What is the code structure?

- `src/core/` – The Coordinator: API, AI Router, supervisor and sub-agents
- `nettrades-netsvc/` – The NODE daemon (Go)
- `odoo-modules/` – Custom Odoo modules (LGPL-3.0)
- `third-party/` – Vendored dependencies (do not modify)
- `deploy/` – Deployment scripts and configurations
- `launcher/` – NETTRADES Launcher (Electron)

### What are the licensing requirements?

- `src/` is dual-licensed under `LicenseRef-NETTRADES-SourceAvailable-1.0` OR `LicenseRef-NETTRADES-Commercial` (see [Licensing](../governance/index.md)).
- `odoo-modules/` is LGPL-3.0.
- Third-party dependencies retain their own licenses.
- All contributors must sign a CLA. See the [License Information](https://github.com/nettrades/nettrades-platform/blob/main/LICENSE.txt) for details.

See the [License Information](https://github.com/nettrades/nettrades-platform/blob/main/LICENSE.txt) for details.

---

## Building & Extending

### How do I create a new LangGraph agent?

1. Create a new file in `src/core/agents/` (e.g., `custom_agent.py`).
2. Define your agent's state and nodes.
3. Compile the graph using `StateGraph`.
4. Register it with the supervisor in `src/core/supervisor.py`.
5. Update the intent classification to route to your agent.

Full template: [Building LangGraph Agents](building-agents.md).

### How do I create a new Odoo module?

1. Create a folder under `odoo-modules/` with the module name.
2. Add `__manifest__.py`, `__init__.py`, and subdirectories (`models/`, `views/`, `security/`, etc.).
3. Define your models, views, and access rights.
4. Install the module using the Odoo UI or CLI.

Full template: [Building Odoo Modules](building-odoo-modules.md).

### How do I extend the GPU Admin Panel dashboard?

1. Locate `odoo-modules/nettrades_gpu_admin/static/src/js/dashboard.js`.
2. Add a new Owl component.
3. Register it in the widget registry.
4. Add the template to `gpu_dashboard_templates.xml`.

### How do I integrate with NVIDIA Dynamo?

Register it as a [data-centre engine](inference-providers.md): its address, its key and the models it serves. The [AI Router](ai-router.md) then sends it the requests for these models. vLLM and SGLang servers work the same way.

### Who chooses the model?

The administrator, a person or the AI Router. It depends on how the models run: [Which model answers](model-rules.md#who-chooses-the-model).

### How do I add another inference engine?

An engine with OpenAI's API can be registered as it is, with the kind `openai-compatible` ([Inference providers](inference-providers.md)). That needs no change to the code.

---

## API & Integration

### How does an application use the models?

Through the Coordinator's [inference API](inference-api.md), which has the format of OpenAI's API. The application needs an [application key](application-keys.md):

```bash
curl https://your-domain/api/v1/chat/completions \
  -H "Authorization: Bearer $NETTRADES_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "Hello"}]}'
```

On the server itself, the address is `http://localhost:8000/v1`. With the model `auto`, the router chooses one from the administrator's list.

### How does a program use the agents?

`POST /invoke`, with an application key that has the scope `agents`. [API examples](api-examples.md) shows requests, and the [API reference](api-reference.md) lists every route.

---

## Installation & Odoo modules

### The virtual environment is not found

Phase 1 makes it. Run it again:

```bash
./scripts/nettrades-setup.sh dev --force
```

### The inference engine doesn't start

```bash
cd ~/nettrades-platform/deploy/docker
docker compose logs --tail=50 llama-cpp
ls -lh dynamo-data/models/
```

If the model file that `.env` names (`MODEL_FILE`) is missing, download it again from the project's folder. `./scripts/download-model.sh --help` lists the models:

```bash
./scripts/download-model.sh --model qwen3.5-4b
```

### How do I migrate from a single VM to Kubernetes?

[Kubernetes deployment](kubernetes-deployment.md) describes the target. The setup doesn't move your data: make a [backup](backup-and-restore.md) first and restore it there.

### How do I install the Odoo modules after deployment?

Phase 4 installs them. To repeat it, run `./scripts/install-modules.sh --force` in the project's folder. If that fails, install them in Odoo:

1. Sign in to Odoo (`http://localhost:8069`) as `admin`. The password is `ODOO_ADMIN_PASSWORD` in `deploy/docker/.env`.
2. Go to **Apps** and click **Update Apps List**.
3. Search for each `nettrades_*` module and click **Install**.

`--with-parked` also installs the parked prototypes (ADR-039 §6).

### How do I upgrade the Odoo modules?

```bash
./scripts/backup.sh
git pull
./scripts/nettrades-setup.sh --phases=2,4 --force
```

Phase 2 builds the modules into Odoo's image and Phase 4 updates them. The data stays.

### Why do modules show "Activate" instead of "Upgrade"?

They are available but not installed. Click **Activate** to install one. If `install-modules.sh` ran and they still show "Activate", its output says why; often Odoo could not sign in to the database (see [Password authentication failed](#password-authentication-failed-for-user-odoo)).

---

## Networking & Security

### How do I secure my deployment?

- Phase 0 sets up the firewall (UFW), fail2ban and SSH: no sign-in as root, and passwords only from your own network.
- The installer makes random passwords and keys. They are in `deploy/docker/.env`: keep that file, and the [recovery kit](backup-and-restore.md), to yourself.
- With a public domain, Traefik gets certificates from Let's Encrypt.
- Give each application a key of its own, with only the rights it needs.

### Do my computers need WireGuard?

Not in the same private network: NODEs and GPU workers talk to the Coordinator over TLS, and check its own certificate. Between networks, traffic goes through WireGuard (ADR-009). [Installing a GPU worker](gpu-worker.md) shows both.

### How do I reach the services from outside?

Traefik takes the requests on ports 80 and 443 and sends them on by host name and path. Your domain needs a DNS record that points to the server, and so does each subdomain that you use. The admin console and the web chat answer only on the server itself ([how to open them](getting-started.md#open-it)).

### How do I check if the platform is healthy?

```bash
./scripts/status.sh              # one line per part
./scripts/verify-deployment.sh   # every check
./scripts/doctor.sh              # the same, with a fix under each failure
```

---

## Monitoring & Alerts

### What monitoring tools are included?

- **Prometheus** collects the metrics.
- **Alertmanager** sends the alerts.
- **Grafana** shows dashboards. None comes with the installation yet.

### How do I view logs?

For Docker Compose: `docker compose logs --tail=100 <service>` in `deploy/docker`. For Kubernetes: `kubectl logs -n <namespace> <pod>`.

### How do I set up alerts?

Add rules to `deploy/docker/prometheus/rules/` (any `*.yml` file there is loaded), or the Kubernetes equivalent. The default rules in `nettrades.yml` cover disk, backups, PostgreSQL and any scrape target that is down. Alerts are routed by `deploy/docker/alertmanager.yml`.

### Can I integrate with external monitoring (e.g., Datadog, New Relic)?

Yes. Use Prometheus' remote write, or let the other system read the exporters.

---

## Scalability

### How do I add more GPUs?

Install a [GPU worker](gpu-worker.md) on each computer, or [register an engine](inference-providers.md) that runs on them.

### How do I handle a high load?

- Add engines with the same model. The [AI Router](ai-router.md) shares the requests between them and prefers the one that is quickest at the moment.
- In a data centre, use vLLM, SGLang or NVIDIA Dynamo: they answer many requests at once.
- Splitting one model across several computers makes a larger model possible, not faster answers ([RPC clusters](rpc-clusters.md)).

[Performance tuning](performance-tuning.md) has the settings.

---

## Maintenance & Upgrades

### How do I update the platform?

For Docker Compose:

```bash
cd ~/nettrades-platform
./scripts/backup.sh
git pull
./scripts/nettrades-setup.sh coordinator --force
```

`--force` repeats the finished phases with the new code. It keeps the data, the passwords and `.env`; in production mode it asks once before the services stop and start again. Only `--reset-data` deletes the data.

For Kubernetes: update the manifests and let Argo CD sync.

### How do I change the database password?

1. Change `POSTGRES_PASSWORD` in `deploy/docker/.env`.
2. Give PostgreSQL the same password: run `docker exec -it docker-postgres-1 psql -U odoo` and type `\password odoo`. It asks for the new password without showing it.
3. Start the services that use it again: `cd deploy/docker && docker compose up -d`

### What is the recommended way to run Odoo for development?

Docker Compose: `cd deploy/docker && docker compose up -d`. PostgreSQL, Odoo and the Coordinator then share a network. `odoo-bin` on the computer itself doesn't find the host name `postgres`.

### How do I view the Odoo logs?

```bash
cd ~/nettrades-platform/deploy/docker
docker compose logs -f odoo
tail -f odoo-logs/odoo.log     # the file on the computer
```

### How do I check if all modules are installed?

In Odoo, go to **Apps** and search for nettrades. Installed modules show **Upgrade**, the others **Activate**.

---

## Troubleshooting

[Troubleshooting](troubleshooting.md) has more, with a checklist.

### Password authentication failed for user "odoo"

The password in `deploy/docker/.env` (`POSTGRES_PASSWORD`) and the one in PostgreSQL differ. That happens when `.env` was made anew while the database was kept. Steps 2 and 3 of [How do I change the database password?](#how-do-i-change-the-database-password) give PostgreSQL the one from `.env`.

### Could not translate host name "postgres"

Odoo runs outside Docker, where nobody knows this name. Use Docker Compose: `cd deploy/docker && docker compose up -d`.

### Odoo returns 502 or "Connection refused"

1. Wait half a minute: PostgreSQL may still be starting.
2. See whether Odoo runs, and what it says: `docker compose ps odoo` and `docker compose logs --tail=50 odoo`
3. Restart it: `docker compose restart odoo`

---

## Support

For further help, open a [GitHub issue](https://github.com/nettrades/nettrades-platform/issues).
