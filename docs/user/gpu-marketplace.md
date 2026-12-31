
# GPU Marketplace

This guide covers how to share idle GPUs and rent GPU capacity on NETTRADES.AI.

---

> **Availability.** The GPU marketplace isn't open yet. This page describes an
> earlier prototype, which no longer runs. The marketplace is planned for the HUB (ADR-037,
> milestone M6 of the [roadmap](../developer/STRATEGIC-ROADMAP.md)), with
> stricter rules about who may use which computer:
> [Selling spare capacity](../developer/marketplace-selling-capacity.md).

## Overview

The **Distributed GPU Marketplace** connects GPU providers with users who need GPU capacity for inference and fine-tuning.

| User Type | What You Can Do |
|-----------|-----------------|
| **GPU Provider** | Share idle GPUs, earn tokens |
| **GPU Consumer** | Rent GPU capacity for inference or fine-tuning |

---

## Distributed GPU Network Architecture

```mermaid
graph TB
    subgraph Central["NETTRADES Central Infrastructure"]
        OdooCentral["Odoo 19 CE + GPU Admin Panel"]
        LangGraphCentral["LangGraph Supervisor (Provider Router)"]
        DynamoCentral["Dynamo Server (v2.1.2)"]
        WGCtrl["WireGuard Peer Manager (wgctrl-go)"]
    end

    subgraph CompanyA["Company A – Trusted Mode"]
        WGMeshA["WireGuard Full Mesh<br>10.100.1.0/24"]
        DynamoCompanyA["Dynamo Server (Company)"]
        NodeA1["GPU Node 1<br>(Internal Pool)"]
        NodeA2["GPU Node 2<br>(Public Pool)"]
    end

    subgraph Freelancers["Freelancers – Untrusted Mode"]
        WGSpoke["WireGuard Hub-Spoke<br>(Controller only)"]
        NodeF1["GPU Node<br>(gVisor Container)"]
        NodeF2["GPU Node<br>(gVisor Container)"]
    end

    OdooCentral --> DynamoCentral
    LangGraphCentral --> DynamoCentral
    DynamoCentral --> NodeF1 & NodeF2 & DynamoCompanyA
    NodeF1 & NodeF2 --> WGCtrl
    NodeA1 & NodeA2 --> DynamoCompanyA

```

---

## Sharing a GPU

If you have idle GPU capacity:

1. Go to **GPU Manager** → **Share GPU**.
2. Download the GPU agent installer.
3. Run the installer on your GPU machine.
4. The agent auto-detects your GPU and registers it with the network.
5. Set your sharing schedule, for example, only at night.
6. Start earning tokens!

> **Tip:** You can continue using your GPU while sharing; the agent runs in the
> background.

## Renting GPU capacity

If you need GPU power for inference or fine-tuning:

1. Go to **GPU Manager** → **Rent GPU**.
2. Choose your requirements:
   - GPU type (NVIDIA, AMD, etc.)
   - Memory required
   - Duration
3. The AI finds the best available GPU in the network.
4. Pay with tokens or with your credit card.
5. Your job runs on the distributed network.
