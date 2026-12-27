# LangGraph Supervisor State Machine (Detailed)
This document provides a comprehensive overview of the NETTRADES.AI platform architecture.

---

## LangGraph Supervisor State Machine (Detailed)

```mermaid
stateDiagram-v2
    [*] --> bridge_route
    bridge_route --> classify: inference track chosen
    bridge_route --> [*]: its RPC cluster is away, try again later
    classify --> medical_screening: intent=medical/legal
    classify --> route: else
    
    state medical_screening {
        [*] --> CheckSufficiency
        CheckSufficiency --> AskFollowUp: insufficient context
        CheckSufficiency --> ScreeningDone: sufficient
        CheckSufficiency --> NotAnswered: the check could not be made
    }
    
    medical_screening --> [*]: the question back, or that the check could not be made
    medical_screening --> route: screening_done
    route --> recruitment_agent: recruit
    route --> freelance_agent: freelance
    route --> lead_gen_agent: lead
    route --> gpu_management_agent: gpu
    route --> vision_agent: vision
    route --> action_agent: action
    route --> general_inference: general

```
