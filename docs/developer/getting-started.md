# Getting Started with NETTRADES

| You want to | Go to |
|---|---|
| Use AI on one computer | [Path A: the desktop NODE](#path-a-the-desktop-node-mass-market) |
| Run AI for an organisation: people with permissions, several computers, one place to administer it | [Path B: the Coordinator](#path-b-the-coordinator-enterprise-server) |
| Change the code | [Path C: development](#path-c-development) |

Every role a computer can have, and how each is installed, is on [Deployment roles](ROLES.md).

---

## Path A: The Desktop Node (Mass Market)

The NODE runs models on your own computer. It needs no Docker, no WSL and no account.

There are no published installers yet (#10), so you build one from the source:

```bash
git clone https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform/launcher
npm install
npm run build:win     # or build:linux, build:linux-arm64, build:mac
```

The installer is in `launcher/dist` when the build is finished. It holds the Launcher, the NODE's daemon and its AI engine, so the person who installs it needs nothing else.

| Installer | Build it on | What it needs, besides Node.js 22.12 or later and Go |
|---|---|---|
| Windows (`.exe`) | Windows, in WSL | Wine in WSL; on Windows, Visual Studio or its free Build Tools with "Desktop development with C++" |
| Linux (`.AppImage`, `.deb`) | Linux or WSL | |
| macOS (`.dmg`, `.zip`) | A Mac | Apple's command line tools |

Go may be older than the version that `nettrades-node/go.mod` asks for: it then downloads that version by itself.

**Windows.** The engine needs three files of the Visual C++ runtime, which a new Windows doesn't have. The build takes them from the newest Visual Studio on the computer. To see where it finds them, or to give it another folder:

```bash
bash scripts/build-node-bundle.sh vc-runtime
VCRT_DIR="/mnt/c/some/folder" npm run build:win
```

The first Windows build also makes the WireGuard files, with Docker. That takes a few minutes, once for each version. `scripts/windows/builder` names the versions and their checksums.

At the end of every build, `scripts/check-node-bundle.py` reads which libraries the daemon and the engine need, and stops the build when one is neither in the installer nor a part of the operating system.

**After the installation:**

1. Open the NETTRADES Launcher. It shows your graphics card and suggests a model that fits.
2. Press **Download and start**. The chat opens when the model is ready.

The [user guide](../user/getting-started.md) explains the rest. To start the Launcher from the source without building an installer, run `npm start` in `launcher/`.

A NODE works without any other computer. To join your organisation's Coordinator, see [Joining a Coordinator](node-architecture.md#joining-a-coordinator-and-the-gpu-worker-role-181).

---

## Path B: The Coordinator (Enterprise / Server)

The Coordinator is an organisation's control centre: sign-in, application keys, the operational mode, the AI Router, the web chat and the admin console.

### What it needs

| | |
|---|---|
| System | Ubuntu 24.04, on a server of its own or in WSL 2 |
| Memory | 16 GB, better 32 GB or more |
| Processor | 4 cores, better 8 or more |
| Free disk space | 150 GB; the installation downloads about 100 GB |
| Graphics card | Not required. An NVIDIA card is found and used |
| Your user | May use `sudo`. Don't install as root: afterwards root can't sign in over SSH |

**On Windows**, install WSL 2 with Ubuntu 24.04 first. In PowerShell as administrator:

```powershell
wsl --install -d Ubuntu-24.04
```

Restart when Windows asks for it, open **Ubuntu 24.04** from the Start menu, and choose a user name and a password. Everything below runs in that window.

### Install

```bash
sudo apt update && sudo apt upgrade -y
git clone https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform
./scripts/nettrades-setup.sh
```

- **In WSL**, clone into your home folder, as above, not into `/mnt/c`: the Windows drive is slow from there and doesn't keep the scripts executable.
- **The questions come first.** The setup asks what to install (**1**, Coordinator), for the web address, and for your password. After that it runs on its own, for about 45 minutes on a fast connection.
- **On a server you reach over SSH**, put your key into `~/.ssh/authorized_keys` before you start. Phase 0 closes password sign-in from outside your own network, and stops before it would lock you out.
- **If it is interrupted**, run the same command again. Finished phases are skipped.
- **To update later**, run it with `--upgrade`: it brings the services to the code that is here now, and keeps the data, the passwords and `.env`. Only `--reset-data` deletes the data, after a question.

`./scripts/nettrades-setup.sh --help` lists every profile and option.

| Phase | What it does |
|------|--------|
| **0** | Prepares the system: Docker, firewall, SSH, WireGuard, fail2ban |
| **1** | Makes the Python environment |
| **2** | Starts the services with Docker Compose |
| **3** | Kubernetes (only with the profile `k8s`) |
| **5** | Sets up monitoring: Prometheus and Grafana |
| **6** | Chooses the inference engine for the graphics cards it finds |

### Open it

For your first sign-in, run this on the server:

```bash
./scripts/nettrades first-sign-in
```

It shows the address, the e-mail address and the first password. Open the address, sign in, and choose your own password. You are the owner now and can invite other people ([Identity and sign-in](identity.md)). At an IP address or `localhost` the browser warns about the certificate, because the server made it itself.

The other passwords are in `deploy/docker/.env`. Keep that file to yourself.

| What | Address | Sign in with |
|---|---|---|
| Web chat | `https://your-address/chat` or <https://localhost/chat> | your NETTRADES account |
| Admin console | `https://your-address/admin` or <https://localhost/admin> | the same account |
| Coordinator API | <http://localhost:8000/health> | an [application key](application-keys.md) |
| Grafana | <http://localhost:3001> | `admin` and `GRAFANA_PASSWORD` |
| Prometheus | <http://localhost:9090> | |

The API listens on `HUB_BIND_IP` from `deploy/docker/.env`. That is `127.0.0.1` at first; when you set another address so that NODEs and GPU workers can connect, use it instead of `localhost`.

The addresses with `http://localhost` answer only on the server itself. From another computer, use an SSH tunnel and open the same address there, for example for Grafana:

```bash
ssh -L 3001:localhost:3001 you@your-server
```

Applications reach the [inference API](inference-api.md) through `https://<your domain>/api/v1`.

### Check it

```bash
./scripts/status.sh              # one line per part
./scripts/verify-deployment.sh   # every check
./scripts/doctor.sh              # the same, with a fix under each failure
```

[VERIFICATION.md](https://github.com/nettrades/nettrades-platform/blob/main/VERIFICATION.md) goes through it step by step, up to an answer of a model.

### Connect more computers

- A computer that someone works at: install the NODE (Path A) and let it join.
- A Linux computer that only lends its graphics cards: [Installing a GPU worker](gpu-worker.md).
- Engines in a data centre: [Data-centre inference providers](inference-providers.md).

### Logs, restarts and updates

```bash
cd ~/nettrades-platform/deploy/docker
docker compose ps                                  # what runs
docker compose logs --tail=50 langgraph-server     # the log of one service
docker compose restart langgraph-server            # restart one service
```

To update; the data stays:

```bash
cd ~/nettrades-platform
./scripts/backup.sh
git pull
./scripts/nettrades-setup.sh coordinator --force
```

---

## Path C: Development

```bash
git clone https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform
./scripts/nettrades-setup.sh dev     # the Python environment, in .venv
```

| Part | Where | Run its tests |
|---|---|---|
| Coordinator (Python) | `src/core/` | `cd src/core && ../../.venv/bin/python -m pytest tests/test_placement.py` |
| Launcher (Electron) | `launcher/` | `cd launcher && npm install && npm test` |
| NODE daemon (Go) | `nettrades-node/` | `cd nettrades-node && go test ./...` |
| Documentation | `docs/` | `pip install -r docs/requirements.txt`, then `bash scripts/verify-docs.sh --strict` |

Tests that need a database use the server in `NETTRADES_TEST_PG_DSN`, or start a PostgreSQL 16 of their own if `initdb` is installed. Either needs pgvector (Ubuntu's package `postgresql-16-pgvector`, or the image of `docker-compose.yaml`). Without a database they are skipped. `.github/workflows/tests.yml` shows the complete run.

[CONTRIBUTING.md](https://github.com/nettrades/nettrades-platform/blob/main/CONTRIBUTING.md) and [WORKFLOW.md](WORKFLOW.md) say how a change gets into `main`. [VS Code setup](vscode-setup.md) helps with the editor.

---

## Next Steps

- [Single VM deployment](single-vm-deployment.md): the services of a Coordinator
- [Backup and restore](backup-and-restore.md): keep your data safe
- [Performance tuning](performance-tuning.md)
- [Troubleshooting](troubleshooting.md): common problems and their solutions
- [Building agents](building-agents.md)
- [API reference](api-reference.md)
