# -*- coding: utf-8 -*-
# FILE: src/core/routes/routing.py
"""The AI Router's settings and its view of the engines (#435, ADR-045
decision 9). How requests are routed is described in placement.py, the
settings in router_policy.py.

  GET  /router-policy             the policy, who changed it last, and the
                                  models of the automatic choice that nothing
                                  serves now (readers)
  PUT  /router-policy             change it; every setting is needed (admin)
  GET  /inference/engines         the NODEs, the RPC cluster that is started,
                                  the computers that answer and the registered engines, with their state
                                  and what was measured; and what each kind
                                  of engine can do with models (readers)
  POST /inference/route-preview   what would happen to a sample request: the
                                  model that would answer, the engines in the
                                  order they would be tried, those left out,
                                  and why; also under a rule for the models
                                  that is not saved yet (readers). Nothing is
                                  sent to an engine.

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

import engine_kinds
import inference_providers
import model_rules
import node_work
import operational_mode
import placement
import router_policy
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ai-router"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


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


async def _policy_body(pool, row: dict) -> dict:
    served = placement.served_models()
    at = row.get("changed_at")
    by = row.get("changed_by", "")
    return {
        **{k: row[k] for k in router_policy.DEFAULTS},
        "not_served_now": [
            e["model"] for e in row["auto_models"] if e["model"] not in served
        ],
        "changed_by": by,
        "changed_by_name": (await tenancy.names_of(pool, [by]))[by],
        "changed_at": at.isoformat() if at else None,
    }


@router.get("/router-policy", dependencies=[Depends(_reader)])
async def get_router_policy(request: Request):
    """How requests are routed."""
    pool = infra_pool(request)
    try:
        row = await router_policy.read(pool)
    except Exception as e:
        logger.error("routing policy unreadable: %s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "the routing policy can't be read"},
        ) from None
    return await _policy_body(pool, row)


@router.put("/router-policy")
async def put_router_policy(
    req: _RouterPolicy,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Change how requests are routed. It applies at once here, and within
    seconds at the other replicas."""
    pool = infra_pool(request)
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
    return await _policy_body(pool, row)


# -----------------------------------------------------------------------------
# The engines
# -----------------------------------------------------------------------------
@router.get("/inference/engines", dependencies=[Depends(_reader)])
async def get_engines():
    """The engines: state, load and measurements."""
    stats, queue = placement.stats(), placement.queue()
    registry = inference_providers.registry()
    refusal = placement.nodes_refusal(operational_mode.cached_mode())
    engines = [
        {
            "engine": placement.NODES,
            "kind": "local",
            # None: it isn't known yet which models they serve.
            "models": sorted(placement.local_models()) or None,
            "usable": refusal is None,
            "why_not": refusal,
            "queue": {"in_flight": queue.in_flight, "target": queue.target},
            **_measured(stats.describe(placement.NODES)),
        }
    ]
    cluster, unknown = None, ""
    try:
        cluster = placement.cluster()
    except placement.NoPlacement as e:
        unknown = e.message
    if cluster is not None:
        why = placement.cluster_away(cluster)
        engines.append(
            {
                "engine": placement.CLUSTER,
                "kind": "cluster",
                "name": cluster.name,
                "models": [cluster.model],
                "usable": not why,
                "why_not": why or None,
                "places": cluster.places,
                "context_tokens": cluster.context_tokens,
                "images": cluster.images,
                **_measured(stats.describe(placement.CLUSTER)),
            }
        )
    computers = node_work.computers.places()
    if computers:
        places = sum(computers.values())
        engines.append(
            {
                "engine": placement.COMPUTERS,
                "kind": "computers",
                "models": sorted(computers),
                "usable": places > 0,
                "why_not": None if places else "none of them is there",
                "places": places,
                **_measured(stats.describe(placement.COMPUTERS)),
            }
        )
    for p in registry.providers:
        why = None
        if not registry.known():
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
    return {
        "engines": engines,
        # Said while the Coordinator has just started; else "".
        "unknown": unknown,
        "kinds": engine_kinds.public(),
    }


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
    # The workspace the request comes from, for its rule (model_rules.py), or
    # a rule to try before it is saved.
    workspace_id: Optional[str] = Field(default=None, max_length=100)
    rule: Optional[dict] = None


def _excluded(found) -> list[dict]:
    return [dataclasses.asdict(e) for e in found]


@router.post("/inference/route-preview", dependencies=[Depends(_reader)])
async def preview_route(sample: _Sample):
    """Which model and engine would serve such a request now, and why not the
    others."""
    mode = operational_mode.cached_mode()
    data_class = placement.normalise_data_class(sample.data_class)
    out = {
        "mode": mode,
        "mode_name": operational_mode.DISPLAY[mode],
        "data_class": data_class,
        "rule": None,
        "replaced": "",
        "settings": {},
        "order": [],
        "excluded": [],
        "refusal": None,
    }
    try:
        now = placement.situation(sample.workspace_id)
        if sample.mode is not None:
            now = dataclasses.replace(
                now,
                mode=sample.mode,
                local_refusal=placement.nodes_refusal(sample.mode),
            )
        if sample.rule is not None:
            scope = sample.workspace_id or model_rules.ORGANISATION
            rule = model_rules.validate(sample.rule)
            now = dataclasses.replace(now, rule=rule | {"scope": scope})
        out |= {
            "mode": now.mode,
            "mode_name": operational_mode.DISPLAY[now.mode],
            "rule": {
                "scope": now.rule["scope"],
                "choice": now.rule["choice"],
                "saved": sample.rule is None,
            },
        }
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
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": f"rule: {e}"},
        ) from None
    except model_rules.NotAllowed as e:
        return {**out, "refusal": e.message}
    except placement.ModelNotFound as e:
        return {**out, "refusal": e.why, "excluded": _excluded(e.excluded)}
    except placement.NoPlacement as e:
        return {**out, "refusal": e.message, "excluded": _excluded(e.excluded)}
    tried = len(decided.tries(now.policy))
    out["replaced"], out["settings"] = decided.replaced, decided.settings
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
