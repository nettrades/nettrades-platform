# Single VM Deployment (Docker Compose)

> **Status (ADR-043).** This diagram shows an earlier design, with Odoo in the middle. The
> platform's core is leaving Odoo: the Coordinator keeps its own data, and Odoo
> becomes one of the business systems it can connect to. The current design is
> in [Architecture](architecture.md); the steps are in the
> [Odoo exit plan](odoo-exit-plan.md).

This guide walks you through deploying the NETTRADES.AI platform on a single Ubuntu 24.04 virtual machine using Docker Compose.

## Architecture Diagram

```mermaid
graph TB
    subgraph VM["Ubuntu 24.04 VM (Docker Compose)"]
        Traefik["Traefik v3.6 (reverse proxy + Let's Encrypt)"]
        Traefik --> Odoo
        Traefik --> Grafana
        Traefik --> LangGraph
        Traefik --> Redirector

        Odoo["Odoo 19 CE"] --> PG["PostgreSQL 16 + pgvector"]
        Odoo --> Valkey["Valkey 8"]

        LangGraph["LangGraph Agent"] --> Dynamo["NVIDIA Dynamo"]
        LangGraph --> llama_cpp["llama.cpp (CPU Fallback)"]
        LangGraph --> OdooProxy["Odoo Proxy"]

        Dynamo --> vLLM["vLLM (GPU)"]
        Dynamo --> llama_cpp

        Redirector["Redirector (nginx)"] --> LandingPage["Landing Page"]

        Prometheus["Prometheus"] --> Odoo
        Prometheus --> PG
        Prometheus --> LangGraph

        Grafana["Grafana"] --> Prometheus
    end

    User["End User"] --> Traefik
    User --> Launcher["NETTRADES Launcher (Electron)"]
    Launcher --> Odoo
    Launcher --> LangGraph
    Launcher --> Dynamo

```

## Prerequisites

	
| Requirement | Details |
|---------|-------------|
| **OS** | 	Ubuntu 24.04 LTS (or WSL2 on Windows) |
| **CPU* | 	4+ cores (8+ recommended) |
| **RAM* | 	16 GB minimum (32 GB+ recommended) |
| **Storage* | 	150 GB minimum (SSD recommended) |
| **Docker* | 	Docker Engine 26+ with Docker Compose plugin |
| **Python* | 	Python 3.10+ |
| **GPU* | 	Optional – NVIDIA GPU with drivers for GPU acceleration |
| **Network* | 	Ports 80, 443 open (for Let's Encrypt) |


## One-Command Deployment

The fastest way to deploy:

```bash

# Clone the repository
git clone https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform

# Make the script executable
chmod +x scripts/nettrades-setup.sh

# Run the full deployment
./scripts/nettrades-setup.sh all

```

## Deployment Phases

| Phase | Description |
|---|---|
| **Phase 0** | System Preparation & Hardening (Docker, UFW, SSH, WireGuard, fail2ban) |
| **Phase 1** | Development Environment (Python virtual environment, dependencies) |
| **Phase 2** | Single-VM Deployment (Docker Compose, Odoo, LangGraph, Dynamo, llama.cpp) |
| **Phase 3** | Kubernetes Scaling (optional – future) |
| **Phase 4** | Module Installation (NETTRADES Odoo modules) |
| **Phase 5** | Monitoring Setup (Prometheus, Grafana) |
| **Phase 6** | The inference engine for the graphics cards it finds |


## Inference Architecture

   LAYER 1: NVIDIA Dynamo (Primary – GPU-accelerated)
   * Production-grade distributed inference runtime 
   * Disaggregated serving (prefill/decode separation)
   * KV cache-aware routing                         
   * Built-in fault tolerance and health checking   
   * OpenAI-compatible API                         
   * Supports vLLM for GPU inference                 


   LAYER 2: vLLM (GPU Inference)                     
   * High-performance LLM inference engine            
   * PagedAttention for efficient memory management  
   * Supports multiple GPU architectures            
   OR                                                 
   llama.cpp with CPU                             
   (NVIDIA Dynamo   could also use llama.cpp with CPU  



  LAYER 3: llama.cpp (CPU Fallback – Zero Dependency)
  * CPU inference with GGUF models                      
  * No GPU required                                    
  * Works immediately after deployment              


## Services Overview


| Service | Port | Purpose |
|---------|-------------|-----------|
| **Traefik** | 80, 443 | Reverse proxy with Let's Encrypt SSL |
| **Odoo** | 8069 | ERP, Marketplace, AI Hub (Governance Layer) |
| **Odoo Proxy** | 8090 | HTTP JSON-RPC shim for Odoo |
| **LangGraph** | 8000 | Multi-agent orchestration with state persistence |
| **NVIDIA Dynamo** | 8001 | Primary inference engine (vLLM + llama.cpp) |
| **llama.cpp** | 8080 | CPU inference fallback |
| **NETTRADES-UI** | 3002 (this computer only) | Chat and administration, through Traefik |
| **PostgreSQL** | 5432 | Database with pgvector |
| **Valkey** | 6379 | In-memory store (sessions, cache, bus) |
| **Prometheus** | 9090 | Metrics collection |
| **Grafana** | 3001 | Visualisation dashboards |
| **Redirector** | 80 | Landing page redirector |
| **WireGuard** | 51821 | Admin VPN server |

## Accessing Services

After deployment, access the platform at:


| Service	| URL | Credentials |
|---------|-------------|---------|
| **Chat** | `https://your-domain/chat` | Your NETTRADES account. The first one: `./scripts/nettrades first-sign-in` |
| **Administration** | `https://your-domain/admin` | The same account |
| **Odoo** | `https://your-domain/odoo` | admin / (from .env) |
| **Grafana** | `https://grafana.your-domain` | admin / (from .env) |
| **Prometheus** | `https://prometheus.your-domain` | admin / (from .env) |
| **llama.cpp UI** | `http://localhost:8080` | 	No login required |
| **Dynamo API** | `http://localhost:8001/v1` | Bearer token (from .env) |

## Security Hardening


The deployment automatically applies security hardening:

| Security Feature | Description |
|---------|-------------|
| **SSH Hardening** | Root login disabled; SSH key from anywhere, password sign-in only from the admin VPN and the server's private LAN; fail2ban on port 22 |
| **UFW Firewall** | Only necessary ports open (22, 80, 443, 51821) |
| **WireGuard VPN** | Secure admin VPN server on port 51821 |
| **gVisor** | Container isolation for CPU services (Odoo, LangGraph) |
| **fail2ban** | Protection against brute force attacks |
| **RBAC** | Role-based access control in Odoo |
| **Audit Logging** | All administrative actions logged |


## GPU Support


## NVIDIA GPU Setup

If you have an NVIDIA GPU, the deployment will automatically:

* Detect the GPU using nvidia-smi

* Install NVIDIA drivers (version 550+)

* Install NVIDIA Container Toolkit

* Configure Docker for GPU runtime


## AMD GPU Setup

For AMD GPUs (ROCm):

* Detect the GPU using rocminfo

* Install ROCm drivers (if not present)

* Install ROCm container runtime


## Intel GPU Setup

For Intel GPUs:

* Detect the GPU using clinfo

* Install Intel GPU drivers (intel-gpu-tools, intel-opencl-icd)




## Troubleshooting


### Check Service Status

```bash

cd ~/nettrades-platform/deploy/docker
docker compose ps
```

### View Logs

```bash

# All services
docker compose logs

# Specific service
docker compose logs odoo
docker compose logs langgraph-server
docker compose logs dynamo
```

### Restart Services

```bash

docker compose restart odoo
docker compose restart langgraph-server
docker compose restart dynamo
```

### Full Redeployment

This repeats the installation with the code that is here now and keeps the data.
To start from nothing, use `--reset-data` instead: it says what it deletes and
asks first.

```bash

cd ~/nettrades-platform
./scripts/backup.sh
./scripts/nettrades-setup.sh coordinator --force
```

## Next Steps

* [NVIDIA Dynamo Integration](nvidia-dynamo-integration.md) – Dynamo integration guide

* [Security Policy](../governance/security.md) – Container isolation

* [Adding computers with GPUs](gpu-node-deployment.md)

* [Backup & Restore](backup-and-restore.md) – Backup your data

* [Performance Tuning](performance-tuning.md) – Optimise performance

* [Troubleshooting](troubleshooting.md) – Common issues and solutions