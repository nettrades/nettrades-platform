# NETTRADES.AI Platform

Welcome to the NETTRADES.AI documentation!

## Quick Start

| I want to... | Start here |
|--------------|------------|
| **Get started** | [Getting Started →](developer/getting-started.md) |
| **Use the platform** (as a company, freelancer, or job-seeker) | [User Guide →](user/index.md) |
| **Develop or deploy** | [Developer Guide →](developer/index.md) |
| **Contribute to the project** | [Governance →](governance/index.md) |
| **Understand key terms** | [Glossary →](developer/glossary.md) |

---

## What is NETTRADES.AI?

NETTRADES is the Sovereign AI platform for the autonomous enterprise. It turns the computers an organisation already owns into its own private AI, and lets AI agents work with its business systems, where people stay in control of every change.

It is [source-available](https://github.com/nettrades/nettrades-platform/blob/main/LICENSE.txt). Its **AI Router** lets an organisation control its AI infrastructure from a single dashboard.

Organisations can decide to keep everything local or decide which types of requests are processed locally and which types of requests are routed to remote providers or a GPU marketplace, at peak time, based on administrative settings.

### Core Capabilities

[Capabilities and use cases](developer/capabilities-and-use-cases.md) says which of these work today and which are planned.

- **🧠 Sovereign AI Router** – Route requests between local and remote brains based on intent, company policy and GPU capacity
- **🎮 NVIDIA Dynamo** – Production-grade distributed inference with vLLM and llama.cpp fallback
- **🤖 Agentic AI** – LangGraph-based multi-agent system for autonomous enterprise operations
- **💰 Distributed GPU Marketplace** – Companies and freelancers can share idle GPUs to run inference and fine-tuning, earning tokens
- **📊 Self-Improving AI (the expert loop)** – experts review AI answers ("Ask Someone", "Good Answer"); their corrections fine-tune your organisation's own models, and a new version goes live only after passing an evaluation gate (ADR-039; prototype today, rebuilt on the Coordinator in M3–M4)
- **📚 [Answers from your documents](user/documents.md)** – with the passages they come from, on your own computers
- **🧩 [Assistants that you build](user/assistants.md)** – without code: instructions, a model and your documents, for you alone or for everybody in the workspace
- **🧠 [A memory that you control](user/memory.md)** – the assistant remembers what you tell it to, only for you, and you can change or delete it
- **🙋 [Ask Someone](user/ask-someone.md)** – a colleague who knows the subject checks an answer of the AI or answers instead; paid outside experts through the HUB come later
- **⚖️ Fairness & Bias Detection** – each AI model is checked for treating people alike, with made-up questions that differ only in the person; an administrator decides about the result ([more](user/fairness.md))
- **🔒 Secure & Sovereign** – WireGuard VPN, gVisor isolation, and full on-premise deployment options
- **🎮 Steam-like Launcher** – One-click deployment, GPU detection, model management, node discovery, and WireGuard VPN management

---

## Key Features at a Glance

| Feature | Description |
|---------|-------------|
| **🤖 AI Agents** | LangGraph-based recruitment, freelancing, lead generation, GPU management, vision, and action agents |
| **🎮 GPU Marketplace** | Share idle GPUs or rent capacity for inference and fine-tuning |
| **🧠 Self-Improving AI** | Expert review and "Good Answer" voting feed fine-tuning of your own models, promoted only through an evaluation gate (ADR-039) |
| **🙋 Expert Help** | [Ask Someone](user/ask-someone.md) – have an answer checked by an expert in your organisation |
| **⚖️ Fairness & Bias** | [Checks of each model](user/fairness.md) with paired questions, the four-fifths rule, history and decisions |
| **🔒 Secure & Sovereign** | WireGuard VPN, gVisor isolation, and full on-premise deployment options |
| **🎮 Launcher** | Steam-like interface for one-click deployment, GPU management, and chat |
| **🌐 mDNS Discovery** | Automatic discovery of other NETTRADES nodes on your network |

---

## Who Is This For?

| Role | What You Can Do |
|------|-----------------|
| **🏢 Companies** | Post jobs, find candidates, manage hiring pipelines, share idle GPUs, run sovereign AI |
| **💼 Freelancers** | Find projects, submit proposals, manage milestones, earn tokens |
| **👨‍💻 Job Seekers** | Find jobs, apply with one click, track applications |
| **👨‍🔬 Experts** | Check and correct the AI's answers for colleagues; paid work for other organisations later |
| **🔬 Researchers** | Post research projects, find partners, collaborate |
| **👨‍💻 Developers** | Build custom agents, connect business systems, contribute to the platform. Deploy, manage, and scale the platform  |
| **🏠 Home Users** | Chat with AI, run local models, earn passive income by sharing GPU |

---

## Technology Stack

| Component | Version | Purpose |
|-----------|---------|---------|
| **Keycloak** | 26 | Sign-in, also through your own identity provider |
| **OpenBao** | 2.7 | Secrets |
| **PostgreSQL + pgvector** | 16 | Business data, vector embeddings, LangGraph checkpoints |
| **Valkey** | 8 | Session storage, ORM cache, bus notifications |
| **LangGraph** | ≥1.2.0 | Multi-agent orchestration, durable execution |
| **NVIDIA Dynamo** | 1.2.1 | Distributed inference engine with vLLM and llama.cpp |
| **vLLM** | Latest | GPU-accelerated inference |
| **llama.cpp** | Latest | CPU inference fallback |
| **Traefik** | v3.6.13 | Reverse proxy with Let's Encrypt SSL |
| **WireGuard** | kernel | VPN mesh for secure node-to-node communication |
| **gVisor** | Latest | Container isolation for security hardening |
| **Prometheus** | Latest | Metrics collection and monitoring |
| **Grafana** | Latest | Visualisation and dashboards |
| **mDNS/Avahi** | Latest | Automatic node discovery |

---

## Architecture Overview

```
┌────────────────────────────────────────────────────────────────────┐
│                          NETTRADES LAUNCHER (Electron)             │
│                   Primary Interface – Steam-like Experience        │
├────────────────────────────────────────────────────────────────────┤
│                                                                    │
│ ┌────────────┐ ┌──────────┐ ┌──────────┐ ┌────────────┐ ┌─────────┐│
│ │  🏠 HOME    │ │  💬 CHAT │ │ 🎮 MODELS │ │ 🌐 NETWORK │ │💰 MARKET││
│ │  Dashboard │ │  AI Chat │ │ Library  │ │ Nodes/VPN  │ │ GPUs    ││
│ └────────────┘ └──────────┘ └──────────┘ └────────────┘ └─────────┘│
│                                                                    │
│ ┌──────────┐ ┌───────────┐ ┌─────────┐ ┌────────────┐ ┌───────────┐│
│ │🎯 TRAIN  │ │ 🤖 AGENTS │ │ 📋 QUEUE │ │ 📈 MONITOR │ │ ⚙️ SETUP  ││
│ │Fine-Tune │ │ Manage    │ │ Tasks   │ │ Health     │ │ Deploy    ││
│ └──────────┘ └───────────┘ └─────────┘ └────────────┘ └───────────┘│
│                                                                    │
└────────────────────────────────────────────────────────────────────┘
                                     │
                                     ▼
┌────────────────────────────────────────────────────────────────────┐
│                            BACKEND SERVICES                        │
├────────────────────────────────────────────────────────────────────┤
│                                                                    │
│ ┌───────────┐ ┌────────────┐ ┌───────────┐┌───────────┐ ┌─────────┐│
│ │ KEYCLOAK  │ │ LANGGRAPH  │ │ DYNAMO    ││ LLAMA.CPP │ │POSTGRES ││
│ │ Sign-in   │ │ Agents     │ │ NVIDIA    ││ Fallback  │ │+pgvector││
│ │ People    │ │Orchestrator│ │ Inference ││ CPU       │ │ RAG     ││
│ └───────────┘ └────────────┘ └───────────┘└───────────┘ └─────────┘│
│                                                                    │
│ ┌────────┐ ┌──────────┐ ┌────────────┐ ┌────────────┐ ┌──────────┐ │
│ │ VALKEY │ │ TRAEFIK  │ │ PROMETHEUS │ │ GRAFANA    │ │ WIREGUARD│ │
│ │ Cache  │ │ Proxy/SSL│ │ Metrics    │ │ Dashboards │ │ VPN Mesh │ │
│ └────────┘ └──────────┘ └────────────┘ └────────────┘ └──────────┘ │
│                                                                    │
└────────────────────────────────────────────────────────────────────┘
```


---

## HUB / Coordinator / NODE Architecture

The NETTRADES platform uses a three-tier architecture:

- **HUB (nettrades.ai)**: Cross-tenant services — federation registry, marketplace, and global services
- **Coordinator**: Per-network governance and control plane, managed by company administrators
- **NODE**: The per-computer agent and inference engine; works standalone or enrolled with one Coordinator

Computers of different networks are connected through an encrypted WireGuard VPN. Whether a request may leave the organisation is decided by the [operational mode](https://github.com/nettrades/nettrades-platform#-operational-modes) that the administrator chooses. 100% Sovereign AI is the default: every AI request is answered on the organisation's own computers.

---

## Next Steps

- [Getting Started](developer/getting-started.md) – Choose your path
- [User Guide](user/index.md) – Full user documentation
- [Developer and Operations Guide](developer/index.md) – Build and extend