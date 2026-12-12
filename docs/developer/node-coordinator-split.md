# Node / Coordinator Split

## What is a Node?
A computer running the NETTRADES Node agent. It can serve models, chat locally, and join a Fabric. It does **not** require Odoo, Postgres, Docker, or a Coordinator. It is a **native Go binary**.

## What is a Coordinator?
A role any Node can take. It provides governance (identity, API keys, budgets, audit, tenancy) and control (registry, routing, failover). It works with **no Odoo**. It runs in **containers** (Docker/Podman) on Linux, Windows, macOS, or Edge.

## What is the AI Fabric?
The network formed by Nodes plus a Coordinator. "Fabric" is the network; "Node" is the computer; "NETTRADES" is the software.

## What is optional?
- Odoo MCP server (fast path: `odoo-proxy`; standard path: MCP)
- n8n bridge
- Agent Studio (visual builder)
- GPU marketplace (deferred)
- Odoo is optional; the Coordinator works with no ERP.

## Install targets
- **Node:** download → first token < 5 minutes, zero terminal, **no Docker, no WSL**.
- **Second Node joins:** < 60 seconds via mDNS or join code.
- **Coordinator:** separate install (Docker/Podman). The Node can join it via URL.