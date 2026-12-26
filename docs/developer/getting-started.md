# Getting Started with NETTRADES

NETTRADES has two installation paths depending on your needs.

## Path A: The Desktop Node (Mass Market)
Use this if you want to run AI locally on your laptop or workstation without Docker or WSL.

1. **Download:** Go to the Releases page and download the installer for your OS:
   - Windows: `NETTRADES-Setup.exe`
   - macOS: `NETTRADES.dmg`
   - Linux: `NETTRADES.AppImage`
2. **Install:** Run the installer. No terminal commands required.
3. **Launch:** Open the NETTRADES Launcher. It will automatically detect your GPU (NVIDIA, AMD, Intel, or Apple Silicon).
4. **Download a Model:** Go to the "Models" tab and download a recommended model (the UI will show a green badge if the model fits your VRAM).
5. **Chat:** Go to the "AI Chat" tab and start chatting.

*To pool GPUs across multiple machines, click "Join Fabric" in the Launcher and enter the IP address of the Coordinator.*

## Path B: The Coordinator (Enterprise / Server)
Use this if you are deploying the governance plane, managing multiple Nodes, or integrating with an ERP via MCP.

**Requirements:** Ubuntu 24.04 (or WSL2), Docker, 16GB+ RAM.

1. **Clone the repository:**
   ```bash
   git clone -b main https://github.com/nettrades/nettrades-platform.git
   cd nettrades-platform
   ```

2. **Run the automated setup to destroy and rebuild everything:**

```bash

chmod +x scripts/*.sh
./scripts/destroy-rebuild.sh
```

3. **Open `https://localhost/chat`** (or `https://` and your domain name or IP address, then `/chat`). `./scripts/nettrades first-sign-in` shows the account for your first sign-in.


---

# System Requirements

## NETTRADES Node (Desktop)
The Node is a native binary. It does **not** require Docker, Python, or WSL.
- **OS:** Windows 10/11, macOS 13+, or Ubuntu 22.04+
- **RAM:** 8 GB minimum (16 GB recommended)
- **GPU:** 
  - NVIDIA (CUDA 12.0+)
  - AMD (ROCm 6.0+ or Vulkan)
  - Apple Silicon (Metal)
  - *CPU-only mode is supported but slow.*
- **Disk Space:** 20 GB (for OS + 1 model)

## NETTRADES Coordinator (Enterprise Server)
The Coordinator requires Docker and is designed for Linux servers.
- **OS:** Ubuntu 24.04 LTS (Bare metal or WSL2 for dev)
- **RAM:** 32 GB minimum (64 GB recommended for concurrent agents)
- **CPU:** 8 Cores minimum
- **Disk Space:** 100 GB+ (SSD required for PostgreSQL)

## Hardware Compatibility
- **NVIDIA:** Volta (V100), Ampere (A100, RTX 30/40 series), Ada (RTX 40 series), Hopper (H100), Blackwell (RTX 50 series).
- **AMD:** RDNA2 (RX 6000 series), RDNA3 (RX 7000 series). Note: Consumer cards (e.g., RX 6700 XT) require `HSA_OVERRIDE_GFX_VERSION=10.3.0` (handled automatically by the Node).
- **Apple:** M1, M2, M3, M4 families.




## WSL2 Installation

## Step 1: Install WSL2 (Windows Only)

### 1.1 If on windows also enable WSL and Virtual Machine Platform

Open PowerShell as Administrator and run these command:

```powershell

Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Windows-Subsystem-Linux

# Restart when prompted
Enable-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform

# Restart again
wsl --set-default-version 2

```

### 1.2 Install Ubuntu 24.04

Open Microsoft Store, search for "Ubuntu 24.04", and install it.

Launch Ubuntu and complete the initial setup.

## Step 2: Clone the Repository (WSL)

Inside your WSL terminal carry on with the the remaining scripts:


```bash
# Upgrade Ubuntu if it is a new machine
apt update && apt upgrade -y
# Clone the repository
cd /mnt/c/
git clone -b dev-deployment1 https://github.com/nettrades/nettrades-platform.git
cd /mnt/c/nettrades-platform

```

## Step 3: Set Up the Development Environment

### 3.1 Make Scripts Executable

```bash

# If you want to rerun everything and over write everything
rm -f .phase-*-complete

# Make the script executable
chmod +x scripts/*.sh
chmod +x scripts/lib/*.sh
chmod +x launcher/*.js
chmod +x scripts/nettrades-setup.sh

```

### 3.2 Run the Deployment

```bash

# Run the full deployment (automatic)
sudo ./scripts/nettrades-setup.sh all --force

```


### 3.3 On a new Ubuntu Server 

If it a totally new installation on a new Ubuntu Server run these commands

```bash

# Update the system
apt update && apt upgrade -y

# Clone the repository
cd /root
git clone -b dev-deployment1 https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform

# Make the script executable
chmod +x scripts/nettrades-setup.sh

# Run the full deployment
sudo ./scripts/nettrades-setup.sh all --force

```

The --force overwrites everything so don't use this on an existing system.

## Deployment Phases

	

| Phase | Description |
|------|--------|
| **Phase 0** | System Preparation & Hardening (Docker, UFW, SSH, WireGuard, fail2ban) |
| **Phase 1** | Development Environment (Python virtual environment, dependencies) |
| **Phase 2** | Single-VM Deployment (Docker Compose, Odoo, LangGraph, Dynamo, llama.cpp) |
| **Phase 3** | Kubernetes Scaling (optional — future) |
| **Phase 4** | Module Installation (NETTRADES Odoo modules) |
| **Phase 5** | Monitoring Setup (Prometheus, Grafana) |

## After Deployment

### Check Services

```bash

cd /root/nettrades-platform/deploy/docker
docker compose ps

```


## Step 4: Building the Launcher Installer

An installer holds the Launcher, the NODE's daemon and its AI engine, so the
person who installs it needs nothing else. The files are in `launcher/dist`
when the build is finished.

```bash
cd launcher
npm install
npm run build:win     # or build:linux, build:linux-arm64, build:mac
```

| Installer | Build it on | What it needs, besides Node.js 22.12 or later and Go |
|---|---|---|
| Windows (`.exe`) | Windows, in WSL | Wine in WSL; on Windows, Visual Studio or its free Build Tools with "Desktop development with C++" |
| Linux (`.AppImage`, `.deb`) | Linux or WSL | |
| macOS (`.dmg`, `.zip`) | A Mac | Apple's command line tools |

Go may be older than the version that `nettrades-netsvc/go.mod` asks for: it
then downloads that version by itself.

**Windows.** The engine needs three files of the Visual C++ runtime, which a
new Windows doesn't have. The build takes them from the newest Visual Studio
on the computer. To see where it finds them, or to give it another folder:

```bash
bash scripts/build-node-bundle.sh vc-runtime
VCRT_DIR="/mnt/c/some/folder" npm run build:win
```

The first Windows build also makes the WireGuard files, in a Docker container.
That takes five to ten minutes, once.

At the end of every build, `scripts/check-node-bundle.py` reads which
libraries the daemon and the engine need, and stops the build when one is
neither in the installer nor a part of the operating system.

To start the Launcher without building an installer:

```bash
npm start
```

## Step 5: Updating Dependencies

Before release, update the lock files:

```bash

cd /mnt/c/nettrades-platform
pip install pip-tools
pip-compile requirements.in -o requirements-lock.txt
pip-compile requirements-dev.in -o requirements-dev-lock.txt
```

Commit the lock files.

To generate hashes for security (recommended), add --generate-hashes:

```bash

pip-compile requirements.in -o requirements-lock.txt --generate-hashes
pip-compile requirements-dev.in -o requirements-dev-lock.txt --generate-hashes
```

## Step 6: Accessing Services

After deployment, access the platform at:
		
| Service | URL | Notes |Credentials |
|-------------|---------|-------------|---------|
| Odoo | http://localhost:8069 | ERP, Marketplace, AI Hub | admin / (from .env) |
| LangGraph API | http://localhost:8000 | Agent orchestration | Bearer token (from .env) |
| Grafana | http://localhost:3001 | Monitoring dashboards | admin / (from .env) |
| Chat | `https://your-address/chat` | Chat interface | Your NETTRADES account. The first one: `./scripts/nettrades first-sign-in` |
| Administration | `https://your-address/admin` | Settings, models, NODEs, backups, change history | The same account |
| llama.cpp UI | http://localhost:8080 | CPU inference fallback | No login required |
| Dynamo API | http://localhost:8001 | NVIDIA Dynamo inference | |


### First Steps

#### 1. Sign in

On the server, run:

```bash
./scripts/nettrades first-sign-in
```

It shows the address, the e-mail address and the first password. Open the address in your browser, sign in, and choose your own password. You are the owner now and can invite other people ([Identity and sign-in](identity.md)).

If the address is an IP address or `localhost`, the browser warns about the certificate, because the server made it itself.

#### 2. Download a Model

Click **Models -> Download Model** -> Select a model (e.g., Gemma 4 E4B) -> Click **Download**

#### 3. Start Chatting

Click **Chat** -> Type a message -> Press Enter

#### 4. Manage GPUs

Click **GPUs -> Scan** to detect available GPUs -> **Register GPU** to add to the marketplace

#### 5. Add a VPN Peer

Click **Network -> Add Peer** -> Enter a name -> Click **Add Peer** -> Get a QR code for mobile


### Test Endpoints

```bash

curl http://localhost:8069  # Odoo
curl http://localhost:8000/health  # LangGraph

```

### View Logs

```bash

docker compose logs --tail=50

```


## Step 7: Checking Services Are Up

After deployment, verify all services are running:
```bash

cd /root/nettrades-platform/deploy/docker
docker compose ps
```

Test individual endpoints:

```bash

curl http://localhost:8069  # Odoo
curl http://localhost:8000/health  # LangGraph
```

## Step 8: Viewing Logs

```bash

# LangGraph logs
docker compose logs langgraph-server
docker compose logs langgraph-server --tail=20

# PostgreSQL logs
docker logs docker-postgres-1 --tail=50

# Check PostgreSQL process
docker exec docker-postgres-1 ps aux | grep postgres

# Test PostgreSQL connection
docker exec -it docker-postgres-1 psql -U odoo -d odoo -c "SELECT 1"
```

## Step 9: Testing Traefik Routing

Verify the API route is working correctly:

```bash

# Test with Host header
curl -v -k -H "Host: nettrades.ai" https://localhost/api/health

# Check Traefik logs for the request
docker compose logs traefik | grep "api/health"

# Check Traefik router configuration
docker compose logs traefik | grep "langgraph-api"

# Inspect container labels
docker inspect langgraph-server --format='{{json .Config.Labels}}' | jq | grep "entrypoints"
```

You should see:

```text

"traefik.http.routers.langgraph-api.entrypoints": "web,websecure"

```

## Step 10: Full Diagnostic Commands

For comprehensive troubleshooting, use the diagnostic commands in the Troubleshooting Guide.

Key commands:

```bash

# Check all services
docker compose ps

# View combined logs
docker compose logs --tail=100 2>&1 | tee /root/all-logs.txt

# Check failed services
docker compose ps --filter "status=exited" --filter "status=dead" --filter "status=restarting"
```

Step 11: Common Developer Tasks

### Reinstalling Modules

```bash

cd /root/nettrades-platform
./scripts/install-modules.sh --force
```

### Full Redeployment

```bash

cd /root/nettrades-platform
rm -f .phase-*-complete
sudo ./scripts/nettrades-setup.sh all --force
```

### Restarting Services

```bash

cd /root/nettrades-platform/deploy/docker
docker compose restart odoo
docker compose restart langgraph-server
docker compose restart dynamo

```


## Troubleshooting

For detailed diagnostic commands, see the [Troubleshooting Guide](troubleshooting.md).

## Quick Checks

```bash

# Check if deployment completed
ls -la /tmp/nettrades-phase2-completed

# Check PostgreSQL connection
docker compose exec -T postgres pg_isready -U odoo

# Check LangGraph health
curl -s http://localhost:8000/health

```

## Next Steps

[Single VM Deployment](single-vm-deployment.md) — Detailed deployment guide

[GPU Node Deployment](gpu-node-deployment.md) — Add GPU nodes

[Backup & Restore](backup-and-restore.md) — Backup your data

[Performance Tuning](performance-tuning.md) — Optimise performance

[Troubleshooting](troubleshooting.md) — Common issues and solutions

[Building Agents](building-agents.md) — Create custom LangGraph agents

[Building Odoo Modules](building-odoo-modules.md) — Extend the platform

[API Reference](api-reference.md) — API documentation