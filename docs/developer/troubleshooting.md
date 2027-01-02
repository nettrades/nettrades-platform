# Troubleshooting Guide

This document lists common issues and their solutions for the NETTRADES.AI platform, along with a comprehensive set of diagnostic commands for operators and developers.

**Look at the page 🩺 Diagnosis first**, in the admin console or in the Launcher under Organisation. It says what doesn't work, why, and what to do ([how it works](diagnosis.md)). Does the page itself not open? Then run `./scripts/nettrades doctor` on the server. To ask somebody outside for help, make [one file for them](diagnosis.md#a-file-for-somebody-who-helps) at the end of that page, or with `./scripts/nettrades support-file`.


## Overview

```mermaid
graph TD
    A[Issue Detected] --> B{What is the symptom?}
    
    B -->|"The web address does not open"| C[Services]
    B -->|"GPU node not registering"| D[GPU Node Troubleshooting]
    B -->|"WireGuard connection failed"| E[WireGuard Troubleshooting]
    B -->|"AI inference failed"| F[AI Inference Troubleshooting]
    B -->|"Database issues"| G[Database Troubleshooting]

    C --> C1["nettrades status"]
    C1 --> C2{"Everything PASS?"}
    C2 -->|Yes| C3["Check DNS and firewall"]
    C2 -->|No| C4["nettrades doctor, then the log of that service"]

    D --> D1["Check API key"]
    D1 --> D2["Check WireGuard installed"]
    D2 --> D3["Check nvidia-smi"]
    D3 --> D4{"Agent logs OK?"}
    D4 -->|Yes| D5["Check the NODE on the NODEs screen"]
    D4 -->|No| D6["Reinstall agent"]

    E --> E1["Check wg0 interface"]
    E1 --> E2["Check allowed IPs"]
    E2 --> E3["Check endpoint"]
    E3 --> E4{"Handshake received?"}
    E4 -->|Yes| E5["Tunnel working"]
    E4 -->|No| E6["Check firewall/NAT"]

    F --> F1["Check inference backend"]
    F1 --> F2["Check model loaded"]
    F2 --> F3["Check API endpoint"]
    F3 --> F4{"Request succeeds?"}
    F4 -->|Yes| F5["Check tokens balance"]
    F4 -->|No| F6["Check NVIDIA dynamo logs"]

    G --> G1["Check PostgreSQL running"]
    G1 --> G2["Check pgvector installed"]
    G2 --> G3{"Query works?"}
    G3 -->|Yes| G4["Database OK"]
    G3 -->|No| G5["Check connection string"]

```

## Start here: `nettrades status` and `nettrades doctor`

Two commands give the state of a Coordinator before you reach for the
individual commands below. A third starts what is installed and waits until it
answers. Run them from the repository root.

```bash
./scripts/nettrades status    # one line per subsystem
./scripts/nettrades doctor    # every deployment check, with a fix under each failure
./scripts/nettrades start     # start what is installed
```

`status` prints `PASS`, `WARN` or `FAIL`, the subsystem and a reason:

| Subsystem | Checks | Fails when |
| --- | --- | --- |
| `containers` | `docker compose ps` | a core service is not running (the line names it) |
| `api` | `GET http://127.0.0.1:8000/health` | the Coordinator API does not answer |
| `postgres` | `pg_isready` in the container | PostgreSQL refuses connections |
| `openbao` | `bao status` | OpenBao is not initialised, or is sealed |
| `disk` | free space on the Docker data root | under 5 % free (a `WARN` under 10 %) |
| `backup` | the time `backup.sh` last succeeded | no backup, or older than 24 h (`NETTRADES_BACKUP_MAX_AGE_HOURS`) |

It exits 0 when no line is `FAIL`, so a monitoring job can run it. It reads
no secrets file and prints no token.

`doctor` runs `scripts/verify-deployment.sh` with `DOCTOR=1`. The checks,
and the exit code, are the same as a plain run; each failure also gets a
`Fix:` line with the command to run next. The steps are in
`scripts/lib/doctor-hints.sh`. Add `--verbose` to see each command's output.

When this terminal can't use Docker, both say that in one message, run no check
and exit 1. In a terminal that was opened before the installation they use the
group `docker` by themselves. A check that couldn't look is `not known`: it
doesn't count as passed, and the exit code is 1.

The other verbs: `nettrades backup` runs `scripts/backup.sh` now,
`nettrades version` prints the installed version (the `VERSION` file in a
release, or `git describe` in a checkout), and `nettrades phases` lists the
install phases that have completed.

## Quick Diagnostic Commands

Below is a complete set of commands for diagnosing issues with the NETTRADES platform. These are the same commands used daily by the development and operations teams.

### A. System & Docker Status

```bash
# 1. OS and kernel info
uname -a
cat /etc/os-release

# 2. Docker version and info
docker --version
docker compose version
docker info

# 3. Check if Docker is running
systemctl status docker --no-pager

# 4. List all containers (running and stopped)
docker ps -a

# 5. List all Docker networks
docker network ls

# 6. Check available disk space
df -h

# 7. Check memory usage
free -h

```

### B. Docker Compose Stack Status

```bash

cd ~/nettrades-platform/deploy/docker

# 8. Show all services and their status
docker compose ps

# 9. Show all container logs (combined) — last 100 lines each
docker compose logs --tail=100 2>&1 | tee /root/all-logs.txt

# 10. Check which services failed to start
docker compose ps --filter "status=exited" --filter "status=dead" --filter "status=restarting"

# 11. Show service dependencies (if any)
docker compose config --services

```

### C. PostgreSQL & Database

```bash

# 12. Check PostgreSQL container status and logs
docker compose ps postgres
docker compose logs postgres --tail=50

# 13. Test PostgreSQL connection
docker compose exec -T postgres pg_isready -h 127.0.0.1 -U odoo
docker compose exec -T postgres psql -U odoo -d nettrades_infra -c "SELECT 1" 2>&1

# 14. Check if database tables exist
docker compose exec -T postgres psql -U odoo -d nettrades_infra -c "\dt" 2>&1 | head -20

```

### D. LangGraph Server

```bash

# 15. Check LangGraph container status
docker compose ps langgraph-server

# 16. LangGraph logs (look for errors)
docker compose logs langgraph-server --tail=100

# 17. Test LangGraph health endpoint (from inside container network)
docker compose exec langgraph-server curl -s http://localhost:8000/health 2>&1 || echo "Health check failed"

# 18. Check if LangGraph can reach Dynamo
docker compose exec langgraph-server curl -s http://dynamo:8000/v1/models 2>&1 | head -10
```

### E. Traefik & Routing

```bash

# 19. Traefik container status and logs
docker compose ps traefik
docker compose logs traefik --tail=100

# 20. Which service answers which address, and mistakes in that file
cat traefik/routes.yml
docker compose logs traefik | grep -i "ERR"

# 21. Check if Traefik is listening on ports 80 and 443
netstat -tulpn | grep -E ":(80|443)" || ss -tulpn | grep -E ":(80|443)"

# 22. Test local API endpoint (bypass Traefik)
curl -s http://localhost:8000/health || echo "LangGraph not reachable on port 8000"

```

### F. Environment Variables & Configuration

```bash

# 23. Check .env file (redact sensitive values)
cat ~/nettrades-platform/deploy/docker/.env | grep -v -E "PASSWORD|SECRET|KEY" | head -50

# 24. Check if required variables are set in .env
grep -E "DOMAIN|ADMIN_EMAIL|POSTGRES_PASSWORD|LANGGRAPH_API_KEY|DYNAMO_API_KEY|AUTH_ENABLED|NEXTAUTH_SECRET" ~/nettrades-platform/deploy/docker/.env

```

### G. NVIDIA Dynamo & Inference

```bash

# 25. Dynamo container status
docker compose ps dynamo

# 26. Dynamo logs
docker compose logs dynamo --tail=50

# 27. Test Dynamo API
curl -s http://localhost:8001/v1/models 2>&1 | head -20
```

### H. Network & Domain

```bash

# 28. Check DNS resolution for domain
nslookup nettrades.ai 2>&1 || dig nettrades.ai || host nettrades.ai

# 29. Check if domain resolves to server IP
ping -c 2 nettrades.ai 2>&1

# 30. Check open ports on the server (from outside perspective)
nmap -p 80,443,8000,3002 localhost 2>&1 || echo "nmap not installed"

# 31. Check firewall status
ufw status 2>&1 || echo "UFW not installed or not active"
```

### I. Installation

```bash

# 32. Which phases are complete
./scripts/nettrades phases

```

### Common Errors

#### 1. Virtual Environment Not Found

**Error:** VIRTUAL_ENV: unbound variable or "Virtual environment not found".

**Solution:**

```bash

# Run Phase 1 to create the virtual environment
cd ~/nettrades-platform
./scripts/nettrades-setup.sh dev --force

# Activate the virtual environment
source .venv/bin/activate
```

#### 2. PostgreSQL Connection Failed

**Error:** The Coordinator cannot connect to PostgreSQL.

**Solution:**

```bash

# Check PostgreSQL container status
docker compose ps postgres

# Check PostgreSQL logs
docker compose logs postgres --tail=50

# Is there a password in .env?
grep -q "^POSTGRES_PASSWORD=..*" ~/nettrades-platform/deploy/docker/.env && echo "a password is set"

# Test connection manually
docker compose exec -T postgres psql -U odoo -d nettrades_infra -c "SELECT 1"

```

#### 3. LangGraph Health Check Fails

**Error:** curl http://localhost:8000/health returns non-200.

**Solution:**

```bash

# Check LangGraph logs
docker compose logs langgraph-server --tail=100

# Verify LangGraph can reach PostgreSQL
docker compose exec langgraph-server curl -s http://postgres:5432

# Restart LangGraph
docker compose restart langgraph-server

```

#### 4. Traefik Routing Issues

**Error:** Requests to /api/health return 404 (no rule fits) or 502 (the service doesn't answer).

**Solution:**

```bash

# Check Traefik logs for routing errors
docker compose logs traefik | grep -i "langgraph-api"

# The rules: a file, which Traefik reads again when it changes
cat traefik/routes.yml

# Test route directly
curl -v -H "Host: nettrades.ai" http://localhost/api/health
curl -v -k https://localhost/api/health

# Watch Traefik logs in real-time
docker compose logs traefik -f

```

#### 5. NVIDIA Dynamo Not Starting

**Error:** Dynamo container exits or fails to start.

**Solution:**

```bash

# Check Dynamo logs
docker compose logs dynamo --tail=50

# Verify model exists
ls -la ~/nettrades-platform/deploy/docker/dynamo-data/models/

# Check GPU availability
nvidia-smi

# Restart Dynamo
docker compose restart dynamo

```

### Full Diagnostic Checklist

When troubleshooting, run these commands in order:

```bash

# 1. Check system health
uname -a && df -h && free -h

# 2. Check Docker status
docker info && docker ps -a

# 3. Check stack status
cd ~/nettrades-platform/deploy/docker && docker compose ps

# 4. Check logs for errors
docker compose logs --tail=50 | grep -i "error"

# 5. Check specific services
docker compose logs langgraph-server --tail=30
docker compose logs dynamo --tail=30

# 6. Test endpoints
curl -s -o /dev/null -w "LangGraph: %{http_code}\n" http://localhost:8000/health
curl -s -o /dev/null -w "Dynamo: %{http_code}\n" http://localhost:8001/v1/models

# 7. Check database
docker compose exec -T postgres pg_isready -h 127.0.0.1 -U odoo
```

---

## GPU Node Issues

| Symptom | Quick Check | Likely Fix |
|---------|-------------|------------|
| Node not registering | `nettrades-netsvc status` | [Adding computers](gpu-node-deployment.md) |
| GPU not detected | `nvidia-smi` | Install NVIDIA drivers |
| WireGuard tunnel down | `sudo wg show` | [WireGuard](wireguard.md#when-it-doesnt-work) |

---

## Authentication Issues

| Symptom | Quick Check | Likely Fix |
|---------|-------------|------------|
| 401 Unauthorised | Check `LANGGRAPH_API_KEY` | Update API key in `.env` |
| 402 Payment Required | Token balance | Top up tokens |

---

## Connection Issues

| Symptom | Quick Check | Likely Fix |
|---------|-------------|------------|
| The installation stops with "Port 443 is used by …" | `sudo ss -ltnp "sport = :443"` | Another web server runs on this computer. Stop it, or move it to another port, then run the installation again: it goes on where it stopped |
| SSL certificate error | `curl -v https://domain` | Ensure port 80 is open, DNS correct |
| PostgreSQL connection refused | `sudo systemctl status postgresql` | Start PostgreSQL |
| Redis/Valkey connection | `docker compose exec valkey redis-cli ping` | Restart Valkey |

---

## Log Locations

| Component | Log Location |
|-----------|--------------|
| **LangGraph** | `docker compose logs langgraph` |
| **NODE on Linux** | `journalctl -u nettrades-node -f` |
| **PostgreSQL** | `docker compose logs postgres` |

---

## Common Docker Commands

```bash
# Check all services
docker compose ps

# View logs
docker compose logs --tail=100 <service>

# Restart a service
docker compose restart <service>

# Update and restart all
docker compose pull && docker compose up -d

# Execute a command in a container
docker compose exec langgraph-server bash

```

- **`LLM_BASE_URL` must be the host IP, not `localhost`** (from 10-19 §6.1). The
  container cannot resolve `localhost` to the host.
- **Launcher `--no-sandbox` on Ubuntu 24.04** (from 10-24 §5.2) — Electron needs
  either unprivileged user namespaces or `--no-sandbox`.
- **Wait 30 s after `langgraph-server` restart before running the rehearsal**
  (from 10-27 §4) — otherwise pre-flight fails.

Next Steps

Quick Start — Deployment guide

Single VM Deployment — Detailed deployment

System Requirements — Requirements