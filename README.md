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

**Now they just install Ubuntu Linux on a computer and run the commands below to deploy the entire NETTRADES Sovereign AI Infrastructure in minutes — no cloud dependencies, no data leaving their control and no vendor lock-in.**

**They use their spare GPU capacity to talk to their organisations data.** 

**The Nettrades Platform is designed to build the Sovereign AI Infrastructure of the Autonomous Enterprises of the future.** 



## Tiers

### 1. NETTRADES Node (Mass Market / Node)
A 60-second, zero-dependency desktop application.
- **No Docker, No WSL2, No Odoo.**
- Runs natively on Windows, macOS, and Linux.
- Pools local GPUs into a single inference cluster.
- **VRAM Admission Controller** prevents out-of-memory crashes.
- Optional: **Join Coordinator** to contribute GPU or route requests upstream.
- *Perfect for: developers, small teams, and individuals wanting a local,
  private alternative to cloud AI.*

### 2. NETTRADES Coordinator (Enterprise / Coordinator)
The control plane for organisational AI.
- **Governance:** secrets and keys in OpenBao (a key vault), RBAC, append-only audit logs.
- **Reliability:** 6-tier fail-loud routing (HTTP 503 + Retry-After).
- **Scale:** FastAPI + LangGraph + PostgreSQL + Valkey, designed for millions of users.
- **Connectors:** Odoo via the low-latency `odoo-proxy` (preferred); SAP,
  Salesforce, and n8n via the MCP Gateway. Both coexist — see
  [`connector-architecture.md`](docs/developer/connector-architecture.md).
- Optional: **Federate with Hub** for marketplace participation.
- *Perfect for: enterprises requiring strict data sovereignty, compliance,
  and centralised GPU governance.*

### 3. NETTRADES Hub (Global / nettrades.ai)
The public marketplace and brokerage plane.
- **GPU Marketplace:** Buy / sell idle GPU capacity across the federated network.
- **Ask Someone:** Real-time expert consultation with Stripe escrow.
- **Job Matching:** AI-driven candidate ↔ project matching across tenants.
- **Federation:** Coordinates multi-tenant routing across many Coordinators.
- *Perfect for: anyone who wants to monetise GPU capacity or access expert
  and marketplace services.*

---

> **Odoo is optional.** The Node and Coordinator run fully without Odoo. Odoo is an opt-in connector via `odoo-proxy` or the MCP gateway. See [ADR-030](DECISIONS.md#adr-030) and [coordinator-minimal.md](docs/developer/coordinator-minimal.md).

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
1. Download the installer for your OS (`.exe`, `.dmg`, `.AppImage`).
2. Run the installer. No terminal required.
3. The Launcher opens and guides you through downloading your first model.

**System administrators (Coordinator):**
See the [Coordinator Getting Started Guide](docs/developer/getting-started.md).
```bash
git clone -b main https://github.com/nettrades/nettrades-platform.git
cd nettrades-platform
./scripts/nettrades-setup.sh deploy --production
```

## Marketplace participants (Hub):
Create an account at nettrades.ai and either connect an
existing Coordinator or follow the Node onboarding flow.

# Documentation

    [Architecture](docs/developer/architecture.md)

    [Strategic Roadmap](docs/developer/STRATEGIC-ROADMAP.md)

    [Handoff](docs/developer/HANDOFF.md)

    [API Reference](docs/developer/api-reference.md)

    [Connector Architecture](docs/developer/connector-architecture.md)

    [Database Schema](docs/developer/database-schema.md)

    [Environment Variables](docs/developer/environment-variables.md)
---


### Deploy in minutes, not months

NETTRADES Sovereign AI Platform uses a three-tier architecture:

* NETTRADES Node: The mass-market, zero-dependency desktop app (zero Docker, zero WSL).

* NETTRADES Coordinator: The enterprise tier that Nodes can connect to.

* NETTRADES Hub: The public marketplace and federation plane (nettrades.ai). Optional; not self-hostable.

The NETTRADES Sovereign AI Platform development environment could be installed on a Ubuntu 24.04 machine. 

Or you could partition the drive for dual boot and have Ubuntu 24.04 on one of the partitians, so that the NVIDIA Dynamo workers have direct access to the hardware. 

A production hub should run on Ubuntu bare metal or on a partitian, because:

* The Dynamo/vLLM tensor-parallel path requires NVLink, which WSL does not expose.

* WireGuard (ADR-009) requires a kernel module WSL does not reliably provide.

* The Configured hub in phase-deploy.sh installs wireguard-tools and expects wg-quick up to succeed.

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

# Clone the repository (use dev-deployment1 branch for latest development)
git clone -b dev-deployment1 https://github.com/nettrades/nettrades-platform.git

# Go into the nettrades-platform folder
cd nettrades-platform

# Make the scripts executable
chmod +x scripts/*.sh

# Run the full deployment when setting up a totally new development environment - NOT ON PRODUCTION
./scripts/nettrades-setup.sh all --force

# This command with the option "all" could take up to half an hour to run, so if you are using a laptop make sure it is plugged in.
# You could run this with other options too, see the full instructions below
# It asks for the web address and your password at the start, then it runs on its own.
# Then after half an hour when it has finished installing everything, you could run the Launcher

cd launcher

npm install

npm run build:win   # on Windows with WSL
# npm run build:mac   # on MAC for MAC
# npm run build:linux # on Linux for Linux

npm start

# This will launch the NETTRADES Sovereign AI PLATFORM

```


### Accessing Your Platform

During development the administration passwords are in the file:

nettrades-platform\deploy\docker\.env 

(The Nettrades Platform uses the nettrades-platform\deploy\docker\.env and the nettrades-platform\deploy\docker\docker-compose.yaml file not the odoo.config file)

Once the installation is complete find the passwords in the nettrades-platform/deploy/docker/.env file, open your browser and go to:

| Service | URL | Username | Password |
|---------|-------------|---------|-------------|
| Odoo Admin Console | http://YourDomainOrIP:8069 or http://localhost:8069 | admin | ODOO_ADMIN_PASSWORD in deploy/docker/.env |
| NVIDIA Dynamo API | http://YourDomainOrIP:8001/v1 or http://localhost:8001/v1 | (API Key) | DYNAMO_API_KEY in the .env file |
| Grafana | http://YourDomainOrIP:3001 or http://localhost:3001 | admin | GRAFANA_PASSWORD in the .env file |
| Prometheus | http://YourDomainOrIP:9090 or http://localhost:9090 | admin | PROMETHEUS_PASSWORD in the .env file  |
| Chat | https://YourDomainOrIP/chat or https://localhost/chat | your e-mail address | the first time: ./scripts/nettrades first-sign-in |
| Administration | https://YourDomainOrIP/admin or https://localhost/admin | the same | the same |
| llama.cpp UI | http://YourDomainOrIP:8080 or http://localhost:8080 | No login required | PROMETHEUS_PASSWORD in the .env file  |
| Forgejo | http://YourDomainOrIP:3000 or http://localhost:3000 | Set in after installation | Set in after installation  |

Forgejo is optional. If you only need the Sovereign AI platform (GPU orchestration, model serving, admin console), you don't need to use Forgejo. It is provided for customers who want to self-host Git capabilities or want to use it for Git Actions to deloy Kubernetes cluster with Argo CD. I you need Forgejo, just uncomment it in the file nettrades-platform\deploy\dockernettrades-platform\deploy\docker\docker-compose.yaml file 

For detailed step-by-step instructions, see the [Full Documentation](docs/index.md).


### One-Click NETTRADES Launcher

The quickest way to learn to use the NETTRADES Sovereign AI Platform is to play around with the NETTRADES Launcher on a development machine:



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


Work on the dev-deployment1 branch not on the main branch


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

**The NETTRADES Sovereign AI Platform deploys a complete, enterprise-grade AI engine entirely behind your corporate firewall in minutes, not months. It delivers local computational autonomy free from external cloud dependencies, unpredictable per-token pricing structures and structural legal exposure to foreign data-access legislation.**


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
| **🔐 Secure & Sovereign** | WireGuard VPN, gVisor isolation and full on-premise deployment options. |
| **🔄 Private model serving** | Use your spare GPUs to serve models and provide API Keys |
| **🎮 NVIDIA Dynamo** | Production-grade distributed inference with vLLM and llama.cpp fallback. |
| **🌐 mDNS/Avahi Discovery** | Automatic discovery of other GPUs on your network. |
| **📊 AI dashboards** | AI routing and montoring |
| **📊 ERP, CRM, HR, business logic** | Companies could enable built in ERP, CRM, HR and business logic if required |
| **🔌 [Connector Gateway](docs/developer/connector-architecture.md)** | Odoo through `odoo-proxy`; SAP, Salesforce and n8n through MCP. The retired `nettrades_bridge` addon is not used. |
| **🤖 Agentic AI** | [LangGraph-based](docs/developer/LangGraph-Agent-State-Machine-Diagram.md) multi-agent system for autonomous enterprise operations with transaction control, error handling and state control |
| **🔐 Confidential Computing** - coming soon| Configurable Confidential Computing (AMD SEV-SNP or Intel TDX)  that could be enabled to autodetect and run on hardware that supports it. |
| **🧠️ Expert loop and fine tuning** - coming soon | Your experts review AI answers (Ask Someone, Good Answer); their corrections fine-tune your own model on your own GPUs, and a new version goes live only after passing an evaluation gate ([ADR-039](docs/developer/architecture.md#10a-the-expert-loop-adr-039)). |
| **🖥️ [GPU Marketplace - coming soon](docs/developer/distributed-gpu-network-trusted-vs-untrusted.md)** | Distributed GPU sharing. Based on company policy and set in the configuration screens|


## Enterprise Support

| Service | What You Get |
| :--- | :--- |
| **SLA** | Standard or premium SLA options available |
| **Incident Response** | Critical issue response within hours |
| **Commercial License** | Scale beyond 25 Nodes/computers, host commercial services, and keep modifications proprietary |
| **Custom Features** | Feature development roadmap prioritisation |
| **Security Audits** | Regular security review and updates |

## ⚖ Licensing

NETTRADES wants AI to be used ethically and responsibly. The platform is dual-licensed under the **NETTRADES Source-Available 1.0** (`SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0`) **or** the **NETTRADES Commercial License** (`SPDX-License-Identifier: LicenseRef-NETTRADES-Commercial`). Third-party components are governed by their respective upstream licenses in [OPEN-SOURCE-NOTICES.txt](OPEN-SOURCE-NOTICES.txt):

- **Households, Developers & Small Companies:** **100% Free** to download, modify, and run in production (up to **1 Coordinator + 25 Nodes/computers**, under **$1M ARR / £800k** and **$2M funding / £1.6M**), including building and hosting your own end-user apps or agents (no raw GPU/inference resale).
- **Schools, Colleges, Universities, Charities & Hospitals:** **100% Free** at unlimited scale (unlimited Coordinator and Nodes/computers).
- **Growth Companies (26 to 100 Nodes/computers or > $1M ARR):** **$199/month** flat Commercial License ([COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md)).
- **Large Enterprises (> 25 Nodes/computers) & Cloud/GPU Hosting Providers:** Custom flat-rate Enterprise EULA — contact **legal@nettrades.ai**.
- **Your IP Stays Yours:** All model weights fine-tuned on your private data and all custom AI agents you build remain **100% your sole IP** (unless voluntarily contributed to `https://github.com` under our [CLA](Contributor-License-Agreement.md)).
- **Ethical Commitment:** All free, institutional, and commercial deployments are strictly bound by our [ETHICAL-STATEMENT.md](ETHICAL-STATEMENT.md).
- **Contributors:** Developers are welcome to submit pull requests via our Contributor License Agreement ([CONTRIBUTING.md](CONTRIBUTING.md)).

For enterprise license keys (> 25 Nodes/computers or cloud hosting partnerships), contact **legal@nettrades.ai**.

### Commercial Edition (Paid)
* **Proprietary Autonomy:** Maintain your modifications, custom agent configurations, and proprietary enterprise database schemas as private assets across unlimited Coordinators and Nodes/computers.
* **Contractual Enforcement:** Binds corporate users to our ethical restrictions via enforceable contract law, identity checks (KYC), and platform audit verifications.

For enterprise pricing matrices or to apply for a commercial deployment key, contact **legal@nettrades.ai**.

### Patent Notice

**Patent Pending.** The distributed inferencing architecture, heterogeneous GPU/CPU orchestration, and deterministic failover methods implemented in the **NETTRADES Sovereign AI Platform** are protected by pending patent applications owned by **NETTRADES LIMITED** (UK Company No. 08160657). For current patent status, see [nettrades.com](https://nettrades.com) and [LEGAL/IP-AND-PATENTS.md](LEGAL/IP-AND-PATENTS.md).

Use of this software under the **NETTRADES Source-Available License 1.0** receives only a limited, conditional, revocable patent license strictly restricted to the permitted non-production and Additional Use Grant scopes in [LICENSE.txt](LICENSE.txt) (up to **1 Coordinator and 25 Nodes/computers** for households and small businesses under $1M ARR / $2M funding, or unlimited scale for accredited educational institutions, charities, and hospitals) and strictly conditioned upon continuous compliance with [ETHICAL-STATEMENT.md](ETHICAL-STATEMENT.md). Any commercial deployment exceeding **1 Coordinator or 25 Nodes/computers**, exceeding the small-business revenue/funding thresholds, offering cloud/SaaS hosting, or performing unlicensed re-implementation receives **no express or implied patent license** and requires a separate [Commercial License](COMMERCIAL-LICENSE.md) from NETTRADES LIMITED.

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

* OS: Linux (Ubuntu 24.04 recommended) or macOS with Docker Desktop or Windows with WSL with Docker Desktop.

* Hardware: Minimum 8 GB RAM (16 GB recommended), 50 GB free disk.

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

All other passwords and keys are generated. They are in `deploy/docker/.env`, which only you can read. A Coordinator installed this way runs in production mode: scripts that overwrite or delete data refuse to run or ask first. Add `--development` for a computer to try things out on.

##### With a profile

```bash

./scripts/nettrades-setup.sh all --force

```
This will run all phases (system preparation, environment setup, deployment and module installation) in development mode. It asks only for the web address and your password. `--domain=ADDRESS` answers the first one, and with `--auto` nothing is asked.

⚠️ Warning: Do not use --force on existing systems or production systems - it will wipe all the data

#### Usage

```bash
    ./nettrades-setup.sh <PROFILE> [options]   (CLI mode)
    ./nettrades-setup.sh                       (asks what to install)
    ./nettrades-setup.sh --help                Shows  help.
```

### Phases

The installer executes phases in this order:

| Phase | Description | Purpose | Current Profiles Using It |
|---------|-------------|-------------|-------------|
| `0` | System Preparation & Hardening | Installs system-level dependencies - Docker, Docker Compose, UFW, NVIDIA drivers (if GPU), configures firewall, SSH hardening, installs fail2ban, sets system limits and checks for gVisor. | deploy, k8s, all |
| `1` | Development Environment | All Python scripts are run inside the venv virtual environment. Phase 1 creates the venv virtual environment and installs dependencies, generates secure passwords, API keys, WireGuard keys, and creates .env. | dev, deploy, k8s, all |
| `2` | Single-VM Deployment | Installs NVIDIA Dynamo + llama.cpp fallback, builds custom images (Odoo, LangGraph), prepares Odoo addons, initialises the database, starts all Docker Compose services and performs health checks. | deploy, all |
| `3` | Kubernetes Scaling | Provisions Talos VMs, applies Kubernetes manifests, installs Argo CD, Prometheus, Grafana, NVIDIA Dynamo and WireGuard. | k8s |
| `4` | Module Installation | Installs all NETTRADES custom Odoo modules in the correct dependency order. | all, modules |
| `5` | Monitoring Setup | Deploys Prometheus and Grafana | all, monitoring |

All phases are idempotent – you can safely re-run the script to fix or upgrade your deployment.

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

Operator secrets are stored in **OpenBao** (MPL-2.0, Raft storage, no host port). The Coordinator's bootstrap `.env` contains only four values: `POSTGRES_PASSWORD`, `OPENBAO_UNSEAL_KEY`, `DOMAIN`, and `ADMIN_EMAIL` (ADR-022). The service token and recovery token live in `deploy/docker/secrets/` and are mounted read-only into the services that read secrets. The Node uses the OS keychain (DPAPI / macOS Keychain / Secret Service).

There is no `.env` sync from Odoo. `_sync_to_env` is deleted.




### 📦 Other Installation Options


#### ENVIRONMENTS

    --development   Development mode (no SSH hardening, firewall relaxed) [default]
    
    --production    Production mode (SSH hardening, UFW, WireGuard, fail2ban)
    
#### PROFILES (CLI)    

| Profile | Description |  Phase  | Environment |
|---------|-------------|-------------|----------|
| `dev` | Sets up a development environment (Python dependencies, .env, Odoo deps)   | Phase 1 only | Development Environment |
| `deploy` | Sovereign AI in a Box |  Phases 0, 1, 2 | Single Computer or VM |
| `router` | Sovereign AI Router (adds connector/routing config) |  Phases 0, 1, 2 | Single Computer or VM |
| `k8s` | Kubernetes deployment (Talos, Argo CD, manifests) – advanced | Phases 0, 1, 3  | Kubernetes |
| `modules` | Installs or upgrades all NETTRADES Odoo modules |  Phase 4 | Any |
| `monitoring` | Deploys Prometheus + Grafana (on existing stack) | Phase 5  | Any |
| `all` | Full production deployment + modules (e.g. for production website) | Phases 0, 1, 2, 4, 5  | Any |

### ⚙️ Useful Options (CLI)

| Option | Effect |
|---------|-------------|
| `--force` | Re-run phases even if they were already completed ⚠️ WARNING: OVER WRITES EVERYTHING |
| `--upgrade` | Upgrade Odoo modules instead of fresh install |
| `--skip-installed` | Skip already installed Odoo modules. |
| `--domain=ADDRESS` | The web address: a domain name or an IP address. Also changes it on an existing installation. |
| `--auto` | Run in non-interactive mode (use defaults, no prompts). For CI/CD testing (⚠️ WARNING: use with caution)|
| `--production` | Set environment to production (applies hardening) |
| `--development` | Set environment to development (no hardening) [default] |
| `--with-finetune` | Install fine-tuning packages (torch, unsloth, axolotl) |
| `--with-grove` | Deploy Grove observability platform (future scaling) |
| `--with-kai` | Deploy KAI Scheduler for GPU scheduling (K8s) requires Phase 3 (Kubernetes)|
| `--with-cuvs | Install RAPIDS cuVS for GPU-accelerated vector search (requires NVIDIA GPU) |
| `--validate-config | Validate all configuration files before deployment |
| `--platform` | Override platform detection (linux, macos, wsl) |
| `--phases=0,1,2` | Run a custom list of phases (overrides profile) |
| `--regenerate-secrets` | Regenerate all secrets in .env (⚠️ WARNING: use with caution, you will be locked out) |
| `--reset-data` | Wipe all containers and volumes (⚠️ WARNING: destroys data!) |

Key Point: KAI Scheduler CANNOT run on a single VM. It requires Kubernetes (Phase 3).

⚠️ WARNING: DO NOT RUN --force ON PRODUCTION ENVIRONMENTS

All Python scripts are run inside the venv virtual environment.

Phase 1 creates the venv virtual environment and installs dependencies.

If you use the format 

--phases=0,1,2

Make sure Phase 1 is always ran


### 🔹 Command-Line (CLI) Mode (for automation or advanced users)

You can specify a profile and options directly:

| Command | Effect |
|---------|-------------|
| ./scripts/nettrades-setup.sh                        |  Asks what to install |
| ./scripts/nettrades-setup.sh deploy --auto          |  Automated single computer deployment (development/internal) |
| ./scripts/nettrades-setup.sh deploy --production    |  Deploy single computer with production hardening |
| ./scripts/nettrades-setup.sh all --force            |  Full re-deployment |
| ./scripts/nettrades-setup.sh all --with-finetune    |  Include fine-tuning packages |
| ./nettrades-setup.sh all --with-cuvs                |  Include RAPIDS cuVS for GPU-accelerated vector search |
| ./nettrades-setup.sh all --validate-config          |  Validate configuration before deployment |
| ./scripts/nettrades-setup.sh k8s --with-kai         |  Kubernetes with KAI Scheduler |
| ./scripts/nettrades-setup.sh deploy --with-grove    |  Deploy with Grove observability |
| ./scripts/nettrades-setup.sh dev 	   |  Development environment only on an existing development machine |
| ./scripts/nettrades-setup.sh modules   |  Install the Odoo modules (only do this after the development environment is set up   |
| ./scripts/nettrades-setup.sh modules --upgrade  |  Upgrade the Odoo modules   |

```bash

--all installs  Phase 0 → Phase 1 → Phase 2 → Phase 4 → Phase 5

```

The --all profile is idempotent - you can re-run it safely
Hardens single-VM deployment
During Phase 1 the .env file is generated in deploy/docker/  from the .env.example file 
All Odoo modules installed
Monitoring stack deployed

If you wants to minimise resource usage and skip monitoring then you could still use the --phases option

```bash

./scripts/nettrades-setup.sh --phases=0,1,2,4

```


Enterprise Production with kubernetes + grove + kai 

```bash

./scripts/nettrades-setup.sh --phases=0,1,2,4 --grove --kai

```
KAI requires Phase 3 (Kubernetes)




After each phase is completed the following files are created:

nettrades-platform\.phase-0-complete

nettrades-platform\.phase-1-complete

nettrades-platform\.phase-2-complete

nettrades-platform\.phase-3-complete

nettrades-platform\.phase-4-complete

nettrades-platform\.phase-5-complete

So that if you rerun it without --force it does not override the previous phase.

Use --force flag to re-run even if already completed


### If you want to REINSTALL everything on a development environment you could run the commands below 

-  DO NOT USE THIS ON PRODUCTION - IT WILL OVER WRITE EVERYTHING INCLUDING THE ADMIN LOGINS

```bash

# 1. Stop any running containers (optional but safe)
# cd ~/nettrades-platform/deploy/docker && docker compose down

# 2. Delete the existing .env and phase markers
# cd ~/nettrades-platform
# rm -f deploy/docker/.env .phase-*-complete

# 3. Run the setup interactively (no --auto, so you can confirm settings)
# ./scripts/nettrades-setup.sh all --force

```
-  DO NOT USE THIS ON PRODUCTION - IT WILL OVER WRITE EVERYTHING INCLUDING THE ADMIN LOGINS


#### Finetuning

The Docker-compose.yaml file uses the official, pre-built Unsloth image

AI Startup (Full) single server with finetune

```bash

./scripts/nettrades-setup.sh --phases=0,1,2,4,5 --finetune 

```

Or you could run

```bash

./nettrades-setup.sh all --with-finetune

```

It could also start finetuning with: 

```bash

docker compose --profile finetune up -d self-improving

```


Default installation: ./nettrades-setup.sh all --force (or the launcher's default) does not enable fine-tuning. This keeps the platform lightweight and fast for most users.

On-demand activation: Users can enable fine-tuning later via the launcher, which will start the self-improving container (pulling the official Unsloth image) without rebuilding anything.

In the deploy tab of the launcher, there is a checkbox:

    Fine-Tuning (Unsloth/Axolotl) – Train and fine-tune models on your GPUs.

When checked, the launcher passes --with-finetune to the installation script. This is already wired up in main.js (run-install handler) and works correctly.



### 🔑 Database Password Management

During Phase 1, the script generates a random password for PostgreSQL. The password generator already removes special characters (+, /, =) to ensure compatibility with Odoo’s command-line tools.

In the past when people encountered authentication errors, they simplified the password by editing .env and updating the PostgreSQL user:

```bash

docker exec -it docker-postgres-1 psql -U odoo -c "ALTER USER odoo WITH PASSWORD 'odoo123';"

```
Make sure you update the password in .env and restart Odoo if you do this.



### 📦 Installing Future Modules

The all profile automatically installs all NETTRADES modules. If you need to install or upgrade them later, run:

```bash

cd /root/nettrades-platform
git pull origin dev-deployment1
./scripts/install-modules.sh --force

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

* The Odoo container is named odoo and listens on port 8069.

* PostgreSQL uses a named volume postgres_data to persist data.

* llama.cpp is configured for CPU inference; for GPU, replace the image with ghcr.io/ggml-org/llama.cpp:server-cuda and set -ngl 999 in the command.

* gVisor is used for container isolation on CPU services (Odoo, LangGraph). GPU services (NVIDIA Dynamo) use the default runtime.


### 🛠️ Next Steps

* Configure fairness – Settings → Technical → Fairness → Global Configuration

* Set up GPU marketplace – Settings → GPU → Marketplace

* Connect WireGuard peers for secure distributed GPU communication

* Import sample data (optional) – see docs/developer/import-demo-data.md


### Making A Release

Before making a release: Run

```bash
cd nettrades-platform/requirements
pip install pip-tools
pip-compile requirements.in -o requirements-lock.txt
pip-compile requirements-dev.in -o requirements-dev-lock.txt
```

and commit the lock file so that it uses specific versions of dependencies and the application is consistent. Or else as new versions of dependencies are released it will try to use those. 

If you want to generate hashes for security (recommended), add --generate-hashes:

```bash

cd nettrades-platform/requirements
pip-compile requirements.in -o requirements-lock.txt --generate-hashes
pip-compile requirements-dev.in -o requirements-dev-lock.txt –generate-hashes

```


### Building the Launcher

You could build an Launcher for different environments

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
    
The deployment scripts and the Launcher implement the following flow

```mermaid

flowchart TD
    A[Start installation] --> B{Is there a NETTRADES Coordinator on the network?}
    B -- Yes --> C[Install as a Nodes on computers]
    B -- No --> D{Is Odoo installed on this machine?}
    D -- Yes --> E{Is Odoo already running?}
    E -- Yes --> F[Add NETTRADES schema and modules to existing Odoo]
    E -- No --> G[Ask user: install as new hub?]
    D -- No --> H[Ask user: install as new hub?]
    G --> I[Install full NETTRADES hub]
    H --> I

```
#### Detection mechanisms:

* mDNS / DNS-SD to discover other NETTRADES nodes.

* Check for Odoo’s typical ports (8069, 8072) or attempt to connect to the Odoo database.

* The Launcher can prompt the user if automatic detection fails.

#### Node installation installs only:

* WireGuard client to connect to the Coordinator.

* Inference engine (llama.cpp / vLLM / Dynamo worker).

* A minimal heartbeat agent (Python or Go) that registers itself with the Coordinators proxy and pulls inference jobs.

* No PostgreSQL, no Odoo, no Redis, no LangGraph.

The Nettrades Sovereign AI Platform has transaction control, error handling and state control with LangGraph, therefore when working with Odoo it relies on Odoo's ORM and database for transaction control. Since the agents' tools (odoo_tools.py) perform CRUD operations directly on Odoo, all transactional integrity is managed by Odoo's database. This provides ACID guarantees. To prevent privilege escalation, the agent inherit the permissions of the human who triggered it. The Nettrades Sovereign AI Platform has its own nettrades_ tables too decouple from Odoo and make future upgrades easier and integration with other enterprise systems easier, while maintaining transaction control and error handling.  


#### WireGuard

There are two [WireGuard](docs/developer/wireguard.md) VPNs used in the NETTRADES platform:

* 'Admin VPN' – for secure administrative SSH access.

* 'Internal WireGuard'  – For internal encrypted machine-to-machine communication between the different microservices that make up the NETTRADES platform (e.g., Odoo, LangGraph, Dynamo).
    
| VPN | Port | Subnet |Purpose |Who Uses It |
|--------|---------|--------------|--------------|--------------|
| `Admin VPN` | 51821 | 10.10.10.0/24 | Secure SSH access for administrators| Secure SSH access for administrators|
| `Internal WireGuard` | 51820 | 10.0.0.0/16 | Service-to-service encryption | Microservices (LangGraph, NVIDIA dynamo, etc.) |


### ❓ Troubleshooting

For more information on [troubleshooting](docs/developer/troubleshooting.md) see the [troubleshooting](docs/developer/troubleshooting.md) section.


##### Odoo fails to start with “password authentication failed”

* The POSTGRES_PASSWORD is in nettrades-platform\deploy\docker\.env

* Use a simple password (e.g., odoo123) without special characters.

* Update the PostgreSQL user password with ALTER USER odoo WITH PASSWORD 'your_password';.   or in wsl run Run: docker exec -it docker-postgres-1 psql -U odoo -c "ALTER USER odoo WITH PASSWORD 'odoo123';"

* Change the POSTGRES_PASSWORD in nettrades-platform\deploy\docker\.env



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


##### `No such container: odoo` during module installation

* Add `container_name: odoo` to the Odoo service in `docker-compose.yaml` and recreate the container.


##### Port 8069 already in use

* Change the host port in `docker-compose.yaml` (e.g., "8069:8069" → "8069:8069" is fixed; if you need a different port, change the left side).


##### LangGraph returns 500

* Check `docker compose logs langgraph`. Verify `LANGGRAPH_API_KEY` in `.env`.


##### LangGraph agent fails to start

* Check logs: docker compose logs langgraph.

* Ensure DATABASE_URL in docker-compose.yaml points to postgres with the correct password.


##### Other issues

* Logs: Check docker compose -f deploy/docker/docker-compose.yaml logs for service logs.

* Re-run safely: The script is idempotent; just run it again with --force if needed.

* GPU not detected: Ensure NVIDIA drivers are installed and nvidia-smi works.

For more detailed information, see the docs/ folder.


# All services

To read the logs on all servers in WSL terminal window run 

```bash
cd nettrades-platform/deploy/docker
docker compose logs -f
```

# Specific service

To read the logs on specific servers in WSL terminal window run: 
```bash
cd nettrades-platform/deploy/docker
docker compose logs -f odoo
docker compose logs -f postgres
docker compose logs -f langgraph
```


#### 🧪 Advanced: Kubernetes / Distributed Deployment

If you’re ready to scale to multiple nodes with Kubernetes, use:
```bash

./scripts/nettrades-setup.sh k8s --auto
```
This requires a Proxmox host or openstack and pre-configured Talos images. For details, see `docs/developer/kubernetes-deployment.md`.


### Troubleshooting a server

Odoo returns 502 – Wait 30 seconds for PostgreSQL to start.

SSL certificate not issued – Ensure port 80 is open and DNS resolves correctly.

GPU not detected – Run nvidia-smi; if not available, install NVIDIA drivers.

LangGraph returns 500 – Check docker compose logs langgraph and verify PROXY_API_KEY matches ODOO_API_KEY in .env.

Proxy not responding – Run docker compose logs odoo-proxy and verify Odoo is reachable.

For more detailed help, see the [Full Documentation](docs/index.md).

### Next Steps

[Single VM Deployment](docs/developer/single-vm-deployment.md)

[Kubernetes Deployment](docs/developer/kubernetes-deployment.md)

[GPU Node Deployment](docs/developer/gpu-node-deployment.md)

[Developer Guide](docs/developer/index.md)



## Technology Stack

### Currently Implemented

| Layer | Component | Technology | Version | License | Notes |
|---------|-------------|-------------|---------|-------------|-------------|
| `Business Logic` | ERP / CRM / HR | Odoo (optional connector) | 19 CE | LGPL-3 | Optional. The Coordinator runs without it (ADR-030). |
| `Job Queue` | Async processing | OCA queue_job | 19.0 | LGPL-3 | Background jobs |
| `Payments` | Payment processing | Odoo & OCA payment_stripe | 19.0 | LGPL-3 | Payment integration |
| `Database` | Primary database | PostgreSQL + pgvector | 17 | PostgreSQL | Vector embeddings |
| `Cache` | Session / Rate limiting | Valkey | 8 | BSD-3 | High-performance cache |
| `Object Storage` | Files / Models | MinIO / S3 | Latest | AGPL-3 | Model artifacts |
| `Agent Orchestration` | Multi-agent framework | LangGraph | Latest | MIT | Stateful agents |
| `Agent State` | Checkpointing | LangGraph Checkpoint Postgres | Latest | MIT | Durable workflows |
| `GPU Management` | Cluster management | NVIDIA Dynamo | Latest | Apache-2.0 | GPU orchestration |
| `Fine-Tuning` | Model training | Unsloth | Latest | Apache-2.0 | LLM fine-tuning |
| `Inference` | LLM serving | vLLM, llama.cpp, SGLang | Latest | MIT | High-performance inference |
| `Ingress` | Reverse proxy | Traefik | Latest | MIT | Dynamic routing |
| `Database Operator` | PostgreSQL operator | CloudNativePG | Latest | Apache-2.0 | PostgreSQL management |
| `VPN` | Secure networking | WireGuard | Latest | GPL-2.0 | Secure tunnels |
| `Keys Store` | Key vault | OpenBao | 2.7.3 | MPL-2.0 | The key vault: operator secrets, service credentials, provider and API keys, with every access in its audit log (ADR-020, ADR-022) |
| `Sandboxing` | Container isolation | gVisor | Latest | Apache-2.0 | Secure containers (CPU services) |
| `Metrics` | Monitoring | Prometheus | Latest | Apache-2.0 | Metrics collection |
| `Dashboards` | Visualisation | Grafana | Latest | AGPL-3.0 | Monitoring dashboards |
| `Git / CI` | Source control / CI | Forgejo | Latest | MIT | Self-hosted Git |
| `GitOps` | Continuous delivery | Argo CD | Latest | Apache-2.0 | Declarative deployments |

> **Note:** The "License" column lists each third-party component's upstream license, **not** the NETTRADES platform's license. The platform itself is dual-licensed as described in the [Licensing](#-licensing) section. 

The system currently uses hub, Coordinator, Node architecture with docker containers which scales well already. NVIDIA Dynamo is also being used. Kubernetes may be used on the Hub in the future. 


### Partially Implemented

| Layer | Component | Technology | Version | License | Notes |
|---------|-------------|-------------|---------|-------------|-------------|
| `Orchestration` | Container orchestration | Kubernetes | Latest | Apache-2.0 | Container management |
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
| `[User Guide](docs/user/index.md)`	| For end-users – companies, freelancers, job-seekers |
| `[Developer Guide](docs/developer/index.md)`	| For developers extending the platform | 
| `[Operations Guide](docs/developer/index.md)`	| For system administrators and DevOps |
| `[API Reference](docs/developer/api-reference.md)`	| Complete API documentation |
| `[Architecture Overview](docs/developer/architecture.md)`	| System architecture diagrams and explanations	|
| `[Core Models](docs/developer/core-models.md)`	| Reference for all custom Odoo models |
| `[Database Schema](docs/developer/database-schema.md)`	| Complete database schema |
| `[Glossary](docs/developer/glossary.md)`	| Key terms and definitions |
| `[Contributing Guide](CONTRIBUTING.md)`	| How to contribute to the project |
| `[Roadmap](docs/governance/roadmap.md)`	| Project roadmap and milestones |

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

* [Installation Guide](docs/developer/module-installation-order.md) – Step-by-step module installation.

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

#### INFERENCE ARCHITECTURE:
* Primary: NVIDIA Dynamo (GPU-accelerated, distributed, includes vLLM)
* Fallback: llama.cpp (CPU, zero-dependency)
* **The Coordinator** provides governance and GPU resource management. **Odoo is an optional connector** — the Coordinator runs fully without it (ADR-030).

##### [Universal Enterprise AI Fabric (UEAF)](docs/developer/nvidia-dynamo-integration.md)

NetTrades leverages NVIDIA Dynamo as the central orchestrator, vLLM for homogeneous GPU clusters (NVIDIA/AMD), and llama.cpp for CPU/mixed environments. 


```
+-------------------------------------------------------+
|              NetTrades Core (LangGraph Agents)        |
|                  Odoo ERP & Business Logic            |
+---------------------------+---------------------------+
                            | (HTTP/REST, localhost:8000)
                            ▼
+-------------------------------------------------------+
|           NVIDIA Dynamo Global Coordinator            |
|  - OpenAI-compatible API gateway                      |
|  - KV-cache aware smart router                        |
|  - Global request queue & load balancing              |
|  - Node health monitoring & failover                  |
+---------------------------+---------------------------+
                            |
       (WireGuard VPN Mesh – encrypted overlay)
                            |
    +-----------+-----------+-----------+
    |           |           |           |
    ▼           ▼           ▼           ▼
+--------+  +--------+  +--------+  +--------+
| NVIDIA |  |  AMD   |  | Intel  |  |  CPU   |
|  Node  |  |  Node  |  |  Node  |  |  Mesh  |
|(vLLM)  |  |(vLLM)  |  |(vLLM)  |  |(llama) |
+--------+  +--------+  +--------+  +--------+


```

### Architecture Overview And Future Enhancements

### System Architecture

```mermaid

graph TB
    subgraph Frontend["Frontend Layer"]
        Web["Odoo Website / Portal"]
        PWA["Mobile PWA"]
        NettradesUI["Nettrades-UI (Talks to Odoo for Authentication via Odoo-Proxy) / AI Chat"]
        Llamacpp["Llama.CPP-UI / AI Chat"]
        VSCode["VS Code Extension"]
        Launcher["NETTRADES Launcher (Electron)"]
    end

    subgraph Integration["Integration & Orchestration Layer"]
        Supervisor["LangGraph Supervisor Agent"]
        Agents["Specialised Sub-Agents"]
        MCP["Odoo-Proxy Bridge"]
        Connector["connector-gateway (retired nettrades_bridge)"]
    end

    subgraph AI["AI Inference & Training Layer"]
        Router["Provider Router Logic"]
        Dynamo["NVIDIA Dynamo Server(s)"]
        vLLM["vLLM Workers (GPU)"]
        llama_cpp["llama.cpp (CPU)"]
        llama_cppfallback["llama.cpp (CPU Fallback)"]
        FineTune["Fine-Tuning Jobs (Unsloth/Axolotl)"]
        External["External LLM APIs (OpenAI, Anthropic)"]
    end

    subgraph Core["Odoo Layer (Optional Connector)"]
        Odoo["Odoo 19 CE Instance"]
        Modules["Custom NETTRADES Modules"]
        Fairness["nettrades_fairness"]
        SelfImproving["Self-Improving Modules"]
    end

    subgraph Data["Data Layer"]
        PG["PostgreSQL 17 + pgvector"]
        Valkey["Valkey 8"]
        S3["MinIO / S3 (Models & Backups)"]
    end

    subgraph Security["Security & Network Layer"]
        WG["WireGuard Mesh/Coordinator"]
        gVisor["gVisor Container Runtime (CPU Services)"]
        TEE["TEE / Confidential Computing"]
    end

    Frontend --> Core
    Frontend -->|Direct API Call| Integration
    Integration --> MCP --> Core
    Integration --> Router --> AI
    AI --> Dynamo --> vLLM
    AI --> Dynamo --> llama_cpp
    AI --> llama_cppfallback
    AI --> FineTune
    AI --> External
    Core --> Data
    Core -. Orchestrates .-> Security
    Security -. Secures .-> AI
    Fairness --> Data
    SelfImproving --> Data

```



Detailed architecture diagrams are available in the [docs/developer/](docs/developer/index.md) folder.

### Connector Architecture 

There is a three-tier model (Node → Coordinator → Hub) 

**The Node is the entry point.** It installs like LM Studio: signed installer, auto-update, no Docker, no WSL, no repo clone. 

The Coordinator is what a Node connects to when a team needs governance. 

Odoo is optional: `odoo-proxy` for fast Odoo calls, MCP for SAP/Salesforce/n8n.

The Connector Architecture is odoo-proxy for Odoo and MCP for SAP/Salesforce/n8n etc.

odoo-proxy remains the fast Odoo connector while MCP covers SAP/Salesforce/n8n

For more details look at the (connector architecture)[docs/developer/connector-architecture.md]


### NETTRADES AI Hub Architecture

```mermaid

graph TB
    subgraph External["External Access"]
        Users["Users"]
        DNS["GeoDNS"]
    end

    subgraph Hub["NETTRADES Hub (nettrades.ai)"]
        subgraph Edge["Edge Layer"]
            Traefik["Traefik Cluster"]
            MetalLB["MetalLB"]
        end

        subgraph Control["Control Plane"]
            K8s["Kubernetes API"]
            KAI["KAI Scheduler (GPU-aware)"]
            Argo["Argo CD"]
        end

        subgraph App["Application Layer"]
            Odoo["Odoo 19 CE (3+ replicas)"]
            LangGraph["LangGraph (3+ replicas)"]
            Proxy["Odoo Proxy"]
        end

        subgraph GPU["GPU Worker Pool"]
            Dynamo["NVIDIA Dynamo Controller"]
            Prefill["Prefill Workers"]
            Decode["Decode Workers"]
            Llama["llama.cpp Workers"]
            gVisor["gVisor Runtime (CPU services)"]
        end

        subgraph Data["Data Layer"]
            PG["PostgreSQL + pgvector<br/>(CloudNativePG)"]
            Valkey["Valkey Cluster"]
            MinIO["MinIO / S3"]
            Longhorn["Longhorn Storage"]
        end

        subgraph Observability["Observability Layer"]
            Prom["Prometheus"]
            Loki["Loki"]
            Tempo["Tempo"]
            Grove["Grove (Unified Observability)"]
        end
    end

    subgraph Node["Client Company (Node)"]
        NodeApp["Local Odoo/LangGraph"]
        NodeGPU["Local GPU Pool"]
        NodeVPN["WireGuard Tunnel"]
    end

    Users --> DNS --> Traefik
    Traefik --> Odoo
    Traefik --> LangGraph
    LangGraph --> Dynamo
    Dynamo --> Prefill
    Dynamo --> Decode
    Dynamo --> Llama
    KAI --> Prefill
    KAI --> Decode
    KAI --> Llama
    Prom --> Grove
    Loki --> Grove
    Tempo --> Grove
    NodeVPN -->|"Encrypted Tunnel"| Hub
    NodeGPU -->|"Distributed Inference"| Dynamo

```



```text
┌───────────────────────────────────────────────────────────────────────────────────────┐
│                              NETTRADES HUB (nettrades.ai)                             │
│                                                                                       │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  │
│  │   ODOO      │  │  LANGGRAPH  │  │   DYNAMO    │  │  LLAMA.CPP  │  │  POSTGRES   │  │
│  │  Governance │  │  Agents     │  │  NVIDIA     │  │  Fallback   │  │  + pgvector │  │
│  │  Marketplace│  │  Orchestr.  │  │  Inference  │  │  CPU        │  │  RAG        │  │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  │
│                                                                                       │
│  ┌─────────────────────────────────────────────────────────────────────────────────┐  │
│  │                         GPU Marketplace & Training                              │  │
│  └─────────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                       │
└───────────────────────────────────────────────────────────────────────────────────────┘
                                          │                                     │
                                    WireGuard VPN                               │
                                          │                                     │
                                          ▼                                     │
┌───────────────────────────────────────────────────────────────────────┐       │
│                          CLIENT COMPANY (Coordinator)                       │       │
│                                                                       │       │
│ ┌───────────┐ ┌───────────┐ ┌───────────┐ ┌───────────┐ ┌───────────┐ │       │
│ │   ODOO    │ │ LANGGRAPH │ │ DYNAMO    │ │ LLAMA.CPP │ │ POSTGRES  │ │       │
│ │  Company  │ │ Local     │ │ Local     │ │ Fallback  │ │ + pgvector│ │       │
│ │  Admin    │ │ Agents    │ │ Inference │ │ CPU       │ │ RAG       │ │       │
│ └───────────┘ └───────────┘ └───────────┘ └───────────┘ └───────────┘ │       │
│                                                                       │       │
│  ┌─────────────────────────────────────────────────────────────────┐  │       │
│  │            Company GPUs for Local Inference & Training          │  │       │
│  └─────────────────────────────────────────────────────────────────┘  │       │
│                                                                       │       │
│  ┌─────────────────────────────────────────────────────────────────┐  │       │
│  │                  NETTRADES LAUNCHER (Employees)                 │  │       │
│  │            Chat, Models, GPU Management, Marketplace            │  │       │
│  └─────────────────────────────────────────────────────────────────┘  │       │
│                                                                       │       │
└───────────────────────────────────────────────────────────────────────┘       │
                                                                                │
                                                                          WireGuard VPN
                                                                                │
                                                                                ▼
┌───────────────────────────────────────────────────────────────────────────────────────┐
│                          OR HOME USER (Node)                                    │
│                                                                                       │
│  ┌────────────────────────────────────────────────────────────────────────────────┐   │
│  │                         NETTRADES LAUNCHER                                     │   │
│  │                    Chat, Models, GPU Sharing, Distributed Inference            │   │
│  └────────────────────────────────────────────────────────────────────────────────┘   │
│                                                                                       │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                   │
│  │  LLAMA.CPP  │  │   DYNAMO    │  │  WIREGUARD  │  │  VALKEY     │                   │
│  │  CPU        │  │  Local      │  │  VPN        │  │  Cache      │                   │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘                   │
│                                                                                       │
└───────────────────────────────────────────────────────────────────────────────────────┘
```


### NETTRADES LAUNCHER

```text
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                              NETTRADES LAUNCHER (Electron)                              │
│                          Primary Interface – Steam-like Experience                      │
├─────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                         │
│  ┌─────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────┐   │
│  │    HOME     │  │   CHAT       │  │  MODELS      │  │   NETWORK    │  │   MARKET  │   │
│  │  Dashboard  │  │  AI Chat     │  │  Library     │  │  Nodes/VPN   │  │  GPUs     │   │
│  └─────────────┘  └──────────────┘  └──────────────┘  └──────────────┘  └───────────┘   │
│                                                                                         │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────┐  │
│  │    TRAIN     │  │    AGENTS    │  │   QUEUE      │  │   MONITOR    │  │   SETUP   │  │
│  │  Fine-Tune   │  │    Manage    │  │   Tasks      │  │  Health      │  │  Deploy   │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘  └───────────┘  │
│                                                                                         │
└─────────────────────────────────────────────────────────────────────────────────────────┘
                                          │
                                          ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              BACKEND SERVICES                                          │
├────────────────────────────────────────────────────────────────────────────────────────┤
│                                                                                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐   │
│  │   ODOO      │  │  LANGGRAPH  │  │   DYNAMO    │  │  LLAMA.CPP  │  │  POSTGRES   │   │
│  │  19 CE      │  │  Agents     │  │  NVIDIA     │  │  Fallback   │  │  + pgvector │   │
│  │  Governance │  │  Orchestr.  │  │  Inference  │  │  CPU        │  │  RAG        │   │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘   │
│                                                                                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐   │
│  │  VALKEY     │  │  TRAEFIK    │  │  PROMETHEUS │  │  GRAFANA    │  │  WIREGUARD  │   │
│  │  Cache      │  │  Proxy/SSL  │  │  Metrics    │  │  Dashboards │  │  VPN Mesh   │   │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘   │
│                                                                                        │
└────────────────────────────────────────────────────────────────────────────────────────┘
```


### Hub, Coordinator With User Roles

```text
┌───────────────────────────────────────────────────────────────────┐
│             NETTRADES PLATFORM ECOSYSTEM (nettrades.ai)           │
├───────────────────────────────────────────────────────────────────┤
│                                                                   │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │                         GLOBAL HUB                          │  │
│  │  • Central registry                                         │  │
│  │  • Discovery coordination                                   │  │
│  │  • Marketplace listings                                     │  │
│  └─────────────────────────────────────────────────────────────┘  │
│                                    │                              │
│                                    ▼                              │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │               COMPANIES/ORGANISATIONS COORDINATORS              │  │
│  │                                                             │  │
│  │  • Full NETTRADES stack (Odoo, Dynamo, etc.)                │  │
│  │  • Admin manages with root/sudo                             │  │
│  │  • WireGuard VPN server for secure internal communication   │  │
│  │  • GPU node discovery and management                        │  │
│  │  • User accounts (admin + regular users)                    │  │
│  └─────────────────────────────────────────────────────────────┘  │
│         │                    │                    │               │
│         ▼                    ▼                    ▼               │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐            │
│  │  Admin User │    │  Regular    │    │  GPU Node   │            │
│  │  (Full      │    │  User       │    │  (Headless) │            │
│  │  Access)    │    │  (Browser/  │    │             │            │
│  └─────────────┘    │  Launcher)  │    │             │            │
│                     └─────────────┘    └─────────────┘            │
└───────────────────────────────────────────────────────────────────┘
```



### Scaling Architecture

```mermaid

graph TB
    subgraph Global["Global Edge & DNS"]
        DNS["Global DNS
        ━━━━━━━━━━━━━━━━
        • GeoDNS / Route53
        • Latency-based Routing
        • Health Checks"]
        WAF["Global WAF & DDoS
        ━━━━━━━━━━━━━━━━
        • Rate Limiting
        • Bot Mitigation"]
        CDN["CDN Edge
        ━━━━━━━━━━━━━━━━
        • Static Asset Caching
        • Image Optimization"]
    end

    subgraph Region1["Region 1: Primary"]
        subgraph R1_Edge["Edge Layer"]
            R1_Traefik["Traefik Fleet
            ━━━━━━━━━━━━━━━━
            • 3+ Replicas
            • HPA: CPU > 70%"]
        end
        subgraph R1_App["Application Layer"]
            R1_Odoo["Odoo Fleet
            ━━━━━━━━━━━━━━━━
            • 5+ Replicas
            • HPA: CPU > 65%"]
            R1_LangGraph["LangGraph Fleet
            ━━━━━━━━━━━━━━━━
            • 5+ Replicas
            • HPA: CPU > 60%"]
            R1_Dynamo["NVIDIA Dynamo Fleet
            ━━━━━━━━━━━━━━━━
            • 3+ Replicas
            • GPU: 4x A100 each
            • Model Sharding"]
        end
        subgraph R1_Data["Data Layer"]
            R1_Postgres["PostgreSQL Cluster
            ━━━━━━━━━━━━━━━━
            • Primary + 2 Standbys
            • CloudNativePG"]
            R1_Valkey["Valkey Cluster
            ━━━━━━━━━━━━━━━━
            • 6 Nodes (3+3)
            • Sharded Cache"]
            R1_Longhorn["Longhorn Storage
            ━━━━━━━━━━━━━━━━
            • 5+ Replicas
            • Distributed Block"]
            R1_S3["S3-Compatible Storage
            ━━━━━━━━━━━━━━━━
            • MinIO / AWS S3
            • Multi-region Replication"]
        end
        subgraph R1_ML["ML Pipeline"]
            R1_DataJuicer["Data-Juicer Workers
            ━━━━━━━━━━━━━━━━
            • 3+ Replicas
            • Queue-based"]
            R1_Trainer["Training Cluster
            ━━━━━━━━━━━━━━━━
            • 4x GPU Nodes
            • Multi-GPU Training"]
        end
    end

    subgraph Region2["Region 2: Active-Active"]
        R2_Edge["Edge Layer
        ━━━━━━━━━━━━━━━━
        • Traefik Fleet"]
        R2_App["Application Layer
        ━━━━━━━━━━━━━━━━
        • Odoo: 5+ Replicas
        • LangGraph: 5+ Replicas
        • NVIDIA Dynamo: 3+ Replicas"]
        R2_Data["Data Layer
        ━━━━━━━━━━━━━━━━
        • PostgreSQL (Replica)
        • Valkey Cluster
        • S3 Replication"]
    end

    CDN --> R1_Traefik
    CDN --> R2_Edge
    R1_Traefik --> R1_Odoo
    R1_Traefik --> R1_LangGraph
    R1_Traefik --> R1_Dynamo
    R1_Odoo --> R1_Postgres
    R1_Odoo --> R1_Valkey
    R1_LangGraph --> R1_Postgres
    R1_LangGraph --> R1_Dynamo
    R1_Dynamo --> R1_Longhorn

```

### Scaling Dimensions


| Dimension | Single VM | Small K8s (3-5) | Medium K8s (10-20) | Large K8s (50+) | Global |
|---------|-------------|---------|-------------|---------|-------------|
| Nodes | 1 | 3-5 | 10-20 | 50+ | 150+ |
| GPUs | 1-4 | 4-16 | 16-64 | 64-256 | 256-1000+ |
| Users | 100 | 100-500 | 500-5,000 | 5,000-50,000 | 50,000+ |
| Odoo Replicas | 1 | 3 | 5 | 10 | 15+ |
| LangGraph Replicas | 1 | 3 | 5 | 10 | 15+ |
| GPU Scheduling | None | KAI Scheduler | KAI Scheduler | KAI Scheduler | KAI Scheduler |
| Observability | Prometheus/Grafana | +Grove | +Grove | +Grove | +Grove |
| Availability | 99.0% | 99.5% | 99.9% | 99.95% | 99.99% |



### Self-Improving AI Loop

The platform continuously learns from user interactions and improves its models. This closed-loop system is the engine of NETTRADES’ self-improvement capability.

> **The expert loop is core to NETTRADES** (ADR-039).
> 1. An AI answer can be reviewed by an expert, or the question handed to a
>    human (Ask Someone).
> 2. The experts' corrections and answers become your organisation's own
>    training and evaluation data.
> 3. Your model improves, but only after passing an **evaluation gate**: it
>    must beat the current version on your experts' held-out answers without
>    regressing elsewhere.
>
> Each improvement is a new named model version that can be rolled back.
> Your data trains only your models unless you opt in. The diagram below
> shows the current **Odoo prototype**. The loop is being rebuilt on the
> Coordinator:
> - **M3:** review;
> - **M4:** fine-tuning and the evaluation gate;
> - **M6:** outside experts through the HUB.
>
> See [docs/developer/architecture.md §10a](docs/developer/architecture.md#10a-the-expert-loop-adr-039).

```mermaid

graph TD
    subgraph Monitor["1. MONITOR (nettrades_data_collection)"]
        A1["User Interactions"] --> A2["LangGraph Agents"]
        A2 --> A3["data.episode"]
        A3 --> A4["Quality Score"]
        A3 --> A5["Edge Case Detection"]
    end

    subgraph Analyze["2. ANALYZE (nettrades_trigger)"]
        B1["Trigger Evaluation"] --> B2{"Quality Drop?"}
        B2 -->|Yes| B3["Trigger Fired"]
        B2 -->|No| B4{"Data Volume?"}
        B4 -->|Yes| B3
        B4 -->|No| B5["Wait"]
    end

    subgraph Plan["3. PLAN (nettrades_loop)"]
        C1["Create Training Job"] --> C2["llm_training.dataset"]
        C2 --> C3["llm_training.job"]
        C3 --> C4["NVIDIA Dynamo Training"]
    end

    subgraph Execute["4. EXECUTE (nettrades_loop)"]
        D1["Model Validation"] --> D2["A/B Test"]
        D2 -->|Pass| D3["Deploy Model"]
        D2 -->|Fail| D4["Rollback"]
        D3 --> D5["Update LangGraph Agents"]
        D5 --> D6["Monitor Performance"]
    end

    Monitor --> Analyze --> Plan --> Execute
    Execute -->|"Feedback Loop"| Monitor

```

### LangGraph Agent State Machine (Simplified)

For Agentic AI, NETTRADES uses LangGraph. For regulated fields like Medical or Legal the Agents take extra care. The LangGraph supervisor orchestrates all sub-agents, incorporating bridge routing and self-improvement hooks. 

```mermaid

graph TD
    START([Start]) --> BRIDGE["bridge_route\n━━━━━━━━━━━━━━━━\nChoice of the Engine"]
    BRIDGE -->|"inference track chosen"| CLASSIFY["classify\n━━━━━━━━━━━━━━━━\nIntent Classification"]
    CLASSIFY --> MEDICAL["medical_screening\n━━━━━━━━━━━━━━━━\nClinical/Legal Screening"]
    MEDICAL -->|"screening_done = True"| ROUTE["route\n━━━━━━━━━━━━━━━━\nIntent Router"]
    MEDICAL -->|"screening_done = False:\na question back to the person"| POST
    ROUTE --> POST["post_process\n━━━━━━━━━━━━━━━━\nSelf-Improving Loop"]
    POST --> END([End])

```

### CI/CD Pipeline

The platform uses Forgejo Actions for CI and Argo CD for GitOps deployment on Kubernetes.

```mermaid

flowchart LR
    subgraph Dev["Developer Workstation"]
        Code["Write Code"]
        Commit["git commit & push"]
    end

    subgraph Forgejo["Forgejo (Self-Hosted Git)"]
        Repo["Repository"]
        Actions["Forgejo Actions"]
    end

    subgraph Registry["Container Registry"]
        Images["Stored Images"]
    end

    subgraph GitOps["GitOps (Argo CD)"]
        Manifests["K8s Manifests"]
        ArgoCD["Argo CD"]
    end

    subgraph K8s["Kubernetes Cluster"]
        Pods["Running Pods"]
    end

    Code --> Commit
    Commit -->|"git push"| Repo
    Repo -->|"Triggers"| Actions
    Actions -->|"Build & Push"| Registry
    Repo -->|"Stores"| Manifests
    ArgoCD -->|"Pulls"| Manifests
    ArgoCD -->|"Pulls"| Registry
    ArgoCD -->|"Deploys"| Pods

```

## User Workflow: NETTRADES Platform




### 1. Detailed Ask Someone Workflow

```mermaid
graph TD
    START([User Requests Help]) --> A[Ask Someone Module]

    A --> B[Select Professional Field]
    B --> C[Describe Question / Problem]
    C --> D[Set Budget / Timeframe]

    D --> E[Search Experts]
    E --> F{Expert Available?}

    F -->|Yes| G[Display Expert Profiles]
    F -->|No| H[Route to Hub]
    H --> I[Search Global Experts]
    I --> G

    G --> J[User Selects Expert]
    J --> K[Create Escrow Hold]
    K --> L[Payment Processing]
    L --> M[Payment Confirmed]

    M --> N[Start Consultation Session]
    N --> O[Chat / Video / Document Sharing]
    O --> P[Expert Provides Answer]

    P --> Q{User Satisfied?}
    Q -->|Yes| R[Release Payment to Expert]
    Q -->|No| S[Dispute Resolution]

    R --> T[Session Complete]
    T --> U[User Rates Expert]
    U --> V[Expert Reputation Updated]
    V --> W[Good Answer Vote?]

    W -->|Yes| X[Vote Recorded in nettrades_good_answer]
    W -->|No| Y[Session Ends]

    X --> Z[Reputation Decay Applied]
    Z --> AA[Karma Updated]
    AA --> AB{Qualification Threshold?}
    AB -->|Yes| AC[User Qualified as Expert]
    AB -->|No| AD[Continue]

    S --> AE[Admin Review]
    AE --> AF{Resolved?}
    AF -->|Yes| AG[Payment Released/Refunded]
    AF -->|No| AH[Escalated]

    AC --> AI[Expert Marketplace Expanded]

```

### 2. Good Answer Voting Workflow

```mermaid
graph TD
    START([User Receives Answer]) --> A[Review Answer Quality]

    A --> B{Good Answer?}
    B -->|Yes| C[Click Good Answer Button]
    B -->|No| D[Skip / Report]

    C --> E[Vote Recorded]
    E --> F[Answer Score Updated]
    F --> G[Answerer Karma Increased]

    G --> H{Threshold Met?}
    H -->|Yes| I[Answerer Qualified]
    H -->|No| J[Continue]

    I --> K[Autonomous Administration Check]
    K --> L[Reputation Decay Applied]
    L --> M[Vote Processed for AI Training]

    M --> N[data.episode Created]
    N --> O[data.annotation Created]
    O --> P[Quality Score Calculated]

    P --> Q{Score > Threshold?}
    Q -->|Yes| R[Episode Marked as Qualified]
    Q -->|No| S[Episode Rejected]

    R --> T[Dataset Prepared]
    T --> U[Fine-Tuning Pipeline Triggered]
    U --> V[Unsloth/Axolotl Training]
    V --> W[Model Improved]

    W --> X[Deploy to LangGraph Agents]
    X --> Y[Self-Improving Loop Continues]

    Y --> Z[Monitor Performance]
    Z --> AA[Edge Case Detection]
    AA --> AB[New Triggers Identified]
    AB --> AC[New Cycle]
```

### 3. Distributed GPU Functionality Workflow

```mermaid
graph TD
    START([GPU Request]) --> A{Request Type?}

    A -->|Inference| B[NVIDIA Dynamo Inference Request]
    A -->|Training| C[Fine-Tuning Job]
    A -->|GPU Sharing| D[GPU Marketplace]

    B --> E{Local GPU Available?}
    C --> E

    E -->|Yes| F[Process Locally]
    E -->|No| G[Check GPU Overflow]
    G --> H{Overflow Enabled?}

    H -->|Yes| I[Route to Hub]
    H -->|No| J[Queue Request]
    I --> K[Global GPU Marketplace]

    K --> L[Allocate GPU Resources]
    L --> M[Run Inference/Training]
    M --> N[Return Results]

    D --> O[User Shares GPU]
    O --> P[GPU Registered]
    P --> Q[GPU Health Watchdog]
    Q --> R[GPU Available for Others]

    R --> S[User Earns Tokens]
    S --> T[Token Balance Updated]
    T --> U[Spend Tokens on Inference/Training]

    F --> V[GPU Utilisation Updated]
    V --> W[Autonomous Administration]
    W --> X[Utilisation Alerts]
    X --> Y[Scaling Recommendations]

    Y --> Z[GPU Cluster Management]
    Z --> AA[Add/Remove Nodes]
    AA --> AB[Cluster Scaled]
```

### 4. Self-Improving Loop with GPU Integration

```mermaid
graph TD
    subgraph Monitor["1. MONITOR (nettrades_data_collection)"]
        A1["User Interactions"] --> A2["Good Answer Votes"]
        A1 --> A3["Ask Someone Sessions"]
        A1 --> A4["LangGraph Agent Interactions"]
        A2 --> A5["data.episode"]
        A3 --> A5
        A4 --> A5
        A5 --> A6["Quality Score"]
        A5 --> A7["Edge Case Detection"]
    end

    subgraph Analyze["2. ANALYZE (nettrades_trigger)"]
        B1["Trigger Evaluation"] --> B2{"Quality Drop?"}
        B2 -->|Yes| B3["Trigger Fired"]
        B2 -->|No| B4{"Data Volume?"}
        B4 -->|Yes| B3
        B4 -->|No| B5["Wait"]
        B3 --> B6["Create Training Job"]
    end

    subgraph Plan["3. PLAN (nettrades_loop)"]
        C1["llm_training.dataset"] --> C2["llm_training.job"]
        C2 --> C3{"Local GPU Available?"}
        C3 -->|Yes| C4["Local NVIDIA Dynamo Training"]
        C3 -->|No| C5["Route to Hub"]
        C5 --> C6["Global GPU Marketplace"]
        C6 --> C7["Distributed Training"]
        C4 --> C8["Unsloth/Axolotl"]
        C7 --> C8
        C8 --> C9["Model Fine-Tuned"]
    end

    subgraph Execute["4. EXECUTE (nettrades_loop)"]
        D1["Model Validation"] --> D2["A/B Test"]
        D2 -->|Pass| D3["Deploy Model"]
        D2 -->|Fail| D4["Rollback"]
        D3 --> D5["Update LangGraph Agents"]
        D5 --> D6["Monitor Performance"]
        D6 --> D7["GPU Utilisation"]
        D7 --> D8["Autonomous Scaling"]
    end

    Monitor --> Analyze --> Plan --> Execute
    Execute -->|"Feedback Loop"| Monitor
```

### 5. Complete System Workflow with All Components

```mermaid
graph TB
    subgraph UserLayer["User Layer"]
        U1["Company / Employer"]
        U3["Expert / Professional"]
        U5["System Administrator"]
    end

    subgraph FrontendLayer["Frontend Layer"]
        F1["Odoo CE Admin / Portal"]
        F2["NETTRADES Launcher"]
        F3["AI Chatbot UI"]
        F4["VS Code Extension"]
        F5["REST API / GraphQL"]
    end

    subgraph OrchestrationLayer["Orchestration Layer (LangGraph)"]
        O1["Supervisor Agent"]
        O5["GPU Management Agent"]
        O6["Vision Agent"]
        O7["Action Agent"]
        O8["MCP-Odoo Bridge"]
    end

    subgraph BridgeLayer["Bridge Layer"]
        Connector["connector-gateway (retired nettrades_bridge)"]
        B2["Local Brain Routing"]
        B3["Remote Brain Routing"]
        B4["GPU Overflow Detection"]
    end

    subgraph CoreModules["Core Odoo Modules"]
        C1["nettrades_core"]
        C2["nettrades_good_answer"]
        C3["nettrades_ask_someone"]
        C4["nettrades_gpu_admin"]
        C5["nettrades_NVIDIA Dynamo_adapter"]
        C6["nettrades_queue"]
        C7["nettrades_notifications"]
        C10["nettrades_chatbot"]
    end

    subgraph SelfImprovingModules["Self-Improving Modules"]
        S1["nettrades_data_collection"]
        S2["nettrades_trigger"]
        S3["nettrades_loop"]
        S4["nettrades_self_improving_config"]
    end

    subgraph TrainingLayer["Training & Inference Layer"]
        T1["NVIDIA Dynamo"]
        T2["GPU Workers (vLLM)"]
        T3["GPU Workers (llama.cpp)"]
        T4["Unsloth / Axolotl"]
        T5["llm_training"]
        T6["External LLM APIs"]
    end

    subgraph DataLayer["Data Layer"]
        D1["PostgreSQL + pgvector"]
        D2["Valkey 8"]
        D3["MinIO / S3"]
    end

    subgraph Infrastructure["Infrastructure Layer"]
        I1["Kubernetes (Talos Linux)"]
        I2["Cilium CNI"]
        I3["Longhorn Storage"]
        I4["MetalLB"]
        I5["cert-manager"]
        I6["CloudNativePG"]
        I7["NVIDIA GPU Operator"]
        I8["KubeRay"]
    end

    subgraph GitOpsLayer["GitOps Layer"]
        G1["Forgejo"]
        G2["Argo CD"]
    end

    subgraph MonitoringLayer["Monitoring Layer"]
        M1["Prometheus"]
        M2["Grafana"]
    end

    UserLayer --> FrontendLayer
    FrontendLayer --> OrchestrationLayer
    OrchestrationLayer --> BridgeLayer
    BridgeLayer --> CoreModules
    OrchestrationLayer --> SelfImprovingModules
    SelfImprovingModules --> TrainingLayer
    TrainingLayer --> CoreModules
    CoreModules --> DataLayer
    Infrastructure --> CoreModules
    Infrastructure --> DataLayer
    GitOpsLayer --> Infrastructure
    MonitoringLayer --> Infrastructure
    MonitoringLayer --> TrainingLayer
```

### 6. Key Workflow Sequences
#### 6.1 Ask Someone Flow

```mermaid
sequenceDiagram
    participant User
    participant Portal as Odoo Portal
    participant Ask as nettrades_ask_someone
    participant Connector as connector-gateway
    participant Expert
    participant Payment
    participant NVIDIA Dynamo

    User->>Portal: Request help
    Portal->>Ask: Create consultation request
    Ask->>Bridge: Route request
    Bridge->>Expert: Search local experts
    alt Expert Found
        Expert-->>Bridge: Available
        Bridge-->>Ask: Expert found
    else No Expert
        Bridge->>Hub: Search global experts
        Hub-->>Bridge: Expert found
        Bridge-->>Ask: Expert found
    end
    Ask->>Payment: Create escrow hold
    Payment-->>Ask: Hold confirmed
    Ask->>Expert: Notify assignment
    Expert-->>User: Start session
    User-->>Expert: Provide details
    Expert-->>User: Provide answer
    User->>Ask: Rate answer
    Ask->>Payment: Release payment
    Ask->>NVIDIA Dynamo: Record for training
```


#### 6.2 GPU Sharing & Inference Flow

```mermaid
sequenceDiagram
    participant User
    participant Portal as Odoo Portal
    participant GPU as nettrades_gpu_admin
    participant Adapter as nettrades_gpustack_adapter
    participant Connector as connector-gateway
    participant NVIDIA Dynamo
    participant Token

    User->>Portal: Share GPU
    Portal->>GPU: Register GPU
    GPU->>Adapter: Sync with NVIDIA Dynamo
    Adapter->>NVIDIA Dynamo: Register node
    NVIDIA Dynamo-->>Adapter: Node registered
    Adapter-->>GPU: Node confirmed
    GPU->>Token: Earn tokens
    Token-->>User: Tokens added

    User->>Portal: Request inference
    Portal->>Bridge: Route request
    Bridge->>GPU: Check local capacity
    alt Local Capacity Available
        GPU->>Adapter: Run inference
        Adapter->>NVIDIA Dynamo: Execute
        NVIDIA Dynamo-->>Adapter: Result
    else No Capacity
        Bridge->>NVIDIA Dynamo: Route to hub
        NVIDIA Dynamo-->>Bridge: Result
    end
    Bridge-->>User: Return result
```

#### 6.3 Good Answer Flow

```mermaid
sequenceDiagram
    participant User
    participant Portal
    participant Vote
    participant Core
    participant Data
    participant Trigger
    participant Trainer
    participant GPU

    User->>Portal: Views answer
    Portal->>User: Displays answer
    User->>Portal: Clicks "Good Answer"
    Portal->>Vote: Submit vote
    Vote->>Vote: Validate & record
    Vote->>Core: Update Karma
    Core-->>Vote: Karma updated
    Vote->>Data: Create episode
    Data->>Data: Calculate quality
    Data->>Trigger: Check triggers
    Trigger->>Trigger: Evaluate quality
    Trigger->>Data: Mark episode
    Trigger->>Trainer: Start improvement
    Trainer->>GPU: Submit training
    GPU-->>Trainer: Training done
    Trainer->>Portal: Deploy new model
```

```mermaid

graph TB
    START([User views answer]) --> A[Portal displays answer]
    A --> B[User clicks Good Answer button]
    B --> C[Portal submits vote]

    C --> D[Vote Module validates user]
    D --> E[Vote Module checks for duplicates]
    E --> F[Vote Module records vote]

    F --> G[Update Karma in Core Module]
    G --> H[Core Module recalculates reputation]
    H --> I[Karma updated]

    I --> J[Create data.episode in Data Module]
    J --> K[Data Module calculates quality_score]

    K --> L[Trigger Module checks triggers]
    L --> M{Trigger Module evaluates quality}

    M -->|Quality Good| N[Mark episode as qualified]
    M -->|Quality Poor| O[Mark episode as rejected]

    N --> P[Trigger Module starts self-improvement loop]
    P --> Q[Loop Module prepares training dataset]
    Q --> R[Loop Module submits fine-tuning job]

    R --> S[NVIDIA Dynamo allocates GPU resources]
    S --> T[NVIDIA Dynamo runs Unsloth/Axolotl training]
    T --> U[NVIDIA Dynamo validates model]

    U --> V[Loop Module A/B tests new model]
    V --> W{Model improved?}

    W -->|Yes| X[Loop Module deploys improved model]
    W -->|No| Y[Loop Module rolls back]

    X --> Z[Portal displays improved responses]
    O --> END1([End - Rejected])
    Y --> END2([End - Rollback])

    style START fill:#4CAF50,color:white
    style END1 fill:#f44336,color:white
    style END2 fill:#ff9800,color:black
    style M fill:#2196F3,color:white
    style W fill:#2196F3,color:white

```

## 7. File Locations Summary

| Component | File Path |
|---------|-------------|
| Supervisor Agent | src/core/supervisor.py |
| Self-Improving Integration | src/core/self_improving_integration.py |
| Recruitment Agent | src/core/agents/recruitment_agent.py |
| Freelance Agent | src/core/agents/freelance_agent.py |
| Lead Gen Agent | src/core/agents/lead_gen_agent.py |
| GPU Management Agent | src/core/agents/gpu_management_agent.py |
| Vision Agent | src/core/agents/vision_agent.py |
| Action Agent | src/core/agents/action_agent.py |
| Ask Someone | odoo-modules/nettrades_ask_someone/models/ |
| Good Answer | odoo-modules/nettrades_good_answer/models/ |
| GPU Admin | odoo-modules/nettrades_gpu_admin/models/ |
| NVIDIA Dynamo Adapter | odoo-modules/nettrades_NVIDIA Dynamo_adapter/models/ |
| Data Collection | odoo-modules/nettrades_data_collection/models/ |
| Trigger | odoo-modules/nettrades_trigger/models/ |
| Loop | odoo-modules/nettrades_loop/models/ |
| Self-Improving Config | odoo-modules/nettrades_self_improving_config/models/ |
| Retired bridge | odoo-modules/nettrades_bridge/models/ (retired — not current) |

## 8. Summary of Workflows

| Workflow | Key Modules  | Key Features |
|---------|----------|-------------|
| `Ask Someone` | `nettrades_ask_someone, Stripe` | Expert consultation, escrow payments, reputation |
| `Good Answer Voting` | `nettrades_good_answer, nettrades_core, nettrades_data_collection` | User feedback, karma, qualification |
| `GPU Sharing` | `nettrades_gpu_admin, nettrades_gpustack_adapter, NVIDIA Dynamo` | GPU marketplace, token economy |
| `Self-Improving Loop` | `nettrades_data_collection, nettrades_trigger, nettrades_loop` | Continuous learning, fine-tuning, deployment |
| `Agent Routing` | `connector-gateway (odoo-proxy + MCP), LangGraph Agents` | Odoo / external-system routing; Coordinator-owned failover |





#### Step-by-Step flow

| Step | From | To | Description |
|---------|--------|---------|-------------|
| 1 | User | Traefik | User request enters via browser, mobile, chat, VS Code, or API. |
| 2 | Traefik | Coordinator (LangGraph / FastAPI) | Traefik routes requests to the Coordinator with SSL termination. If Odoo is deployed as an optional connector, it is reached via `odoo-proxy`, not directly. |
| 3 | Odoo | Custom Odoo Modules | Odoo processes business logic via custom modules. |
| 4 | Odoo | OCA queue_job | Long-running tasks are queued. |
| 5 | Odoo | OCA payment_stripe | Payment processing for expert consultations. |
| 6 | Odoo | MCP-Odoo Bridge | Odoo communicates with LangGraph via the bridge. |
| 7 | MCP-Odoo Bridge | Supervisor Agent | The bridge forwards to the supervisor for intent classification. |
| 8 | Supervisor | Sub-Agents | Supervisor routes to specialised sub-agents (Recruitment, Freelance, GPU Management, Vision, Action). |
| 9 | Sub-Agents | Coordinator routing | Sub-agents use Coordinator routing for local vs remote. |
| 10 | Coordinator | Local Brain | If local processing is chosen, the request is processed by local LangGraph agents. |
| 11 | Coordinator | Remote Brain | If remote processing is chosen, the request is forwarded to NETTRADES.AI. |
| 12 | Coordinator | NVIDIA Dynamo | If local GPU capacity is exceeded, requests overflow to NVIDIA Dynamo. |
| 13 | Odoo | nettrades_data_collection | All interactions are recorded as data episodes. |
| 14 | data_collection | nettrades_trigger | Trigger module evaluates quality scores and data volume. |
| 15 | nettrades_trigger | nettrades_loop | If triggers fire, the loop initiates self-improvement. |
| 16 | nettrades_loop | llm_training | Training jobs are prepared and submitted. |
| 17 | llm_training | NVIDIA Dynamo | Training jobs are executed on NVIDIA Dynamo. |
| 18 | NVIDIA Dynamo | GPU Workers (vLLM) | Inference workloads run on vLLM. |
| 19 | NVIDIA Dynamo | Fine-Tune (Unsloth/Axolotl) | Fine-tuning runs on Unsloth/Axolotl. |
| 20 | NVIDIA Dynamo | External LLM APIs | Optionally route to external providers. |
| 21 | Odoo | PostgreSQL + pgvector | All transaction data and embeddings are persisted. |
| 22 | Odoo | Valkey 8 | Session caching and rate limiting. |
| 23 | Odoo | MinIO / S3 | File attachments and model artifacts are stored. |
| 24 | NVIDIA Dynamo | PostgreSQL + pgvector | Embeddings and training metadata are stored. |
| 25 | Kubernetes | All Services | All services run as Kubernetes pods. |
| 26 | Cilium | Kubernetes | Cilium provides eBPF networking. |
| 27 | Longhorn | PostgreSQL | Longhorn provides persistent block storage. |
| 28 | MetalLB | Traefik | MetalLB provides load balancing for Traefik. |
| 29 | cert-manager | Traefik | Automates TLS certificate provisioning. |
| 30 | CloudNativePG | PostgreSQL | Manages PostgreSQL clustering and failover. |
| 31 | NVIDIA GPU Operator | NVIDIA Dynamo | Provisions and manages GPU resources. |
| 32 | KubeRay | NVIDIA Dynamo | Enables distributed training via Ray. |
| 33 | Forgejo | Argo CD | Git repository triggers Argo CD for GitOps. |
| 34 | Argo CD | Kubernetes | Argo CD syncs manifests and applies changes. |
| 35 | Prometheus | Odoo, NVIDIA Dynamo, PostgreSQL | Scrapes metrics from all services. |
| 36 | Grafana | Prometheus | Visualises metrics on dashboards. |
| 37 | WireGuard | Kubernetes | Provides secure VPN access. |
| 38 | gVisor | Containers | Sandboxes containers for enhanced security. |



#### Summary of Flow Paths


| Path | Steps | Description |
|---------|-------------|-------------|
|` User → Local Processing` |	1-3, 6-10 |	User request → Odoo → LangGraph → Local Brain |
|` User → Remote Processing` |	1-3, 6-9, 11 |	User request → Odoo → LangGraph → Remote Brain |
|` Self-Improving Loop` | 13-17, 19 |	User interaction → data_episode → trigger → loop → fine-tuning |
|` GPU Inference` | 12, 18, 20 |	Bridge → NVIDIA Dynamo → vLLM / External APIs |
|` Data Persistence` | 21-24 |	Odoo → PostgreSQL, Valkey, MinIO; NVIDIA Dynamo → PostgreSQL |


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



Uses NVIDIA Dynamo with VLLM and Llama.cpp backend and Llama.cpp as failover

<img src="docs/screenshots/llamacpp.jpg" alt="NETTRADES Launcher" width="100%">



Also deploys Prometheus

<img src="docs/screenshots/grafana.jpg" alt="NETTRADES Launcher" width="100%">



And deploys Grafana for monitoring

<img src="docs/screenshots/prometheus.jpg" alt="NETTRADES Launcher" width="100%">





---
© 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. THE FUTURE OF WORK® is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
