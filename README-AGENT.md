# README-AGENT

How to work in this repository: where things are, and the commands. The rules are in [`AGENTS.md`](AGENTS.md), and the reasons in [`DECISIONS.md`](DECISIONS.md). Read `AGENTS.md` first.

**When this page and the code disagree, the code is right.** Say so in your report, and correct the page in the same pull request.

## What it is

A sovereign AI platform in three tiers (ADR-006, ADR-031):

| Tier | What it does | Code |
|---|---|---|
| **NODE** | One computer. Runs models, works alone or joined to a Coordinator. No Docker | `nettrades-node/` (Go), `launcher/` (Electron) |
| **Coordinator** | One per network: identity, policy, routing, records, agents. Runs in containers | `src/core/` (Python), `deploy/docker/` |
| **HUB** | Marketplaces. Not built yet (ADR-037) | – |

The platform needs no Odoo (ADR-043). `odoo-modules/` and `third-party/` hold earlier prototypes that nothing runs or builds: don't change them, and don't build on them. An organisation's ERP or CRM is asked through the Connector Gateway.

## Where things are

| You work on | Start here |
|---|---|
| The Coordinator's API | `src/core/app.py`, `src/core/routes/` |
| Which model answers | `src/core/placement.py`, [AI Router](docs/developer/ai-router.md), [Model rules](docs/developer/model-rules.md) |
| Agents | `src/core/supervisor.py`, `src/core/agents/`, [Building agents](docs/developer/building-agents.md) |
| Sign-in, roles, keys | `src/core/identity/`, [Identity](docs/developer/identity.md) |
| The database | `deploy/docker/migrations/`, [Schema](docs/developer/database-schema.md) |
| Jobs, settings, change records | [Background jobs](docs/developer/background-jobs.md), [Settings](docs/developer/settings-and-retention.md), [Changes](docs/developer/changes-and-audit.md) |
| The web interface | `deploy/docker/nettrades-ui/` |
| The Launcher | `launcher/main/`, `launcher/page/`, [Launcher architecture](docs/developer/launcher-architecture.md) |
| The NODE's program | `nettrades-node/`, [NODE architecture](docs/developer/node-architecture.md) |
| Updates of the Coordinator | `nettrades-updater/`, [Coordinator updates](docs/developer/coordinator-updates.md) |
| Installation | `scripts/nettrades-setup.sh`, `scripts/phase-*.sh` |
| Text of documents | `nettrades-reader/`, `src/core/documents.py`, [Reading documents](docs/developer/documents.md) |
| Connected business systems | `nettrades-connectors/`, [Connector architecture](docs/developer/connector-architecture.md) |

The whole picture: [Architecture](docs/developer/architecture.md). Words: [Glossary](docs/developer/glossary.md). Every file: [Component map](COMPONENT-MAP.md).

## Set up

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r src/core/requirements.txt
pip install -r requirements/requirements-dev.txt pytest-timeout
npm --prefix launcher ci
```

Go: the version in `nettrades-node/go.mod`.

## Test

Run the tests of what you changed first, then all of them.

```bash
(cd src/core && python -m pytest -q tests/test_model_rules.py) # one file
python scripts/run-python-tests.py                             # all of the Python tests
(cd launcher && npm test)                                      # the Launcher
(cd nettrades-node && go test ./...)                           # the NODE
bash scripts/verify-docs.sh --strict --no-orphans              # the documents (needs mkdocs)
```

- `python scripts/testing/check_test_changes.py origin/main` names each test you made weaker, and `check_faults.py` beside it shows whether the tests still notice mistakes. Repaired a mistake? Add it to `faults.yml` ([testing strategy](docs/developer/testing-strategy.md)).
- **Look at what was skipped.** Tests of the database need PostgreSQL's `initdb`, or a server in `NETTRADES_TEST_PG_DSN`. Others need Docker or OpenBao. A run that skipped tests isn't complete.
- Screens have browser tests in `launcher/test-e2e/`; the names are in `launcher/package.json`.
- A Coordinator that is running: `scripts/nettrades status`, `scripts/nettrades doctor`.

Before you commit, on the files that you changed:

```bash
black --check FILES && isort --check FILES
ruff check --select F821,E9 src odoo-modules scripts
shellcheck -S error scripts/*.sh
git ls-files -m -o --exclude-standard | python3 scripts/agent-framework/compute_class.py   # the Agent Workflow level
```

## Common changes

| To | Do this |
|---|---|
| Change a table | Add the next numbered file in `deploy/docker/migrations/nettrades_infra/`; never edit one that is on `main`. People may be using the table: rules and examples in its [README](deploy/docker/migrations/README.md) |
| Add or change a route | Give it a sign-in dependency, then run `scripts/docs/regenerate-api.sh` |
| Add a setting | `src/core/settings.py`; then it is in the API and on both screens |
| Add a job | `src/core/jobs.py`; never a cron entry |
| Add an image | A version and a digest. See [Container images](docs/developer/container-images.md) |
| Add a page of documentation | Name it in `mkdocs.yml` |
| See a change in a running Coordinator | `cd deploy/docker && docker compose build langgraph-server && docker compose up -d langgraph-server` |
| Update an installation to your code | `scripts/nettrades-setup.sh coordinator --upgrade`. It keeps the data. Only `--reset-data` deletes it: never use that unless the owner asks |

## Rules of the code

- **Every route needs a sign-in,** except health checks.
- **Services listen on `127.0.0.1`.** Only Traefik faces the network, and the workers' ports only the VPN or the allowed Coordinator.
- **Secrets** are in OpenBao on the Coordinator and in the system's keychain on a NODE. `.env` holds what is needed to start, and nothing writes to it while the platform runs. Never print a secret.
- **Never put input into a shell string.** Use an argument list (`spawn`, `subprocess.run([...])`).
- **No container gets the Docker socket,** except Traefik, read-only.
- **Go for the NODE and the updater, Python for the Coordinator** (ADR-030). LangGraph is the only thing that runs agents and [workflows](docs/developer/workflows.md).
- **Fail loudly.** Never answer with another model than the one asked for without saying so.
- **Every file starts with its path, its purpose and the licence line.** Say above a function what it is for when its name doesn't, and why, where a reader would ask. Keep comments that are still true.

## Report

1. What you changed, a line for each file.
2. What you checked: the command and its output.
3. What fails or wasn't checked.
4. Questions for the maintainer.
