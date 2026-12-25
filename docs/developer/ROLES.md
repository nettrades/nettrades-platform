## `docs/developer/ROLES.md`


ROLES for testing distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE

THE TEXT BELOW IS NOW OLD
THE TESTING/DEMO HAS BEEN DONE.
THIS IS JUST FOR REFERENCE PURPOSES. 

# NETTRADES Deployment Roles

**Purpose:** Every machine in the NETTRADES demo fabric plays exactly one of four roles, or (for the V100) plays two roles on one host. Each role has a single installer, and each installer is idempotent.

**Last updated:** 2026-10-20 — V100 is now both the Coordinator and the dynamo inference host for the demo. The WSL Coordinator is retired from the demo path. Contabo is out-of-path.
**Last updated:** 2026-10-24 — Hardware-aware inference routing added. `deploy-v100-hub.sh` script will be retired.
---

## The roles

| Role | Runs | Command | Demo machine |
|---|---|---|---|
| **Coordinator + dynamo host** | Odoo · LangGraph · vLLM · Launcher | `./scripts/nettrades-setup.sh sub-hub --force --auto` | V100 |
| **GPU-worker NODE** | `rpc-server` + heartbeat agent | `sudo ./scripts/deploy-amd-spoke.sh --hub-host=<IP> --token-file=<FILE>` | AMD rig |

**The V100 is both the Coordinator and the dynamo inference host.** `nettrades-setup.sh` will detect the V100's Volta architecture during Phase 6 and automatically deploy vLLM on port 8001. The two are decoupled at the port level — LangGraph on 8000, vLLM on 8001, Odoo on 8069, odoo-proxy on 8090 — but share the same physical machine and the same Docker daemon.

This is a deliberate design choice for the demo. Earlier releases separated the governance plane onto a second machine (the WSL dev PC) precisely so a V100 outage would not disable governance. That separation is gone. The trade: fewer machines to coordinate, and the ability to put vLLM and the governance stack on the same GPU hardware. The cost: an outage of the V100 disables the entire demo.

The **WSL2 dev PC** is retired from the demo path. Its code is intact for development use only. It must not be running the Docker stack during a demo session (see "Retiring the WSL Coordinator" below).

The **Contabo dedicated server** is a *remote inference host* — a llama.cpp endpoint that the demo can fall back to for a talking point or a network-outage scenario. It is **not** the primary governance plane for the demo and **not** required for any of the four demo claims.

---

## V100 — Coordinator + dynamo host (demo primary governance plane)

Runs the full NETTRADES stack — Odoo, LangGraph, Postgres, Valkey, llama.cpp, RPC master, Prometheus, Grafana, the Launcher — **and** vLLM on port 8001 for the `dynamo` track.

**Minimum requirements:**

- Ubuntu Desktop 24.04 LTS (Ubuntu Server 24.04 also works, but the Launcher is easier to run on Desktop)
- Docker + NVIDIA Container Toolkit
- 4× Tesla V100 16 GB, NVLink-connected
- 32 GB RAM minimum, 64 GB recommended
- 100 GB free disk (models + containers + backups + venv)
- SSH enabled (Ubuntu Desktop does not install `openssh-server` by default)

### Preparing Ubuntu

On a fresh Ubuntu Desktop 24.04, before running any NETTRADES script:

```bash
# SSH server — not installed by default on Ubuntu Desktop
sudo apt update
sudo apt install -y openssh-server
sudo systemctl enable --now ssh

# Verify SSH is listening
ss -ltn | grep :22
```

Also verify the GPU and NVLink are visible before proceeding:

```bash

nvidia-smi
# Expected: 4× Tesla V100-SXM2-16GB

nvidia-smi nvlink --status | grep -c Active
# Expected: >0 (typically 24 on a 4-GPU NVLink box)

```

If nvidia-smi is not installed, phase-system.sh will install the driver (version 550). If it is installed but reports no GPUs, the driver install has failed — check dkms status before proceeding.


### Install (governance stack)

```bash

git clone -b dev-deployment1 https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform
chmod +x scripts/*.sh scripts/lib/*.sh
./scripts/fix-line-endings.sh --force
./scripts/nettrades-setup.sh sub-hub --force --auto
```

Phase 0 installs Docker, NVIDIA drivers (550), NVIDIA Container Toolkit, WireGuard, Node.js 22 (22.12 or later), Electron build dependencies, and Wine. A reboot is required after the NVIDIA driver install. The installers are idempotent; re-run the same command after reboot and Phase 0 continues from where it stopped.

Phases 1–5 install the venv, generate .env with all secrets, build and start the Docker stack, install the 14 Odoo modules, and start Prometheus/Grafana.

Duration: 30–50 minutes including the reboot.


### One-command deploy (2026-10-23)

For the demo cycle, the two installs (Coordinator + vLLM) and the NODE token
generation are wrapped in a single script:

```bash
cd ~/nettrades-platform
./scripts/deploy-v100-hub.sh
```

It runs `nettrades-setup.sh sub-hub --force --auto`, then
`deploy-v100-vllm.sh` on port 8001, then `configure-hub-for-spokes.sh`,
then verifies end-to-end. It handles the NVIDIA driver reboot by exiting
cleanly with instructions to re-run after reboot. It prints the NODE
token for the AMD rig at the end.

Use the individual commands below only if the wrapper fails and you need
to diagnose a specific phase.



### Install (dynamo inference)

```bash

VLLM_PORT=8001 ./scripts/deploy-v100-vllm.sh
```

The VLLM_PORT=8001 override is mandatory. The script's default port is 8000, which collides with LangGraph. The container port stays 8000 inside vLLM (its own default); only the host mapping becomes 8001.

The script:

* Verifies four V100s are visible (nvidia-smi).

* Verifies NVLink is active (nvidia-smi nvlink --status).

* Verifies the pulled vLLM image supports sm_70 (Volta). If it does not, it prints the exact alternative tag to try.

* Runs vLLM with --dtype half --tensor-parallel-size 4 --enforce-eager, VLLM_ATTENTION_BACKEND=XFORMERS.

* Waits for /v1/models to respond 200.

* Prints the endpoint URL. A DYNAMO_API_KEY it generates (when none is set) goes to `~/.nettrades/dynamo-api-key` (mode 600); the output names the file and never shows the key.

### Wire vLLM into LangGraph

LangGraph reaches vLLM at LLM_BASE_URL from inside its container, where `localhost` is the container itself. Set LLM_BASE_URL to the V100's LAN address, not `localhost`, or Tier 2 failover has nothing to fail over to.

### Use the V100's LAN IP, not localhost.

```bash

cd deploy/docker
# Append or update these two lines in .env:
#   LLM_BASE_URL=http://<V100-LAN-IP>:8001/v1
#   DYNAMO_API_KEY=<the key in ~/.nettrades/dynamo-api-key>
docker compose up -d --force-recreate langgraph-server
cd ../..
```

Replace <V100-LAN-IP> with the V100's address on your network.

### Add a GPU-worker NODE

The install makes no enrolment token. Make one for each worker when you add it:

```bash
./scripts/configure-hub-for-spokes.sh --out=gpu-worker-token.txt
```

The script asks the Coordinator for a one-time enrolment token, writes it to the file (mode 600, never printed), and prints the `install-spoke.sh` command to run on the worker. Copy the file to the worker privately. A token works once and expires (one hour by default, `--ttl`); if it is lost, make a new one. NODE TLS must be set up first (`scripts/init-node-tls.sh`, with HUB_BIND_IP or NODE_TLS_NAMES in `.env`).

### Verify

```bash

curl -s -o /dev/null -w "Odoo:      %{http_code}\n" http://localhost:8069/web/health
curl -s -o /dev/null -w "LangGraph: %{http_code}\n" http://localhost:8000/health
curl -s -o /dev/null -w "llama.cpp: %{http_code}\n" http://localhost:8080/health
curl -s -o /dev/null -w "vLLM:      %{http_code}\n" -H "Authorization: Bearer $DYNAMO_API_KEY" http://localhost:8001/v1/models
curl -s -o /dev/null -w "proxy:     %{http_code}\n" http://localhost:8090/health
```

All five should be 200.

Also verify the dynamo worker was registered by configure-hub-for-spokes.sh:

```bash

docker compose -f deploy/docker/docker-compose.yaml exec -T postgres \
    psql -U odoo -d odoo -tAc \
    "SELECT name, inference_capability FROM gpu_node WHERE inference_capability = 'dynamo_worker';"
```

Expected: one row, Remote-vLLM-Hub | dynamo_worker. If this is empty, the LLM_BASE_URL probe failed — verify the .env value and that vLLM is reachable from inside the Odoo container:

```bash

docker compose -f deploy/docker/docker-compose.yaml exec -T odoo \
    curl -s -H "Authorization: Bearer $DYNAMO_API_KEY" \
    http://<V100-LAN-IP>:8001/v1/models | head -c 200
```

If that returns JSON, the probe will succeed. If it hangs or returns Connection refused, the vLLM container is not publishing to the host correctly.

### AMD mining rig — GPU-worker NODE


You have the token. The V100 is at <V100-LAN-IP>. On the AMD rig, save the
token in a file only you can read (`chmod 600 <FILE>`): the installers take
it from that file, never on the command line, where other users could read
it in the process list.

Go to the AMD rig terminal.

Run six `rpc-server` processes (one per GPU) and a lightweight heartbeat agent. No Odoo, no Postgres, no LangGraph.

#### Minimum requirements:

* Ubuntu Desktop 24.04 or Ubuntu Server 24.04

* 6× AMD Radeon RX 6700 XT (12 GB each)

* 8 GB RAM

* 100 GB free disk (ROCm + llama.cpp build)

* Ports 50052–50057 open inbound from the V100

* SSH enabled (Desktop does not install openssh-server by default)

### Preparing Ubuntu

Before running the NODE installer:

```bash

sudo apt update
sudo apt install -y openssh-server
sudo systemctl enable --now ssh
```

Verify the six GPUs are visible:

```bash

lspci | grep -i "VGA\|Display"
# Expected: six AMD Radeon RX 6700 XT entries
```

### Install


### One-command deploy on the AMD Machine (2026-10-23)

```bash
git clone -b dev-deployment1 https://github.com/nettrades/nettrades-platform.git

# copy the files over

cd ~/nettrades-platform
chmod +x scripts/*.sh scripts/lib/*.sh
sudo ./scripts/deploy-amd-spoke.sh --hub-host=<V100-LAN-IP> --token-file=<FILE>
```

Pre-flight checks hub TCP reachability (8069, 8000) and that the token file exists,
runs install-spoke.sh, verifies 6 rpc-server sockets and the
registration log. Supports --skip-build on re-run.


### What the installer does

* Installs `build-essential`, `cmake`, `git`, `python3`, `curl`, `wget`, `pkg-config`, `libssl-dev`, `libcurl4-openssl-dev`, `jq`, `pciutils`, `lshw`, `clinfo`, `libnuma-dev`, `avahi-utils`, `avahi-daemon`.

* Enables `avahi-daemon`.

* Detects each GPU vendor (NVIDIA / AMD / Intel).

* Installs the vendor toolkit: CUDA on NVIDIA, ROCm on AMD, oneAPI on Intel.

* Clones `llama.cpp`, builds `rpc-server` with all detected backends (`-DGGML_RPC=ON -DGGML_CUDA=ON -DGGML_HIP=ON -DGPU_TARGETS=<gfx targets>`).

* Installs `rpc-server` to `/usr/local/bin/` (searching for both `rpc-server` and `ggml-rpc-server`, since llama.cpp has renamed the binary at least once).

* Installs s`poke-agent.py` to `/opt/nettrades/spoke/` with its Python dependencies.

* Writes `/etc/nettrades/spoke/config.yaml`.

* Installs and starts `nettrades-spoke.service`.

On the AMD rig with 6 GPUs, the agent starts six `rpc-server` processes, one per GPU, on ports 50052–50057, each pinned with `HIP_VISIBLE_DEVICES=<index>` and the correct `HSA_OVERRIDE_GFX_VERSION`.

### Verify (on the NODE)

```bash

systemctl status nettrades-spoke
# Expected: active (running)

journalctl -u nettrades-spoke -n 50 --no-pager
# Expected to include:
#   "gpus:            6"
#   six lines like "[N] amd AMD Radeon RX 6700 XT (12288 MB) HSA_OVERRIDE=10.3.0"
#   "registered with hub: node_id=<number> ip=<LAN-IP> backends=6"
#   "rpc-server up: pid=<pid> port=5005X device=AMD Radeon..."

ss -ltnp | grep 5005
# Expected: six rpc-server processes on 50052, 50053, 50054, 50055, 50056, 50057
```

### Verify (on the V100)

```bash

curl -s -H "X-API-Key: $(grep LANGGRAPH_API_KEY deploy/docker/.env | cut -d= -f2)" \
    http://localhost:8000/nodes | python3 -m json.tool
```

Expected: one node with `hostname="amd-mining-rig"`, `gpu_count=6`, `vram_total_mb=73728`, and six `host:port` strings in `rpc_backends`.

`is_healthy` may be `false` for the first 20–30 seconds while the health monitor completes its first probe cycle. Re-run the curl after 30 seconds.

### Once the AMD is up

Back on the V100:
```bash

cd ~/nettrades-platform
./scripts/pre-demo-check.sh
```

That script runs seven checks. All should pass with 🎉 Demo ready. If any fail, paste the output and I will trace it.

One question before you move on

You mentioned earlier the AMD rig is a 6× RX 6700 XT miner. Two things to confirm before you run the installer:

* Is ROCm currently installed on the AMD rig? If not, install-spoke.sh will install it, but that adds 15 minutes. You can check with rocminfo — if the command is not found, ROCm is not present.

* Is the rig's LAN IP reachable from the V100? Run from the V100: ping -c 2 <amd-ip>. If it fails, the two machines cannot see each other and the whole demo will not work.

Let me know when the AMD is ready or if either check fails, and I will help you fix it before the deployment starts.


### Common NODE install failures

| Symptom | Cause | Fix | 
|---|---|---|
| `ROCm installation failed` | Repository channel mismatch | Edit `install-spoke.sh` to try `6.3` before `latest`; re-run |
| `Build did not produce an RPC server binary` | llama.cpp changed binary name | `ls /opt/nettrades/llama.cpp/build/bin/` — check for `ggml-rpc-server` |
| `no GPUs detected` | `rocminfo` missing or failed | `sudo apt install rocm-hip-libraries` then re-run with `--skip-build` |
| `HSA_OVERRIDE` not applied | `rocminfo` returned no gfx target | `rocminfo  grep gfx` — if empty, ROCm kernel modules are not loaded |
| `registration failed: HTTP 401` | Token expired or wrong | Re-run `configure-hub-for-spokes.sh` on the V100, use the new token |

### Contabo — Remote inference host (not required for the demo)

Already deployed via `./scripts/nettrades-setup.sh all --force` from a prior session. Provides:

* `http://nettrades.ai:8080/v1` — llama.cpp OpenAI-compatible endpoint

* `http://nettrades.ai:8069` — Odoo (only reachable if the firewall permits)

* `http://nettrades.ai:8000` — LangGraph (only reachable if the firewall permits)

The demo does not depend on this machine. It exists as a "remote brain" talking point or as a network-outage fallback. It is not the primary governance plane.

Do not point the demo Launcher at Contabo. If the ports are firewalled, the demo will fail at the login step. The Launcher on the V100 talks to `localhost:8069`, `localhost:8000`, `localhost:8001/v1`, `localhost:8090` — the V100's own services.

### Dev

Creates a Python venv for editing code. No services.

```bash

./scripts/nettrades-setup.sh dev
```

### Retiring the WSL Coordinator (Windows 10 PC)

If the Windows 10 development PC previously ran as the Coordinator, it must be brought down before any demo session. Two commands and one note:

#### 1. Stop the Docker stack:

```bash

cd ~/nettrades-platform/deploy/docker
docker compose down
```

`down` removes the containers entirely, so they will not restart on Windows reboot. The Docker daemon starting on login finds no containers to recreate.

#### 2. Close the NETTRADES Launcher if it is running on Windows. The Launcher's mDNS advertisement (`bonjour.publish` in `installer/main.js`) is independent of Docker and continues while the Launcher is open.

#### 3. Verify from the V100 that only one Coordinator is advertising:

```bash

avahi-browse -t _nettrades._tcp
# Expected: exactly one line — NETTRADES-v100-subhub
# If two lines, the WSL sub-hub is still advertising; investigate before demoing.
```

The code on the Windows PC remains untouched. Restart it at any time for development:

```bash

cd ~/nettrades-platform/deploy/docker
docker compose up -d
```

Just remember to bring it down again before the next demo.

### Why two Coordinators are a problem

The NODE registers with the IP you give `install-spoke.sh` — that is a direct, unambiguous registration. The mDNS ambiguity matters only in the failure path. If the NODE's heartbeat to the V100 fails three times in a row, `SpokeAgent._rediscover_hub()` runs `avahi-browse _nettrades._tcp` and returns the first Coordinator it finds. If both V100 and WSL are advertising at that moment, the NODE may register with WSL instead of the V100 — a different Odoo, different cluster, different everything. This is exactly the kind of mid-demo failure that looks unexplainable on stage.

Stopping the WSL stack eliminates the ambiguity entirely.

### Cross-platform matrix

| Platform | Dynamo host (vLLM) | Coordinator | GPU-worker NODE | Dev |
|---|---|---|---|---|
| Ubuntu Desktop 24.04 (V100) | ✅ (with sm_70 check) | ✅ | ✅ | ✅ |
| Ubuntu Desktop 24.04 (AMD) | ❌ | ❌ | ✅ | ✅ |
| Ubuntu Server 24.04 | ✅ | ✅ | ✅ | ✅ |
| WSL2 (Windows 11) | ❌ (no V100 passthrough) | ⚠️ (retired from demo path; dev only) | ✅ | ✅ |
| Windows native | ❌ | ❌ | ⏳ (post-demo) | ❌ |
| macOS | ❌ | ⏳ | ⏳ | ✅ (launcher only) |

### Idempotency 

| Role | Marker |
|---|---|
| Dynamo host | `/var/lib/nettrades/vllm/hub-ready` |
| Coordinator | `.phase-2-complete` |
| GPU-worker NODE | `/etc/nettrades/spoke/config.yaml` |
| Dev | `.phase-1-complete` |

Re-running without `--force` is safe and does nothing. Re-running with `--force` repeats the finished steps with the code that is there now; a Coordinator keeps its data. Both installers are safe to re-run after a partial failure, including after the NVIDIA-driver reboot during Phase 0.

### What to do if a role installer fails

The installers are designed to fail loudly. If a phase fails, the script exits non-zero and prints the failing step.

First check: read the last 30 lines of the log. The Coordinator log is at `logs/install-modules-*.log`. The NODE log is the terminal output plus `journalctl -u nettrades-spoke`.

Second check: verify prerequisites. Disk space, RAM, GPU drivers, Docker daemon, SSH server (Ubuntu Desktop does not install it).

Third check: re-run with `--force`. The installers are idempotent.

Do not: hand-edit `.env`, hand-start containers, or manually install modules. If something is broken, fix the script that broke it. The script is the source of truth.