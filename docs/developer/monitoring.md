# Monitoring

Prometheus measures the platform every 15 seconds, Alertmanager keeps the alerts, and Grafana draws both. Grafana opens with the state of the platform: nobody has to build a dashboard first.

## Open it

Grafana is at `http://localhost:3001` on the server itself. Press **Sign in with NETTRADES** and use your usual account. From another computer, use an SSH tunnel:

```bash
ssh -L 3001:localhost:3001 you@your-server
```

To open Grafana and Prometheus in a browser from anywhere, set `NETTRADES_MONITORING_ON_WEB=true` in `deploy/docker/.env` and run `docker compose up -d traefik grafana` in that folder. They are then at `https://grafana.DOMAIN`, with your usual account, and `https://prometheus.DOMAIN`, with the name `admin` and `PROMETHEUS_PASSWORD`. Both names have to lead to your server, so this needs a domain name. Leave it off if you don't need it.

### Who may do what there

| In NETTRADES | In Grafana |
|---|---|
| Owner, Administrator | Administrator: makes dashboards and folders, and manages the people in Grafana |
| Operator, Auditor | Sees every dashboard and changes nothing |
| Everybody else | No access |

- Grafana asks the Coordinator at each sign-in (`GET /identity/applications/grafana`), so a new role counts from the next one.
- A closed account loses its Grafana session within five minutes. Signing out of Grafana signs you out of NETTRADES too.
- Grafana learns the name and the NETTRADES ID of who signs in, and no e-mail address.
- **When Keycloak or the Coordinator is away,** sign in as `admin` with `GRAFANA_PASSWORD` from `deploy/docker/.env`.
- **After an update from a version without this,** run `scripts/init-keycloak.sh` once. Until then the button leads to an error page.

## The dashboards

They are in the folder **NETTRADES**, and each links to the others.

| Dashboard | Shows |
|---|---|
| Overview | What doesn't answer, active alerts, NODEs online, requests, the last backup, free space. It is the first page |
| Engines and NODEs | Every NODE and whether it is online, its graphics cards, and the engine on the Coordinator's computer |
| AI Router and requests | The router's own time, answers and failures, time to the first word, tokens, for each engine |
| Database | Connections, size, transactions, the longest open transaction |
| Server, backups and background work | Processor, memory, disk, the last backup and its size, background jobs that failed |

An empty panel says why it is empty, for example "No NODE has joined yet".

No dashboard shows a person, a question or an answer. How much each key is used is on the "Usage" page of the administration.

### Your own dashboards

The dashboards of the platform come with each release, so Grafana doesn't let you change them. Save one under a new name in a folder of your own, and change the copy. Your dashboards are in Grafana's own storage. An update doesn't touch them, and a [backup](backup-and-restore.md) contains them.

## The alerts

They are in `deploy/docker/prometheus/rules/nettrades.yml`.

| Alert | Comes when |
|---|---|
| `FilesystemReadOnly` | The server's disk can't be written to |
| `DiskAlmostFull` | Less than 10 % of the disk is free |
| `NoBackupYet` | A day after the installation there is still no backup |
| `BackupTooOld` | The last complete backup is more than a day old |
| `PostgresDown`, `PostgresRestart` | The database doesn't answer, or has started again |
| `CoordinatorNotFound` | No Coordinator is running |
| `EngineGone` | The engine on the Coordinator's computer has stopped |
| `TargetDown` | Another service hasn't answered for 5 minutes |

**Who hears of them.** Administrators and operators, under the bell 🔔 and, when a mail server is set up, [by e-mail](../user/notifications-by-email.md). The job `monitoring.alerts` asks Alertmanager once a minute (`src/core/alerts.py`), so Alertmanager needs no mail server of its own.

- Alerts with the same name are one notification, however many computers they are about.
- One that comes and goes is told once an hour at most. A critical one that is still there is told again after a day.
- When it was gone for five minutes, a second notification says that it is over.
- One that you silence in Alertmanager isn't told. Its page is at `http://127.0.0.1:9093` on the server.

The Coordinator writes these notifications into its database. While the database or the Coordinator itself is down, they come late. If somebody must know within minutes, let another computer ask `/ready` as well.

To send alerts to a system of your own too, add a receiver to `deploy/docker/alertmanager.yml`.

## Without internet

Grafana needs no internet. It fetches no plugins and no news, asks for no updates of its own and reports nothing: a new version comes with the platform.

## Change what is measured

- **A new measurement of the Coordinator:** register it with `prometheus_client`. Use no label for a person, a key or a model name that callers choose, because every value of a label is kept in memory.
- **A panel or an alert:** the dashboards are files in `deploy/docker/grafana/dashboards`. Copy one in Grafana, change the copy, export it and replace the file.
- **The check:** `src/core/tests/test_monitoring.py` fails when a panel or an alert asks for something that nothing provides. For PostgreSQL, the server and llama.cpp it compares with lists of names in `src/core/tests/data/metrics`. After an update of one of these programs, make its list again, as the test describes.

On Kubernetes, the platform doesn't bring its dashboards yet.
