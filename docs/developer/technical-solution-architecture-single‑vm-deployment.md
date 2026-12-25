# Technical Solution Architecture (Single?VM Deployment)

> **Status (ADR-043).** This diagram shows an earlier design, with Odoo in the middle. The
> platform's core is leaving Odoo: the Coordinator keeps its own data, and Odoo
> becomes one of the business systems it can connect to. The current design is
> in [Architecture](architecture.md); the steps are in the
> [Odoo exit plan](odoo-exit-plan.md).

Networks: Docker web network (172.20.0.0/24) for public?facing services; internal network (172.21.0.0/24) for databases and inference engines.

Firewall (UFW): Allow only ports 22 (SSH), 80 (HTTP), 443 (HTTPS), 51820 (WireGuard).

SSL: Traefik automatically obtains Let's Encrypt certificates via HTTP?01 challenge. Port 80 must be open.

---

## Technical Solution Architecture (Single?VM Deployment)

```mermaid
graph TB
    subgraph VM["Ubuntu 24.04 VM (Docker Compose)"]
        Traefik["Traefik v3.6 (reverse proxy + Let's Encrypt)"] --> Odoo & Forgejo & Grafana & LangGraph & NVIDIAdynamo
        Odoo["Odoo 19 CE"] --> PG["(PostgreSQL 16 + pgvector)"] & Valkey["(Valkey 8)"]
        LangGraph["LangGraph Agent"] --> NVIDIAdynamo["NVIDIA dynamo Server"] & llama-cpp["llama.cpp (CPU)"] & MCP["MCP?Odoo Bridge"]
        MCP --> Odoo
    end

    User --> Traefik

```
