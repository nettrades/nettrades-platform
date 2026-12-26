<!--
=============================================================================
NETTRADES Sovereign AI Platform
=============================================================================
FILE: README.md

PURPOSE:
  This is the main landing page for the NETTRADES platform on GitHub.
  It provides a comprehensive overview of the project, its architecture,
  technology stack, and links to all documentation.

  The README is designed to be:
  - Self-contained – gives a complete picture of the project
  - Navigable – clear sections with links to deeper documentation
  - Professional – follows the patterns of leading open-source projects
  - Up-to-date – reflects the latest architecture and modules

=============================================================================
-->

<p align="center">
  <img src="FutureOfWork.jpg" alt="NETTRADES.AI Banner" width="100%">
</p>

<h1 align="center">NETTRADES Sovereign AI Platform</h1>

<p align="center">
  <a href="LICENSE.txt">
    <img src="https://img.shields.io/badge/License-NETTRADES%20Source--Available%201.0-blue" alt="License: NETTRADES Source-Available 1.0">
  </a>
  <a href="COMMERCIAL-LICENSE.md">
    <img src="https://img.shields.io/badge/License-Commercial-green" alt="Commercial License">
  </a>
  <a href="https://github.com/nettrades/nettrades-platform/releases">
    <img src="https://img.shields.io/github/v/release/nettrades/nettrades-platform?sort=semver" alt="GitHub release (latest SemVer)">
  </a>
  <a href="https://github.com/nettrades/nettrades-platform/actions">
  <img src="https://github.com/nettrades/nettrades-platform/actions/workflows/ci-cd.yml/badge.svg?branch=main" alt="CI/CD">
  </a>
  <a href="https://github.com/nettrades/nettrades-platform/issues">
    <img src="https://img.shields.io/github/issues/nettrades/nettrades-platform" alt="GitHub Issues">
  </a>
  <a href="https://github.com/nettrades/nettrades-platform/pulls">
    <img src="https://img.shields.io/github/issues-pr/nettrades/nettrades-platform" alt="GitHub Pull Requests">
  </a>
</p>

<p align="center">
  <a href="#-key-features">Features</a> •
  <a href="#-architecture">Architecture</a> •
  <a href="#technology-stack">Tech Stack</a> •
  <a href="#-quick-start">Quick Start</a> •
  <a href="#-documentation">Docs</a> •
  <a href="#-community-support">Community</a> •
  <a href="#-contributing">Contributing</a>
</p>

---

<p align="center">
  <a href="LICENSE.txt"><strong>License: NETTRADES Source-Available 1.0</strong></a> •
  <a href="COMMERCIAL-LICENSE.md"><strong>Commercial License</strong></a> •
  <a href="https://spdx.org/licenses/"><code>SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial</code></a> •
  <a href="LEGAL/IP-AND-PATENTS.md"><strong>Patent Notice</strong></a> •
  <a href="Contributor-License-Agreement.md"><strong>Contributor License Agreement</strong></a> •
  <a href="ETHICAL-STATEMENT.md"><strong>Ethical Statement</strong></a>
</p>


## NETTRADES - THE FUTURE OF WORK

**NETTRADES™ Sovereign AI builds the entire Sovereign AI Infrastructure of an organisation, to allows people to work with AI agents.** 

**NETTRADES™ Ask Someone allows companies to ask experts, freelancers and researchers to verify the answers provided by the AI or to seek further assistance from human experts**

**Within an organisation, like in a hospital, junior doctors could ask consultants for assistance and the answers could be used for train their Sovereign AI.**

**NETTRADES™ UI browser-based AI chat interface for working with LLMs and agents, with a built-in admin section for infrastructure and routing control.**

**NETTRADES™ AI Fabric distributed AI inferencing software pools an organisations existing spare heterogenous GPU and CPU capacity to serve large LLMs.**

**NETTRADES™ Launcher Steam-style desktop control centre for Windows, macOS and Linux is used to deploy nodes, manage models and monitor GPU health in one click.**

**NETTRADES™ AI Router lets organisations securely control their AI infrastructure from a single dashboard and intelligently directs requests to the best model based on performance, latency and load — ensuring sub‑5ms routing with automatic failover.**

**Organisations could decide to keep everything local or they could decide which types of requests are processed locally and which types of requests are routed to remote providers or to a GPU market place, at peak time, based on the administrative settings, set by the organisations administrator.**

**In the past, enterprises faced a critical choice: send sensitive data to external companies or spend years building their own AI infrastructure.**

**Now they just install Ubuntu Linux on a computer and run the commands below to deploy the entire NETTRADES Sovereign AI Infrastructure in under an hour — no cloud dependencies, no data leaving their control and no vendor lock-in.**

**They use their spare GPU capacity to talk to their organisations data.** 

**The Nettrades Platform is designed to build the Sovereign AI Infrastructure of the Autonomous Enterprises of the future.** 



## Tiers

### 1. NETTRADES Node (Mass Market / Node)
A desktop application that needs nothing else.
- **No Docker, No WSL2, No Odoo.**
- Runs natively on Windows, macOS, and Linux.
- Uses the graphics cards of the computer, or its processor.
- **VRAM Admission Controller** prevents out-of-memory crashes.
- Optional: **join a Coordinator**, to lend its graphics cards and follow the organisation's rules.
- *Perfect for: developers, small teams, and individuals wanting a local,
  private alternative to cloud AI.*

### 2. NETTRADES Coordinator (Enterprise / Coordinator)
The control plane for organisational AI.
- **Governance:** secrets and keys in OpenBao (a key vault), RBAC, append-only audit logs.
- **Reliability:** 6-tier fail-loud routing (HTTP 503 + Retry-After).
- **Scale:** FastAPI + LangGraph + PostgreSQL + Valkey, designed for millions of users.
- **Connectors:** the Connector Gateway asks the organisation's business
  systems. Odoo 18, 19 and 20 are supported, for reading. See
  [`connector-architecture.md`](docs/developer/connector-architecture.md).
- Optional: **Federate with Hub** for marketplace participation.
- *Perfect for: enterprises requiring strict data sovereignty, compliance,
  and centralised GPU governance.*

### 3. NETTRADES Hub (Global / nettrades.ai)
The public marketplace and brokerage plane. **Planned: there is no Hub to join yet.**
- **GPU Marketplace:** Buy / sell idle GPU capacity across the federated network.
- **Ask Someone:** Paid experts from outside the organisation - coming later. Asking your own experts already works on the Coordinator.
- **Job Matching:** AI-driven candidate ↔ project matching across tenants.
- **Federation:** Coordinates multi-tenant routing across many Coordinators.
- *Perfect for: anyone who wants to monetise GPU capacity or access expert
  and marketplace services.*

---

> **Odoo is on its way out.** The Node has no Odoo. The Coordinator still installs it, but people sign in without it. The platform's core is moving out of Odoo, which then stays as an optional connector ([ADR-043](DECISIONS.md), [plan](docs/developer/odoo-exit-plan.md)).

---

## How the tiers compose

| You run… | You get… | You need… |
| :--- | :--- | :--- |
| **Node only** | Private local AI on your own hardware | Nothing |
| **Node + Coordinator** | Governed team inference, RBAC, audit | Coordinator VM (Docker) |
| **Node + Coordinator + Hub** | All of the above **plus** marketplace, experts, federation | Hub account (nettrades.ai) |

The Hub is **not** part of the self-hostable stack. It is the public SaaS that
Nodes and Coordinators can optionally connect to. Nothing in Node or Coordinator
requires Hub to function.

---

## Quick Start

**Desktop users (Node):**
There is no installer to download yet: the first release is being prepared. Until then, build it from the source, as described in [Getting started, Path A](docs/developer/getting-started.md). The Launcher then recommends a model for the computer and downloads it.

**System administrators (Coordinator):**
See the [Coordinator Getting Started Guide](docs/developer/getting-started.md).
```bash
git clone https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform
./scripts/nettrades-setup.sh
```
It asks what to install, for the web address and for your password.

**Marketplace participants (Hub):**
The Hub is planned; there is nothing to join yet.

## Where to read on

- [Architecture](docs/developer/architecture.md)
- [Strategic Roadmap](docs/developer/STRATEGIC-ROADMAP.md)
- [Handoff](docs/developer/HANDOFF.md)
- [API Reference](docs/developer/api-reference.md)
- [Connector Architecture](docs/developer/connector-architecture.md)
- [Database Schema](docs/developer/database-schema.md)
- [Environment Variables](docs/developer/environment-variables.md)

---


### Three tiers, installed step by step

NETTRADES Sovereign AI Platform uses a three-tier architecture:

* NETTRADES Node: the desktop app (no Docker, no WSL).

* NETTRADES Coordinator: The enterprise tier that Nodes can connect to.

* NETTRADES Hub: The public marketplace and federation plane (nettrades.ai). Planned; optional; not self-hostable.

A Coordinator runs on Ubuntu 24.04, on a server or in WSL 2 on Windows. You can also partition the drive for dual boot and have Ubuntu 24.04 on one of the partitions, so that the engines have direct access to the hardware.

A Coordinator for production should run on Ubuntu itself, not in WSL, because:

* The Dynamo/vLLM tensor-parallel path requires NVLink, which WSL does not expose.

* WireGuard (ADR-009) requires a kernel module WSL does not reliably provide.

A WSL GPU worker is a soft-fail. The NODE daemon will start, detect the NVIDIA GPU via nvidia-smi (which works in WSL), and enrol with the Coordinator. But:

* rpc-server (the compute process) will receive CUDA_VISIBLE_DEVICES=0 and will try to allocate GPU memory. WSL2's /dev/dxg paravirtualisation works for NVIDIA CUDA but the latency and memory model are different from bare metal. Large model weights may fail to allocate.

* On AMD, the daemon's GPU detection (rocm-smi, then sysfs) finds nothing inside WSL, because ROCm cannot see the GPU there. The worker reports itself as CPU-only and contributes zero GPU layers.

* WireGuard for the NODE tunnel will fail for the same kernel-config reason.

But if you just want to see what it looks like on a Windows machine in WSL or want to set up a development machine you could also: 

Enable virtualisation in the BIOS.

Then run Powershell as an administrator to enable Virtual Machine Platform and Windows Subsystem for Linux WSL:

```bash

PS C:\WINDOWS\system32> Enable-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform

PS C:\WINDOWS\system32> Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Windows-Subsystem-Linux

```

(These could also be enabled via Start > Turn Windows features on or off )

Then install WSL via the Microsoft Store app:

* Open your Windows Start Menu and launch the Microsoft Store app.
* Search for "Windows Subsystem for Linux" (or Ubuntu).
* Click Get or Install 

Or restart the computer and then run Powershell as an administrator to update WSL

```bash

PS C:\WINDOWS\system32> wsl --set-default-version 2

PS C:\WINDOWS\system32> wsl --update

```


Restart the computer and then run Powershell as an administrator to install Ubuntu 24.04 by running:

```bash

PS C:\WINDOWS\system32> wsl --install -d Ubuntu-24.04

```

and set the password:

You will see this:

```bash

PS C:\WINDOWS\system32> wsl --install -d Ubuntu-24.04
Downloading: Ubuntu 24.04 LTS
Installing: Ubuntu 24.04 LTS
Distribution successfully installed. It can be launched via 'wsl.exe -d Ubuntu-24.04'
Launching Ubuntu-24.04...
Provisioning the new WSL instance Ubuntu-24.04
This might take a while...
Create a default Unix user account: owner
New password:
Retype new password:
passwd: password updated successfully
To run a command as administrator (user "root"), use "sudo <command>".
See "man sudo_root" for details.

```
Now you have Ubuntu 24.04

Go to Start and open WSL

(It may also be in C:\ProgramData\Microsoft\Windows\Start Menu\Programs\WSL.exe)



After this point run the commands in WSL terminal window NOT in powershell

In a Ubuntu 24.04 or WSL terminal window run:


```bash
# Update Ubuntu
# apt update && apt upgrade -y

# Clone the repository
git clone https://github.com/nettrades/nettrades-platform.git

# Go into the nettrades-platform folder
cd nettrades-platform

# Make the scripts executable
chmod +x scripts/*.sh

# Install. It asks what to install, for the web address and for your password,
# then it runs on its own.
./scripts/nettrades-setup.sh

# This takes about 45 minutes on a fast connection, most of it for downloads, and needs 150 GB of free disk space.
# If you are using a laptop, make sure it is plugged in.
# The options are explained below, under "nettrades-setup.sh options".
# When it has finished, you can build and start the Launcher

cd launcher

npm install

npm run build:win   # on Windows with WSL
# npm run build:mac   # on MAC for MAC
# npm run build:linux # on Linux for Linux

npm start

# This will launch the NETTRADES Sovereign AI PLATFORM

```


### Accessing Your Platform

The passwords are in `deploy/docker/.env`, a file that only you can read. Open these addresses in a browser on the Coordinator itself:

| What | Address | Sign in with |
|---------|-------------|-------------|
| Web chat | `https://YourDomainOrIP/chat` or https://localhost/chat | Your NETTRADES account |
| Admin console | `https://YourDomainOrIP/admin` or https://localhost/admin | The same account |
| Coordinator API | http://localhost:8000/health | An [application key](docs/developer/application-keys.md) for requests |
| Grafana | http://localhost:3001 | `admin` and `GRAFANA_PASSWORD` |
| Prometheus | http://localhost:9090 | `admin` and `PROMETHEUS_PASSWORD` |
| Odoo | http://localhost:8069 | `admin` and `ODOO_ADMIN_PASSWORD` |
| Keycloak (accounts) | http://localhost:8081 | See [Identity](docs/developer/identity.md) |

Invite your colleagues in the admin console under **People**: see [people and roles](docs/user/people-and-roles.md). Programs use your AI with an [API key](docs/user/api-keys.md), which works where a program asks for a key of OpenAI.

**Your first sign-in:** run `./scripts/nettrades first-sign-in` on the server. It shows the address, the e-mail address and the first password. At an IP address or `localhost` the browser warns about the certificate, because the server made it itself.

The addresses with `http://localhost` answer only on the server itself. From another computer, use an SSH tunnel, for example for Grafana:

```bash
ssh -L 3001:localhost:3001 youruser@ServerIPaddress
```

The API and Odoo listen on the address in `HUB_BIND_IP` (`deploy/docker/.env`), at first `127.0.0.1`. Applications reach the [inference API](docs/developer/inference-api.md) through `https://<your domain>/api/v1`.

Forgejo, for your own Git server, is optional. Its services are in `deploy/docker/docker-compose.forgejo.yaml`.

For detailed step-by-step instructions, see the [Full Documentation](docs/index.md).


### One-Click NETTRADES Launcher

The Launcher is the desktop control centre. The quickest way to get to know the platform is to try it on a development machine:



<img src="docs/screenshots/dashboard.jpg" alt="NETTRADES Launcher" width="100%">


See the "Accessing Your Platform" section above to login to the various applications.




---


In WSL on a windows machine the files will be in the folder:

\\wsl.localhost\Ubuntu-24.04\home\owner\nettrades-platform

For security, Phase 0 sets SSH on port 22 to no root login, with password sign-in only from the WireGuard admin VPN and the server's own private LAN; from anywhere else you need an SSH key. Add your key to `~/.ssh/authorized_keys` of your user before running Phase 0 (`ssh-copy-id youruser@ServerIPaddress`): if you're connected from outside those networks without a key, Phase 0 stops before changing SSH. Root can't sign in over SSH afterwards, so on a new server where only root has a key, first create your own user and give it the key (`adduser youruser`, `usermod -aG sudo youruser`, then copy `/root/.ssh/authorized_keys` to `/home/youruser/.ssh/` and `chown -R youruser: /home/youruser/.ssh`). On a cloud server, set `NETTRADES_SSH_LAN_PASSWORDS=off` to allow passwords from the admin VPN only.

So you may need to run:

```bash

ssh-keygen -R ServerIPaddress

```

to remove an old key if you have issues and then run:

```bash

ssh youruser@ServerIPaddress

```

to get a new keys and reconnect


To change the code, work on a branch of your own and open a pull request against `main` ([CONTRIBUTING.md](CONTRIBUTING.md)).


### The Problem

**Data sovereignty is the primary barrier to enterprise AI adoption.**

- **Decision-makers** are increasingly concerned about complex international regulations that grant external authorities expansive powers over sensitive data held by foreign cloud providers.

- **OVER 50% of AI decision-makers** cite data sovereignty and security as a top adoption barrier

- **50% of enterprises** now view sovereign AI infrastructure as a major competitive differentiator

**Get started immediately with your local sovereign deployment.**



| Challenge| Reality |
|---------|-------------|
| **Data Privacy** | Transmitting internal data to public AI endpoints risks exposing corporate secrets, consumer data and core intellectual property. |
| **Extraterritorial Jurisdiction** | Reliance on foreign-hosted cloud infrastructure leaves sensitive institutional data subject to external regulatory retrieval. |
| **GPU Waste** | Enterprises buy $30,000+ GPUs but use them less than 20% of the time. |
| **Vendor Lock-in** | Third-party AI service providers frequently modify operational pricing, usage limits, and model availability without notice. |
| **Compliance Risk** | Strict regional regulatory mandates like GDPR, HIPAA require absolute local data residency and verifiable cryptographic boundaries. |


## The Solution

**The NETTRADES Sovereign AI Platform deploys a complete, enterprise-grade AI engine entirely behind your corporate firewall in hours, not months. It delivers local computational autonomy free from external cloud dependencies, unpredictable per-token pricing structures and structural legal exposure to foreign data-access legislation.**


## Why Enterprises Choose NETTRADES

| Benefit | What It Means for You |
|---------|----------------------|
| **Data Sovereignty** | Your data never leaves your network. |
| **Complete Control** | You own the infrastructure, the data, and the AI models. |
| **No Vendor Lock-in** | Dual-licensed: **NETTRADES Source-Available 1.0** (`LicenseRef-NETTRADES-SourceAvailable-1.0`) or **Commercial** (`LicenseRef-NETTRADES-Commercial`). Inspect the code and run it independently under the source-available terms. |
| **Cost Predictability** | Flat licensing fee. No per-token charges. No cloud egress fees. |
| **Enterprise Security** | OpenBao key vault, WireGuard VPN, RBAC, audit logging, SSH hardening, fail2ban. |
| **14-Year Track Record** | Founded 2012. Enterprise clients include AXA, Standard Bank, NHS, Capita etc. |

## 🎯 Operational Modes

The NETTRADES Launcher provides three one-click operational modes to control how AI requests are routed:

| Mode | Button | Behavior |
|------|--------|----------|
| **100% Sovereign AI** | 🔴 | All requests to local GPUs. External APIs disabled. |
| **Hybrid Mode** | 🟡 | Local first. Use GPU marketplace when local capacity exceeded. |
| **Cloud** | 🟢 | Local GPUs → GPU Marketplace → External APIs (user-selectable) |

An administrator switches with one press, on the Launcher's Dashboard or in the Coordinator's admin console. A stricter mode applies at once. Before a looser one, the screen says what may leave and where to, and asks. The change applies from the next message, also in conversations that are open, reaches every connected computer within about 10 seconds, and is kept in the audit log with the name of who made it.

A computer on its own has the same three buttons, in the Launcher's Settings. On a computer that belongs to an organisation, they can make the mode stricter, never looser.

The GPU marketplace and the choice of outside AI services are still being built. Until then no request leaves in any mode, unless you connected an engine outside your network yourself; the screen names it before you switch.

## 🧠 Which Model Answers

An administrator decides it, in the Coordinator's admin console under **AI models** or in the Launcher's Settings:

| Choice | What it means |
|------|----------|
| 🎯 **Always the same model** | One model answers everything, for example the one trained on your own data. A failure never changes the model. |
| 📋 **People choose from your list** | Only the models you put on the list. |
| ⚡ **The AI Router chooses** | Every request goes to the best model of the router's list that can begin soon. |
| 👥 **People choose freely** | Any model that runs. A new installation starts like this. |

A workspace can have its own rule. Every change is recorded, and an earlier rule can be put back. Applications, agents and the web chat follow the rule; the chat on a single computer doesn't yet. In the web chat, people see only the models they may choose, and each answer says which model wrote it. [More about it](docs/developer/model-rules.md).

## 🚀 Key Features


| Feature | Description |
|---------|-------------|
| **🎮 Steam-like Launcher** | One-click deployment, GPU detection, model management, node discovery, and WireGuard VPN management. |
| **🔐 Secure & Sovereign** | WireGuard VPN, a sandbox for the engine, optional gVisor isolation, and everything on your own hardware. |
| **🔄 Private model serving** | Use your spare GPUs to serve models and provide API Keys |
| **🎮 Engines** | llama.cpp is built in. vLLM, SGLang and NVIDIA Dynamo servers can be [connected](docs/developer/inference-providers.md), and the [AI Router](docs/developer/ai-router.md) chooses between them. |
| **🌐 mDNS/Avahi Discovery** | Automatic discovery of other GPUs on your network. |
| **📊 AI dashboards** | AI routing and montoring |
| **📊 ERP, CRM, HR, business logic** | Through connectors to the systems the organisation has, such as Odoo |
| **🔌 [Connector Gateway](docs/developer/connector-architecture.md)** | Asks the systems that an administrator connects. Odoo 18, 19 and 20 today, for reading; others need an adapter. |
| **🤖 Agentic AI** | [LangGraph-based](docs/developer/LangGraph-Agent-State-Machine-Diagram.md) multi-agent system for autonomous enterprise operations with transaction control, error handling and state control |
| **🔐 Confidential Computing** - coming soon| Configurable Confidential Computing (AMD SEV-SNP or Intel TDX)  that could be enabled to autodetect and run on hardware that supports it. |
| **🙋 [Ask an expert](docs/user/ask-someone.md)** | A colleague who knows the subject checks an answer of the AI, or answers instead. It works from the chat, without the internet and without leaving your organisation. |
| **🧠️ Fine tuning from expert answers** - coming soon | The corrections of your experts fine-tune your own model on your own GPUs, and a new version goes live only after passing an evaluation gate ([ADR-039](docs/developer/architecture.md#10a-the-expert-loop-adr-039)). |
| **🖥️ [GPU Marketplace - coming soon](docs/developer/distributed-gpu-network-trusted-vs-untrusted.md)** | Distributed GPU sharing. Based on company policy and set in the configuration screens|


## Enterprise Support

| Service | What You Get |
| :--- | :--- |
| **SLA** | Standard or premium SLA options available |
| **Incident Response** | Critical issue response within hours |
| **Commercial License** | Scale beyond the limits of the free tier (25 Nodes/computers, 1 Coordinator, $1M annual revenue, $2M funding), host commercial services, and keep modifications proprietary |
| **Custom Features** | Feature development roadmap prioritisation |
| **Security Audits** | Regular security review and updates |

## ⚖ Licensing

NETTRADES wants AI to be used ethically and responsibly. The platform is dual-licensed under the **NETTRADES Source-Available 1.0** (`SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0`) **or** the **NETTRADES Commercial License** (`SPDX-License-Identifier: LicenseRef-NETTRADES-Commercial`). Third-party components are governed by their respective upstream licenses in [OPEN-SOURCE-NOTICES.txt](OPEN-SOURCE-NOTICES.txt):

- **Households, Developers & Small Companies:** **100% Free** to download, modify, and run in production (up to **1 Coordinator + 25 Nodes/computers**, under **$1M annual revenue / £800k** and **$2M funding / £1.6M**), including building and hosting your own end-user apps or agents (no raw GPU/inference resale).
- **Schools, Colleges, Universities, Charities, Non-Profit Research & Public or Non-Profit Hospitals:** **100% Free** at unlimited scale (unlimited Coordinator and Nodes/computers).
- **Growth Companies (1 Coordinator + up to 100 Nodes/computers, above a limit of the free tier, under $25M annual revenue / £20M and $25M funding / £20M):** **$199/month** flat Commercial License ([COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md)). A second Coordinator is included when it only keeps a public website apart from confidential work, isn't connected to the first and shares no data, keys or jobs with it. The limit of 100 is for both together.
- **Large Enterprises (101 or more Nodes/computers, more Coordinators than the Growth tier includes, or from $25M annual revenue or $25M funding) & Hosted Solutions that offer NETTRADES to others (public AI websites, cloud and GPU hosting providers), at any size:** Custom flat-rate Enterprise EULA — contact **legal@nettrades.ai**.
- **Your IP Stays Yours:** All model weights fine-tuned on your private data and all custom AI agents you build remain **100% your sole IP** (unless voluntarily contributed to `https://github.com` under our [CLA](Contributor-License-Agreement.md)).
- **Ethical Commitment:** All free, institutional, and commercial deployments are strictly bound by our [ETHICAL-STATEMENT.md](ETHICAL-STATEMENT.md).
- **Contributors:** Developers are welcome to submit pull requests via our Contributor License Agreement ([CONTRIBUTING.md](CONTRIBUTING.md)).

For enterprise license keys (101 or more Nodes/computers, more Coordinators than the Growth tier includes, from $25M annual revenue or $25M funding, or hosted solutions), contact **legal@nettrades.ai**.

### Commercial Edition (Paid)
* **Proprietary Autonomy:** Maintain your modifications, custom agent configurations, and proprietary enterprise database schemas as private assets across unlimited Coordinators and Nodes/computers.
* **Contractual Enforcement:** Binds corporate users to our ethical restrictions via enforceable contract law, identity checks (KYC), and platform audit verifications.

For enterprise pricing matrices or to apply for a commercial deployment key, contact **legal@nettrades.ai**.

### Patent Notice

**Patent Pending.** The distributed inferencing architecture, heterogeneous GPU/CPU orchestration, and deterministic failover methods implemented in the **NETTRADES Sovereign AI Platform** are protected by pending patent applications owned by **NETTRADES LIMITED** (UK Company No. 08160657). For current patent status, see [nettrades.com](https://nettrades.com) and [LEGAL/IP-AND-PATENTS.md](LEGAL/IP-AND-PATENTS.md).

Use of this software under the **NETTRADES Source-Available License 1.0** receives only a limited, conditional, revocable patent license strictly restricted to the permitted non-production and Additional Use Grant scopes in [LICENSE.txt](LICENSE.txt) (up to **1 Coordinator and 25 Nodes/computers** for households and small businesses under $1M annual revenue / $2M funding, or unlimited scale for accredited educational institutions, charities, and hospitals) and strictly conditioned upon continuous compliance with [ETHICAL-STATEMENT.md](ETHICAL-STATEMENT.md). Any commercial deployment exceeding **1 Coordinator or 25 Nodes/computers**, exceeding the small-business revenue/funding thresholds, offering cloud/SaaS hosting, or performing unlicensed re-implementation receives **no express or implied patent license** and requires a separate [Commercial License](COMMERCIAL-LICENSE.md) from NETTRADES LIMITED.

## Ethical Commitment

NETTRADES is committed to technology that serves humanity. Our commercial and institutional agreements prohibit military, surveillance, human and animal rights violations, and environmental harm.

[Click here to view the ethical statement](ETHICAL-STATEMENT.md)

## Contributing

We welcome contributions! All contributors must sign our Contributor License Agreement before their pull request can be merged.

When you open your first pull request, the CLA Assistant bot will automatically guide you through the signing process.

Please read [CONTRIBUTING.md](CONTRIBUTING.md) before contributing.

## Quick Start For Developers and Contributors

This is the quick start guide for Developers. This guide will help you get the platform running on your own server, laptop or cloud VM in minutes.

### Prerequisites


##### Minimum Requirements:

* OS: Ubuntu 24.04, on a server of its own or in WSL 2 on Windows. The Launcher and the NODE run on Windows, macOS and Linux.

* Hardware for a Coordinator: 16 GB RAM (32 GB or more recommended), 4 processor cores (8 or more recommended), 150 GB free disk.

* Optional: NVIDIA GPU with drivers for GPU acceleration.

* Internet connection (to download models and images)



Since the code has extensive comments and documentation you could use any AI model including Deepseek or GitHub codepilot to explain how the code works. 
First ask it to do an extensive code review, so that it loads the whole codebase into its context window and then it will be able to assist you with any further questions.

### nettrades-setup.sh options

You have two main ways to run the installer: 

* For a single-VM or Server 

* For multiple server using Kubernetes.


#### 🔹 Run it and answer (recommended for first-time users)

Simply run the script without any arguments:

```bash

./scripts/nettrades-setup.sh

```

It asks what it can't know. Enter takes the suggestion in brackets:

1. **What to install:** a Coordinator (the server of an organisation), a GPU worker for a Coordinator, or the environment for working on NETTRADES itself.
2. **The web address:** at which people open NETTRADES. Without a domain name it is this computer's own address; on Windows (WSL) it is `localhost`. For a domain name such as `ai.example.org` it also asks for the e-mail address that Let's Encrypt registers for the certificate.
3. **Your password for this computer,** once, because it installs programs and sets up the firewall.

All questions come before the first change to the computer. After that you don't have to stay at the terminal. On a server without an SSH key, Phase 0 asks for your public key a few minutes later; Enter goes on without one.

All other passwords and keys are generated. They are in `deploy/docker/.env`, which only you can read. A Coordinator installed this way runs in production mode: scripts that delete data refuse to run or ask first. Add `--development` for a computer to try things out on.

##### With a profile

```bash

./scripts/nettrades-setup.sh all

```
This runs all the phases of a Coordinator (system preparation, environment, services, Odoo modules, monitoring and the engine for the models). A new installation started this way is in development mode; add `--production` for production mode. It asks only for the web address and your password. `--domain=ADDRESS` answers the first one, and with `--auto` nothing is asked.

Phases that are finished are skipped, so you can start it again after an interruption.

#### Updating an installation

```bash

./scripts/backup.sh
git pull
./scripts/nettrades-setup.sh coordinator --force

```

`--force` repeats the finished phases with the code that is here now. **It keeps the data and the settings:** the databases, files, models, the vault with its keys, the passwords, the certificates and `.env`. In production mode it asks once before it starts, because the services stop and start again while it runs. Only `--reset-data` deletes data.

Phase 0 sets up the firewall, SSH and the administrators' VPN again. If you changed these yourself, leave it out: `./scripts/nettrades-setup.sh --phases=1,2,4,5,6 --force`.

#### Usage

```bash
    ./nettrades-setup.sh <PROFILE> [options]   (CLI mode)
    ./nettrades-setup.sh                       (asks what to install)
    ./nettrades-setup.sh --help                Shows  help.
```

### Phases

The profile decides which phases run. They run in this order:

| Phase | Description | Purpose | Current Profiles Using It |
|---------|-------------|-------------|-------------|
| `0` | System Preparation & Hardening | Installs system-level dependencies - Docker, Docker Compose, UFW, NVIDIA drivers (if GPU), configures firewall, SSH hardening, installs fail2ban, sets system limits and checks for gVisor. | deploy, k8s, all |
| `1` | Development Environment | All Python scripts are run inside the venv virtual environment. Phase 1 creates the venv virtual environment and installs dependencies, generates secure passwords, API keys, WireGuard keys, and creates .env. | dev, deploy, k8s, all |
| `2` | Single-VM Deployment | Downloads a model for llama.cpp, builds the images (Odoo, LangGraph, NETTRADES UI), prepares the Odoo addons, initialises an empty database, starts the Docker Compose services and checks their health. | deploy, all |
| `3` | Kubernetes Scaling | Not finished: checks the tools it needs and applies the Kubernetes manifests. Talos VMs have to exist already. | k8s |
| `4` | Module Installation | Installs all NETTRADES custom Odoo modules in the correct dependency order. | all, modules |
| `5` | Monitoring Setup | Configures Prometheus, Alertmanager and Grafana | all, monitoring |
| `6` | Inference Backend | Starts the engine for the models that fits this computer. If you use a model server of your own, it stays in use. | all |

You can run the script again at any time to repair or update an installation.

Phase 2 (Single-VM) and Phase 3 (Kubernetes) are mutually exclusive deployment models.

The `all` setting is for a single-VM or Server.

You cannot run both on the same deployment. They represent different infrastructure choices.

| Aspect | Phase 2 (Single-VM) | Phase 3 (Kubernetes) |
|---------|-------------|-------------|
| Infrastructure | One server (Docker Compose) | Multi-node cluster (Talos/K8s) |
| Inference | NVIDIA Dynamo (single instance) | NVIDIA Dynamo (distributed) |
| GPU Scheduling | Docker Compose scaling | KAI Scheduler |
| Storage | Local volumes | Longhorn (distributed) |
| Networking | Simple bridge | Cilium + MetalLB |



### Passwords And Configuration


On the initial setup, the scripts in `nettrades-platform\scripts` take a copy the `nettrades-platform\deploy\docker\.env.example` file and create the `nettrades-platform\deploy\docker\.env` file and add all the configuration and the passwords in there. 

The `nettrades-platform\deploy\docker\docker-compose.yaml` then uses configs from the `nettrades-platform\deploy\docker\.env` file to set up the containers.



### Management Architecture

Operator secrets are stored in **OpenBao** (MPL-2.0, Raft storage, no host port). The Coordinator's `.env` holds the installation's settings and the passwords and keys that its services need to start; only its owner can read it. The service token and recovery token live in `deploy/docker/secrets/` and are mounted read-only into the services that read secrets. The Node uses the OS keychain (DPAPI / macOS Keychain / Secret Service).

There is no `.env` sync from Odoo. `_sync_to_env` is deleted.




### 📦 Other Installation Options


#### ENVIRONMENTS

    --development   Development mode: for trying things out and for development [default]

    --production    Production mode: scripts that delete data refuse to run or ask first,
                    and the services refuse to run without sign-in

The mode is recorded in `deploy/docker/.env` (`ENVIRONMENT`) at the first installation. Phase 0 hardens SSH and turns on the firewall in both modes.

#### PROFILES (CLI)    

| Profile | Description |  Phase  | Environment |
|---------|-------------|-------------|----------|
| `dev` | Sets up a development environment (Python dependencies, .env, Odoo deps)   | Phase 1 only | Development Environment |
| `deploy` | Sovereign AI in a Box |  Phases 0, 1, 2 | Single Computer or VM |
| `k8s` | Kubernetes deployment (Talos, Argo CD, manifests) – not finished, for developers | Phases 0, 1, 3  | Kubernetes |
| `modules` | Installs or upgrades all NETTRADES Odoo modules |  Phase 4 | Any |
| `monitoring` | Deploys Prometheus + Grafana (on existing stack) | Phase 5  | Any |
| `coordinator` or `all` | A Coordinator: the full installation | Phases 0, 1, 2, 4, 5, 6  | Any |
| `node` | A GPU worker for a Coordinator (needs `--hub-host` and `--token-file`) | Its own installer | Computer with a GPU |

### ⚙️ Useful Options (CLI)

| Option | Effect |
|---------|-------------|
| `--force` | Repeat phases that are already completed, with the code that is here now. The data, passwords and `.env` stay. The services stop and start again |
| `--reset-data` | Start from nothing: delete all the data and install again. You type `DELETE` to confirm. With `--auto` there is no question, and an installation in production mode refuses |
| `--upgrade` | Update the Odoo modules that are installed (with the profile `modules`). It doesn't repeat completed phases: to bring in new code, use `--force` |
| `--domain=ADDRESS` | The web address: a domain name or an IP address. Also changes it on an existing installation |
| `--auto` | Ask nothing and take the defaults, for scripts and CI |
| `--interactive` | Ask what to install, as without a profile |
| `--production` | Production mode, recorded at the first installation |
| `--development` | Development mode, recorded at the first installation [default] |
| `--regenerate-secrets` | Fill in the passwords and keys in `.env` that are empty or still have the template's value. The others stay. Brings `--force` |
| `--phases=0,1,2` | Run these phases instead of the profile's |
| `--with-finetune` | Install fine-tuning packages (torch, unsloth, axolotl) |
| `--with-cuvs` | Install RAPIDS cuVS for GPU-accelerated vector search (requires an NVIDIA GPU) |
| `--with-dynamo` | Download the model for Dynamo (vLLM) even without an NVIDIA GPU |
| `--with-grove` | Deploy Grove (future scaling) |
| `--with-kai` | Deploy KAI Scheduler for GPU scheduling. Requires Phase 3 (Kubernetes) |
| `--hub-host=IP` | For the profile `node`: the Coordinator's address |
| `--token-file=FILE` | For the profile `node`: the file with the token from the Coordinator; `-` reads it from standard input |
| `--platform` | Override platform detection (linux, macos, wsl) |
| `--validate-config` | Check the configuration files and change nothing |

Key Point: KAI Scheduler CANNOT run on a single VM. It requires Kubernetes (Phase 3).

All Python scripts are run inside the venv virtual environment.

Phase 1 creates the venv virtual environment and installs dependencies.

If you use the format 

--phases=0,1,2

include Phase 1 on a new computer: it makes `.env`, which the others need.


### 🔹 Command-Line (CLI) Mode (for automation or advanced users)

You can specify a profile and options directly:

| Command | Effect |
|---------|-------------|
| ./scripts/nettrades-setup.sh                        |  Asks what to install |
| ./scripts/nettrades-setup.sh deploy --auto          |  Automated single computer deployment (development/internal) |
| ./scripts/nettrades-setup.sh deploy --production    |  Deploy single computer with production hardening |
| ./scripts/nettrades-setup.sh coordinator --force    |  Repeat the installation with the code that is here now; the data stays |
| ./scripts/nettrades-setup.sh coordinator --reset-data |  Delete all the data and install again (asks first) |
| ./scripts/nettrades-setup.sh all --with-finetune    |  Include fine-tuning packages |
| ./nettrades-setup.sh all --with-cuvs                |  Include RAPIDS cuVS for GPU-accelerated vector search |
| ./nettrades-setup.sh all --validate-config          |  Validate configuration before deployment |
| ./scripts/nettrades-setup.sh k8s --with-kai         |  Kubernetes with KAI Scheduler |
| ./scripts/nettrades-setup.sh deploy --with-grove    |  Deploy with Grove observability |
| ./scripts/nettrades-setup.sh dev 	   |  Development environment only on an existing development machine |
| ./scripts/nettrades-setup.sh modules   |  Install the Odoo modules (only do this after the development environment is set up   |
| ./scripts/nettrades-setup.sh modules --upgrade  |  Upgrade the Odoo modules   |

```bash

all: Phase 0 → Phase 1 → Phase 2 → Phase 4 → Phase 5 → Phase 6

```

During Phase 1 the file `deploy/docker/.env` is made from `deploy/docker/.env.example`. Later runs keep it and only add what is missing.

To run only some of the phases, name them:

```bash

./scripts/nettrades-setup.sh --phases=0,1,2,4,6

```

After each phase a file is made in the project folder, `.phase-0-complete` to `.phase-6-complete`. A phase with such a file is skipped the next time; `--force` repeats it.


### Starting from nothing

To delete all the data of an installation, for example of a test computer, and install again:

```bash

./scripts/nettrades-setup.sh coordinator --reset-data

```

It says what it deletes and waits until you type `DELETE`. Everything else, `--force` included, keeps the data.


#### Finetuning

The Docker-compose.yaml file uses the official, pre-built Unsloth image

```bash

./scripts/nettrades-setup.sh all --with-finetune

```

It could also start finetuning with: 

```bash

docker compose --profile finetune up -d self-improving

```


Default installation: ./scripts/nettrades-setup.sh all (or the launcher's default) does not enable fine-tuning. This keeps the platform lightweight and fast for most users.

On-demand activation: Users can enable fine-tuning later via the launcher, which will start the self-improving container (pulling the official Unsloth image) without rebuilding anything.

In the deploy tab of the launcher, there is a checkbox:

    Fine-Tuning (Unsloth/Axolotl) – Train and fine-tune models on your GPUs.

When checked, the launcher passes --with-finetune to the installation script. This is already wired up in main.js (run-install handler) and works correctly.



### 🔑 Database Password Management

Phase 1 generates a random password for PostgreSQL and writes it into `deploy/docker/.env` (`POSTGRES_PASSWORD`). There is no need to change it or to make it simpler.

If the database and `.env` ever have different passwords, repeat Phase 2: it sets the database's password to the one in `.env`. The data stays.

```bash

./scripts/nettrades-setup.sh --phases=2 --force

```



### 📦 Installing Future Modules

The all profile automatically installs all NETTRADES modules. If you need to install or update them later, run the two phases that build them into Odoo's image and install them. The data stays.

```bash

cd ~/nettrades-platform
./scripts/backup.sh
git pull
./scripts/nettrades-setup.sh --phases=2,4 --force

```


If the command-line tool fails (e.g., due to password issues), you can install the modules via the Odoo UI:

* Log in to Odoo (http://localhost:8069).

* Go to Apps → Update Apps List.

* Search for each nettrades_* module and click Install.


### 🧰 Useful Commands


| Action | Command |
|---------|-------------|
| Start all services	 | cd deploy/docker && docker compose up -d |
| Stop all services	 | cd deploy/docker && docker compose down |
| View logs	 | cd deploy/docker && docker compose logs -f |
| Rebuild an image	 | cd deploy/docker && docker compose build <service> |
| Prepare Odoo addons (after adding new modules)	 | ./scripts/prepare-odoo-addons.sh --force |
| Install modules via UI  | Odoo → Apps → Update Apps List → Install |

### 🐳 Docker Compose Notes

* All services are defined in deploy/docker/docker-compose.yaml.

* `docker compose ps` shows what runs. `docker compose logs --tail=50 langgraph-server` shows the log of one service.

* PostgreSQL uses a named volume postgres_data to persist data.

* llama.cpp uses an NVIDIA graphics card when the installation finds one, and the processor otherwise. Which version of each image runs: [Container images](docs/developer/container-images.md).

* gVisor can isolate containers further. It is off unless you turn it on: set, for example, `RUNTIME_LANGGRAPH=runsc` in `deploy/docker/.env`.


### 🛠️ Next Steps

* Decide where requests may go: the [operational mode](docs/user/getting-started.md#switching-the-operational-mode)

* Make [application keys](docs/developer/application-keys.md) for your applications

* Connect more computers: a [GPU worker](docs/developer/gpu-worker.md), or a NODE that [joins](docs/developer/node-architecture.md#joining-a-coordinator-and-the-gpu-worker-role-181)

* Make a [backup](docs/developer/backup-and-restore.md) and try to restore it


### Building the Launcher

You can build the Launcher for different environments

To build Launcher for Windows in WSL run

```bash

cd nettrades-platform

chmod +x scripts/*.sh
cd launcher
npm install
# npm run build:all   # or build:win / build:mac / build:linux
npm run build:win   # on Windows with WSL
# npm run build:mac   # on MAC for MAC
# npm run build:linux # on Linux for Linux
npm start

```
### ❓  Installer/Launcher Detection Logic

#### Hub, Coordinator, and Nodes/computers Topology:

* Hub (nettrades.ai): Central management, global marketplace, user accounts, billing, multi-tenant orchestration.

* Coordinator (one per client company or network): Local policy, local LLM caching, local agent state, local GPU cluster management.

* Nodes/computers: End-user devices (workstations, Apple computers, Jetson Nanos, Linux Servers) that provide compute power for distributed inferencing.
    
#### How a computer gets its role

`./scripts/nettrades-setup.sh` asks what to install: a Coordinator, a GPU worker or a development environment. A NODE or a GPU worker joins a Coordinator with an enrolment token that an administrator makes ([deployment roles](docs/developer/ROLES.md)). There is no HUB to install yet.

A NODE or a GPU worker has:

* the NODE program, which reports to the Coordinator and takes its work from there;

* the engine (llama.cpp);

* encrypted connections to the Coordinator (TLS, and WireGuard over the internet).

It has no PostgreSQL, Odoo, Valkey or LangGraph.

An agent acts with the permissions of the person who asked it, never with more. In a business system that you connect, such as your ERP or CRM, agents only read and make proposals. They change nothing there.


#### WireGuard

There are two [WireGuard](docs/developer/wireguard.md) VPNs used in the NETTRADES platform:

* 'Admin VPN' – for secure administrative SSH access.

* 'Internal WireGuard'  – for encrypted connections between the Coordinator and NODEs or GPU workers in other networks.
    
| VPN | Port | Subnet |Purpose |Who Uses It |
|--------|---------|--------------|--------------|--------------|
| `Admin VPN` | 51821 | 10.10.10.0/24 | Secure SSH access for administrators| Secure SSH access for administrators|
| `Internal WireGuard` | 51820 | 10.0.0.0/16 | Encryption between computers | The Coordinator, NODEs and GPU workers |


### ❓ Troubleshooting

For more information on [troubleshooting](docs/developer/troubleshooting.md) see the [troubleshooting](docs/developer/troubleshooting.md) section.


##### Odoo fails to start with “password authentication failed”

* The database and `deploy/docker/.env` have different passwords. Run `./scripts/nettrades-setup.sh --phases=2 --force`: it sets the database's password to the one in `.env`. The data stays.


##### Modules show "Activate" not "Upgrade"

* Modules are not installed. Run ./scripts/install-modules.sh --force or install via Odoo UI: Apps → Update Apps List → Install nettrades_* modules.



##### postgres host not found


* You are running Odoo outside Docker. In WSL terminal window run:

```bash
cd nettrades-platform/deploy/docker

docker compose up -d
```



##### Odoo returns 502 / Connection refused


* Wait 30 seconds for PostgreSQL to start. Check `docker compose logs postgres`.


##### LangGraph returns 500

* Check `docker compose logs langgraph-server`. Verify `LANGGRAPH_API_KEY` in `.env`.


##### LangGraph agent fails to start

* Check logs: docker compose logs langgraph-server.

* Ensure DATABASE_URL in docker-compose.yaml points to postgres with the correct password.


##### Other issues

* Logs: Check docker compose -f deploy/docker/docker-compose.yaml logs for service logs.

* Run the installation again: `./scripts/nettrades-setup.sh coordinator --force` repeats it and keeps the data.

* GPU not detected: Ensure NVIDIA drivers are installed and nvidia-smi works.

For more detailed information, see the docs/ folder.


##### Logs of all services

To read the logs on all servers in WSL terminal window run 

```bash
cd nettrades-platform/deploy/docker
docker compose logs -f
```

##### Logs of one service

To read the logs on specific servers in WSL terminal window run: 
```bash
cd nettrades-platform/deploy/docker
docker compose logs -f odoo
docker compose logs -f postgres
docker compose logs -f langgraph-server
```


#### 🧪 Advanced: Kubernetes / Distributed Deployment

The Kubernetes installation isn’t finished. To work on it:
```bash

./scripts/nettrades-setup.sh k8s --auto
```
This requires a Proxmox host or openstack and pre-configured Talos images. For details, see `docs/developer/kubernetes-deployment.md`.


### Troubleshooting a server

Odoo returns 502 – Wait 30 seconds for PostgreSQL to start.

SSL certificate not issued – Ensure port 80 is open and DNS resolves correctly.

GPU not detected – Run nvidia-smi; if not available, install NVIDIA drivers.

LangGraph returns 500 – Its log says why: docker compose logs langgraph-server.

Proxy not responding – Run docker compose logs odoo-proxy and verify Odoo is reachable.

For more detailed help, see the [Full Documentation](docs/index.md).

### Next Steps

[Single VM Deployment](docs/developer/single-vm-deployment.md)

[Kubernetes Deployment](docs/developer/kubernetes-deployment.md)

[Adding computers with GPUs](docs/developer/gpu-node-deployment.md)

[Developer Guide](docs/developer/index.md)



## Technology Stack

### Currently Implemented

| Layer | Component | Technology | Version | License | Notes |
|---------|-------------|-------------|---------|-------------|-------------|
| `Business Logic` | ERP / CRM / HR | Odoo (optional connector) | 19 CE | LGPL-3 | Optional. The Coordinator runs without it (ADR-030). |
| `Job Queue` | Async processing | OCA queue_job | 19.0 | LGPL-3 | Background jobs |
| `Database` | Primary database | PostgreSQL + pgvector | 16 | PostgreSQL | Vector embeddings |
| `Cache` | Session / Rate limiting | Valkey | 8 | BSD-3 | High-performance cache |
| `Agent Orchestration` | Multi-agent framework | LangGraph | Latest | MIT | Stateful agents |
| `Agent State` | Checkpointing | LangGraph Checkpoint Postgres | Latest | MIT | Durable workflows |
| `Data-centre engine` | Cluster inference | NVIDIA Dynamo | 1.3.1 | Apache-2.0 | Optional (Compose profile `dynamo`) |
| `Fine-Tuning` | Model training | Unsloth | Latest | Apache-2.0 | LLM fine-tuning |
| `Inference` | LLM serving | llama.cpp | Latest | MIT | Built in; vLLM and SGLang servers (Apache-2.0) can be connected |
| `Ingress` | Reverse proxy | Traefik | 3.6.13 | MIT | HTTPS and certificates |
| `Identity` | Accounts and sign-in | Keycloak | 26.8.4 | Apache-2.0 | OpenID Connect; an organisation's own sign-in can be connected (ADR-034) |
| `VPN` | Secure networking | WireGuard | Latest | GPL-2.0 | Secure tunnels |
| `Keys Store` | Key vault | OpenBao | 2.7.3 | MPL-2.0 | The key vault: operator secrets, service credentials, provider and API keys, with every access in its audit log (ADR-020, ADR-022) |
| `Sandboxing` | Container isolation | gVisor | Latest | Apache-2.0 | Optional, for CPU services |
| `Metrics` | Monitoring | Prometheus | Latest | Apache-2.0 | Metrics collection |
| `Dashboards` | Visualisation | Grafana | Latest | AGPL-3.0 | Monitoring dashboards |
| `Git / CI` | Source control / CI | Forgejo | 15.0 | GPL-3.0 | Optional, self-hosted Git |

> **Note:** The "License" column lists each third-party component's upstream license, **not** the NETTRADES platform's license. The platform itself is dual-licensed as described in the [Licensing](#-licensing) section. 

A Coordinator runs in Docker containers on one server. Kubernetes manifests exist for larger installations and are partly implemented.


### Partially Implemented

| Layer | Component | Technology | Version | License | Notes |
|---------|-------------|-------------|---------|-------------|-------------|
| `Orchestration` | Container orchestration | Kubernetes | Latest | Apache-2.0 | Container management |
| `Database Operator` | PostgreSQL operator | CloudNativePG | Latest | Apache-2.0 | PostgreSQL on Kubernetes |
| `GitOps` | Continuous delivery | Argo CD | Latest | Apache-2.0 | Declarative deployments on Kubernetes |
| `OS` | Kubernetes OS | Talos Linux | Latest | MPL-2.0 | Immutable, secure |
| `Load Balancing` | Bare-metal LB | MetalLB | Latest | Apache-2.0 | Load balancing |
| `CNI` | Networking | Cilium | Latest | Apache-2.0 | eBPF networking |
| `Distributed Computing` | Ray on K8s | KubeRay | Latest | Apache-2.0 | Distributed training |
| `Fine-Tuning` | Model training | Axolotl | Latest | Apache-2.0 | LLM fine-tuning |
| `GPU Operator` | NVIDIA GPU management | NVIDIA GPU Operator | Latest | Apache-2.0 | GPU provisioning (currently NVIDIA drivers are installed by the NETTRADES Launcher & deployment scripts) |
| `Storage` | Persistent volumes | Longhorn | Latest | Apache-2.0 | Distributed block storage |
| `Certificates` | TLS management | cert-manager | Latest | Apache-2.0 | Automated certificates (currently Traefik manages certificates) |

📖 Full architecture details are in the docs/developer/ folder.



## 📚 Documentation

Full documentation is available at: [Full Documentation](docs/index.md).

| Section | Description |
|---------|-------------|
| [User Guide](docs/user/index.md)	| For end-users – companies, freelancers, job-seekers |
| [Developer Guide](docs/developer/index.md)	| For developers extending the platform | 
| [Operations Guide](docs/developer/index.md)	| For system administrators and DevOps |
| [API Reference](docs/developer/api-reference.md)	| Complete API documentation |
| [Architecture Overview](docs/developer/architecture.md)	| System architecture diagrams and explanations	|
| [Core Models](docs/developer/core-models.md)	| Reference for all custom Odoo models |
| [Database Schema](docs/developer/database-schema.md)	| Complete database schema |
| [Glossary](docs/developer/glossary.md)	| Key terms and definitions |
| [Contributing Guide](CONTRIBUTING.md)	| How to contribute to the project |
| [Roadmap](docs/governance/roadmap.md)	| Project roadmap and milestones |

## 🤝 Community & Support

NETTRADES has a growing community of developers, enterprises, and researchers. We welcome you to join us!


| Channel | Purpose | Link |
|---------|-------------|-----------|
| `GitHub Issues`	| Report bugs, request features, or ask technical questions	| [Issues](https://github.com/nettrades/nettrades-platform/issues) |
| `GitHub Discussions`	| Ask questions, share ideas, and get community support	| [Discussions](https://github.com/nettrades/nettrades-platform/discussions) |
| `Twitter / X`	| Follow for project updates and announcements	| [@nettrades_ai](https://twitter.com/nettrades) |

## 📖 Learn More

* [Developer Documentation](docs/developer/index.md) – In-depth architecture, agent diagrams, and API references.

* [Operations Guide](docs/developer/index.md) – Deployment, CI/CD, and Kubernetes configuration.

* [Getting started](docs/developer/getting-started.md) – Installation, step by step.

## 🌟 Community Highlights

* `Contributors`: We welcome contributions from developers of all skill levels. See our [Contributing Guide](CONTRIBUTING.md).

* `Adopters`: Companies using NETTRADES in production – [add your logo!](https://github.com/nettrades/nettrades-platform/discussions)

* `Events`: Join our monthly community calls.

## 🤝 Contributing

We welcome contributions! Please read our [Contributing Guide](CONTRIBUTING.md) before submitting PRs.

### Quick Steps

🍴 Fork the repository

🌿 Create a feature branch (git checkout -b feature/amazing-feature)

💻 Make your changes

✅ Run tests (pytest src/core/tests/)

📝 Update documentation

🚀 Push and open a Pull Request

## ⭐ Star Us!

If you find [NETTRADES.AI](https://nettrades.ai/) useful, please consider giving us a ⭐ on GitHub – it helps others discover the project and supports our work.


## Acknowledgements

NETTRADES builds on the shoulders of many amazing open-source projects:

* [Odoo](https://www.odoo.com/) – Open-source ERP

* [LangGraph](https://github.com/langchain-ai/langgraph) – Stateful agent orchestration

* [NVIDIA Dynamo](https://github.com/ai-dynamo/dynamo) – GPU cluster management

* [Kubernetes](https://kubernetes.io/) – Container orchestration

* [PostgreSQL](https://www.postgresql.org/) + [pgvector](https://github.com/pgvector/pgvector) – Vector database

* [Valkey](https://valkey.io/) – High-performance cache

* [Traefik](https://traefik.io/) – Cloud-native reverse proxy

* [Forgejo](https://forgejo.org/) – Self-hosted Git

* [Argo CD](https://argo-cd.readthedocs.io/) – GitOps continuous delivery

* [Talos Linux](https://www.talos.dev/) – Kubernetes-native OS

* [Cilium](https://cilium.io/) – eBPF networking

* [Longhorn](https://longhorn.io/) – Distributed block storage

* [Unsloth](https://unsloth.ai/) – Efficient fine-tuning

* [Axolotl](https://github.com/OpenAccess-AI-Collective/axolotl) – Multi-GPU fine-tuning

* [Prometheus](https://prometheus.io/) & [Grafana](https://grafana.com/) – Monitoring


## 🏗️ Architecture

The Coordinator is an organisation's control centre. People, applications and NODEs talk to it, and it decides which engine answers.

> **Status.** This is what runs today. People sign in with the platform's own accounts, in Keycloak (ADR-034).

```mermaid
flowchart TB
    subgraph Use["People and applications"]
        Chat["Web chat and admin console"]
        Apps["Applications (OpenAI-compatible API)"]
        Launcher["Launcher and NODE"]
    end
    subgraph Coordinator["Coordinator"]
        Traefik["Traefik (HTTPS)"]
        API["Coordinator API (FastAPI)"]
        Rules["Operational mode, keys, workspaces"]
        Router["AI Router"]
        Agents["Agents (LangGraph)"]
        PG["PostgreSQL + pgvector"]
        Valkey["Valkey"]
        Bao["OpenBao (key vault)"]
        Keycloak["Keycloak (accounts)"]
    end
    subgraph Engines["Engines"]
        Llama["llama.cpp on the Coordinator"]
        Workers["GPU workers and clusters"]
        DC["vLLM, SGLang, Dynamo servers"]
    end
    Connectors["Connectors: Odoo and others"]
    Apps --> Traefik --> API
    Chat --> Traefik
    Launcher --> API
    API --> Rules --> Router --> Engines
    API --> Agents --> Router
    Agents --> Connectors
    API --> PG
    API --> Valkey
    API --> Bao
    API --> Keycloak
```

* **The AI Router** chooses the engine that may serve a request and answers soonest, and takes the next one when it fails ([AI Router](docs/developer/ai-router.md)).
* **The operational mode** decides what may leave the organisation. In 100% Sovereign AI nothing does ([Operational mode](docs/user/getting-started.md#switching-the-operational-mode)).
* **NODEs** connect outwards to the Coordinator and work on their own when it is away ([NODE architecture](docs/developer/node-architecture.md)).

[Architecture](docs/developer/architecture.md) describes all of it, and [Capabilities and use cases](docs/developer/capabilities-and-use-cases.md) says what works today and what is planned. The diagrams of the first design, with the workflows of Ask Someone, Good Answer and the GPU marketplace, are on a [page of their own](docs/developer/first-design-diagrams.md).

### Connector Architecture 

There is a three-tier model (Node → Coordinator → Hub) 

**The Node is the entry point.** It installs like LM Studio: signed installer, auto-update, no Docker, no WSL, no repo clone. 

The Coordinator is what a Node connects to when a team needs governance. 

A business system, such as an ERP or CRM, is optional. An administrator connects it under **Connections**, chooses what the AI may ask it and for which workspaces, and the Connector Gateway asks it. It only reads. Odoo 18, 19 and 20 are supported today.

For more details look at the [connector architecture](docs/developer/connector-architecture.md) and at [how to connect one](docs/user/business-systems.md).


### Screenshots


<img src="docs/screenshots/models.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/GPUs.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/vnp.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/training.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/deploy.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/monitor.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/containers.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/BackupRestore.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/settings.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/systemcheck.jpg" alt="NETTRADES Launcher" width="100%">




<img src="docs/screenshots/modules.jpg" alt="NETTRADES Launcher" width="100%">



The page of llama.cpp, the built-in engine

<img src="docs/screenshots/llamacpp.jpg" alt="NETTRADES Launcher" width="100%">



Also deploys Prometheus

<img src="docs/screenshots/grafana.jpg" alt="NETTRADES Launcher" width="100%">



And deploys Grafana for monitoring

<img src="docs/screenshots/prometheus.jpg" alt="NETTRADES Launcher" width="100%">





---
© 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. THE FUTURE OF WORK® is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
