# -*- coding: utf-8 -*-
# FILE: src/core/routes/routing.py
"""The AI Router's settings and its view of the engines (#435, ADR-045
decision 9). How requests are routed is described in placement.py, the
settings in router_policy.py.

  GET  /router-policy             the policy, who changed it last, and the
                                  models of the automatic choice that nothing
                                  serves now (readers)
  PUT  /router-policy             change it; every setting is needed (admin)
  GET  /inference/engines         the NODEs and the registered engines with
                                  their state and what was measured (readers)
  POST /inference/route-preview   what would happen to a sample request: the
                                  engines in the order they would be tried,
                                  those left out, and why (readers). Nothing
                                  is sent to an engine.

Readers are the admin, operator and auditor roles. The service key also
works; an application key never does, so an ordinary caller learns neither
the engines' names nor how they are chosen. The measurements are those of the
process that answers; each replica measures for itself.
"""

import dataclasses
import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

import operational_mode
import placement
import router_policy
from identity import access as identity_access

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ai-router"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


def _pool(request: Request):
    """The nettrades_infra pool, or 503 while the database is not up."""
    pools = getattr(request.app.state, "db", None)
    pool = pools.infra if pools is not None else None
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="nettrades_infra is not available yet",
        )
    return pool


# -----------------------------------------------------------------------------
# The policy
# -----------------------------------------------------------------------------
class _AutoModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: str
    images: bool
    tools: bool
    context_tokens: Optional[int]


class _RouterPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    failover: bool
    max_attempts: int = Field(
        ge=router_policy.ATTEMPTS_MIN, le=router_policy.ATTEMPTS_MAX
    )
    wait_target_ms: int = Field(
        ge=router_policy.WAIT_MIN_MS, le=router_policy.WAIT_MAX_MS
    )
    first_token_limit_seconds: int = Field(
        ge=router_policy.FIRST_TOKEN_MIN_S, le=router_policy.FIRST_TOKEN_MAX_S
    )
    auto_models: list[_AutoModel] = Field(max_length=router_policy.AUTO_MODELS_MAX)


def _policy_body(row: dict) -> dict:
    served = placement.served_models()
    at = row.get("changed_at")
    return {
        **{k: row[k] for k in router_policy.DEFAULTS},
        "not_served_now": [
            e["model"] for e in row["auto_models"] if e["model"] not in served
        ],
        "changed_by": row.get("changed_by", ""),
        "changed_at": at.isoformat() if at else None,
    }


@router.get("/router-policy", dependencies=[Depends(_reader)])
async def get_router_policy(request: Request):
    """How requests are routed."""
    pool = _pool(request)
    try:
        return _policy_body(await router_policy.read(pool))
    except Exception as e:
        logger.error("routing policy unreadable: %s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "the routing policy can't be read"},
        ) from None


@router.put("/router-policy")
async def put_router_policy(
    req: _RouterPolicy,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Change how requests are routed. It applies at once here, and within
    seconds at the other replicas."""
    pool = _pool(request)
    try:
        row = await router_policy.set_policy(
            pool, req.model_dump(), changed_by=caller.changed_by
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": str(e)},
        ) from None
    except Exception as e:
        logger.error("routing policy not saved: %s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "the routing policy change was not saved"},
        ) from None
    return _policy_body(row)


# -----------------------------------------------------------------------------
# The engines
# -----------------------------------------------------------------------------
@router.get("/inference/engines", dependencies=[Depends(_reader)])
async def get_engines():
    """The NODEs and the registered engines: state, load and measurements."""
    stats, now = placement.stats(), placement.situation()
    models = now.local_models or ({now.local_default} if now.local_default else None)
    engines = [
        {
            "engine": placement.NODES,
            "kind": "local",
            "models": sorted(models) if models else None,
            "usable": now.local_refusal is None,
            "why_not": now.local_refusal,
            "queue": {"in_flight": now.queue.in_flight, "target": now.queue.target},
            **_measured(stats.describe(placement.NODES)),
        }
    ]
    for p in now.registry.providers:
        why = None
        if not now.registry.known():
            why = "the provider registry is not available"
        elif not p["enabled"]:
            why = "it is disabled"
        elif p["status"] != "ok":
            why = "it failed its last test"
        engines.append(
            {
                "engine": p["name"],
                "kind": p["kind"],
                "models": [m["name"] for m in p["models"]],
                "usable": why is None,
                "why_not": why,
                "data_class_ceiling": p["data_class_ceiling"],
                "jurisdiction": p["jurisdiction"],
                **_measured(stats.describe(p["name"])),
            }
        )
    return {"engines": engines}


def _measured(described: dict) -> dict:
    """The measurements, with their list under a name of its own: "models"
    is what the engine serves."""
    return {
        "in_flight": described["in_flight"],
        "resting_seconds": described["resting_seconds"],
        "measured": described["models"],
    }


# -----------------------------------------------------------------------------
# What would happen
# -----------------------------------------------------------------------------
class _Sample(BaseModel):
    """A sample request, without its content."""

    model_config = ConfigDict(extra="forbid", strict=True)
    model: Optional[str] = Field(default=None, max_length=200)
    data_class: Optional[str] = Field(default=None, max_length=100)
    prompt_tokens: int = Field(default=0, ge=0, le=100_000_000)
    answer_tokens: int = Field(default=0, ge=0, le=100_000_000)
    images: bool = False
    tools: bool = False
    # Another operational mode than the one in force, to see its effect.
    mode: Optional[Literal["sovereign", "hybrid", "cloud"]] = None


def _excluded(found) -> list[dict]:
    return [dataclasses.asdict(e) for e in found]


@router.post("/inference/route-preview", dependencies=[Depends(_reader)])
async def preview_route(sample: _Sample):
    """Which engine would serve such a request now, and why not the others."""
    now = placement.situation()
    if sample.mode is not None and sample.mode != now.mode:
        now = dataclasses.replace(
            now,
            mode=sample.mode,
            local_refusal=placement.refusal(sample.mode, placement.local_endpoint()[0]),
        )
    data_class = placement.normalise_data_class(sample.data_class)
    out = {
        "mode": now.mode,
        "mode_name": operational_mode.DISPLAY[now.mode],
        "data_class": data_class,
        "order": [],
        "excluded": [],
        "refusal": None,
    }
    try:
        decided = placement.plan(
            model=sample.model,
            data_class=data_class,
            now=now,
            needs=placement.Needs(
                prompt_tokens=sample.prompt_tokens,
                answer_tokens=sample.answer_tokens,
                images=sample.images,
                tools=sample.tools,
            ),
        )
    except placement.NoPlacement as e:
        return {**out, "refusal": e.message, "excluded": _excluded(e.excluded)}
    tried = len(decided.tries(now.policy))
    out["order"] = [
        {
            "engine": p.engine,
            "model": p.model,
            "state": p.state,
            "reason": p.reason,
            "first_token_ms": p.first_token_ms,
            "answer_ms": p.answer_ms,
            "tried": n < tried,
        }
        for n, p in enumerate(decided.placements)
    ]
    out["excluded"] = _excluded(decided.excluded)
    return out
