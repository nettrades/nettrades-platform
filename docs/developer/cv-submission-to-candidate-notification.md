# CV Submission to Candidate Notification

> **Status (ADR-043).** This diagram shows an earlier design, with Odoo in the middle. The
> platform's core is leaving Odoo: the Coordinator keeps its own data, and Odoo
> becomes one of the business systems it can connect to. The current design is
> in [Architecture](architecture.md); the steps are in the
> [Odoo exit plan](odoo-exit-plan.md).

This document provides a comprehensive overview of the NETTRADES.AI platform architecture.

---

## CV Submission to Candidate Notification

```mermaid
sequenceDiagram
    participant User
    participant Forgejo as Forgejo Git
    participant LangGraph as LangGraph Agent
    participant Dynamo as Dynamo LLM
    participant Odoo as Odoo CRM/ERP
    participant PG as PostgreSQL + pgvector

    User->>LangGraph: Submits CV via web form
    LangGraph->>Dynamo: Sends CV + Job Desc for analysis
    Dynamo-->>LangGraph: Returns match score + reasoning
    LangGraph->>PG: Stores/Queries embeddings via pgvector
    LangGraph->>Odoo: Creates CRM lead for top matches
    Odoo-->>LangGraph: Confirms update
    LangGraph-->>User: Sends email/SMS notification

```
