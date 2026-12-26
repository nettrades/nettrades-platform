# Development Environment Reference

## Host

- OS: WSL2 on Windows
- Distribution: Ubuntu 24.04 (assumed from apt paths)
- Kernel: Microsoft WSL kernel (see `/proc/version`)
- Primary GPU: NVIDIA GeForce RTX 5070 Ti (16 GB VRAM)
- GPU driver: installed on Windows, exposed via WSL CUDA

## Toolchain

| Tool | Version | Where |
|---|---|---|
| Python | 3.12.3 | `/usr/bin/python3` |
| pip | latest | `/usr/bin/pip3` |
| Node.js | 20.20.2 | system PATH |
| npm | 10.8.2 | system PATH |
| Docker | latest | installed on Windows, exposed to WSL |
| Docker Compose | 5.5.1 | `docker compose` |
| uv | 0.12.10 | `~/.local/bin/uv` |
| Wine | (optional) | for Windows launcher builds |

## Paths

| Purpose | Path |
|---|---|
| Project root | `~/nettrades-platform` |
| Python venv | `~/nettrades-platform/.venv` |
| Docker compose file | `~/nettrades-platform/deploy/docker/docker-compose.yaml` |
| .env file | `~/nettrades-platform/deploy/docker/.env` |

## Ports

| Service | Host port | Container port | Protocol |
|---|---|---|---|
| AI Chat UI | 3002 | 8000 | HTTP |
| LangGraph | 8000 | 8000 | HTTP |
| Dynamo | 8001 | 8000 | HTTP |
| llama.cpp | 8080 | 8080 | HTTP |
| RPC master | 8081 | 8080 | HTTP |
| PostgreSQL | (internal) | 5432 | TCP |
| Valkey | (internal) | 6379 | TCP |
| Grafana | 3001 | 3000 | HTTP |
| Prometheus | 9090 | 9090 | HTTP |
| Traefik HTTP | 80 | 80 | HTTP |
| Traefik HTTPS | 443 | 443 | HTTPS |
| WireGuard (hub) | 51820 | 51820 | UDP |
| WireGuard (admin) | 51821 | (n/a) | UDP |
| RPC worker (per NODE) | 50052 | 50052 | TCP |

## Database


The platform runs a single PostgreSQL instance with these databases:

1. **`nettrades_infra`**: what the Coordinator keeps, see [database-schema.md](docs/developer/database-schema.md).
2. **`checkpoints`**: the conversations with the agents.
3. **`keycloak`**: accounts and sign-in.

## First sign-in

`./scripts/nettrades first-sign-in` shows the first administrator's address, e-mail address and password.

## External Dependencies

| Dependency | Purpose | Where configured |
|---|---|---|
| ModelScope mirror | HF and GGUF model downloads | `scripts/download-model.sh` |
| WireGuard tools | NODE tunnel management | system apt |
| NVIDIA Container Toolkit | GPU access in containers | system config |
| bcrypt (Python) | Prometheus password hashing | venv |