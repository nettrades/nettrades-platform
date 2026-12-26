
# Job Matching & Freelancing

This guide covers how companies and freelancers use NETTRADES.AI to find and match talent.

---

> **Availability.** Job matching isn't there yet. This page describes an
> earlier prototype inside Odoo, which no longer runs. What there is today: the
> AI compares the applicants in the business system of your organisation
> ([Connect your ERP or CRM](business-systems.md)).

## Overview

NETTRADES.AI combines the functionalities of **LinkedIn**, **Fiverr**, **Upwork**, and **Freelancer**, with AI-powered matching.

| Role | What You Can Do |
|------|-----------------|
| **Company** | Post jobs, find candidates, manage hiring pipelines |
| **Freelancer** | Find projects, submit proposals, manage milestones |
| **Job Seeker** | Find jobs, apply with one click, track applications |

---

## User Journey: CV Submission to Candidate Notification

This diagram shows the complete flow from a candidate submitting a CV to the employer receiving a notification.

```mermaid
sequenceDiagram
    participant User
    participant Forgejo as Forgejo Git
    participant LangGraph as LangGraph Agent
    participant NVIDIAdynamo as NVIDIAdynamo LLM
    participant Odoo as Odoo CRM/ERP
    participant PG as PostgreSQL + pgvector

    User->>NVIDIAdynamo: Submits CV via web form
    LangGraph->>NVIDIAdynamo: Sends CV + Job Desc for analysis
    NVIDIAdynamo-->>LangGraph: Returns match score + reasoning
    LangGraph->>PG: Stores/Queries embeddings via pgvector
    LangGraph->>Odoo: Creates CRM lead for top matches
    Odoo-->>LangGraph: Confirms update
    LangGraph-->>User: Sends email/SMS notification
```
