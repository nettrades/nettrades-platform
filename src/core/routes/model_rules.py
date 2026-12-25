# -*- coding: utf-8 -*-
# FILE: src/core/routes/model_rules.py
"""The administrator decides which model answers (#437, ADR-045
decision 9). What a rule says is described in model_rules.py.

  GET    /model-rules           the organisation's rule and the workspaces'
                                own, who changed them last, the workspaces
                                without one, and which models are served now
                                (readers)
  PUT    /model-rules/{scope}   set the rule of "organisation" or of a
                                workspace (its ID); every setting is needed
                                (admin)
  DELETE /model-rules/{scope}   take a rule away: the workspace follows the
                                organisation's again, the organisation lets
                                everyone choose (admin)
  GET    /model-rules/changes   the last changes with the rule before and
                                after, so that a change can be undone by
                                setting the earlier rule again (readers)

Readers are the admin, operator and auditor roles. The service key also
works; an application key never does.

A change is refused with 409, and a code in the answer, when it would
probably be a mistake:

  not_served          nothing serves the rule's model now, so every request
                      would be left without an answer. An administrator who
                      prepares a rule before its engine runs says
                      even_if_not_served=true.
  changed_meanwhile   the request has the version of the rules it was decided
                      on (from GET /model-rules), and somebody has changed a
                      rule since.
"""

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

import model_rules
import placement
import router_policy
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ai-router"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    choice: Literal["any", "listed", "fixed", "auto"]
    models: list[str] = Field(max_length=model_rules.MODELS_MAX)
    default_model: Optional[str]
    other_models: Literal["refuse", "use_default"]
    temperature: Optional[float] = Field(ge=0, le=model_rules.TEMPERATURE_MAX)
    seed: Optional[int] = Field(ge=0, le=model_rules.SEED_MAX)


def _not_served(rule: dict) -> list[str]:
    """The models a rule names that nothing serves now."""
    named = dict.fromkeys([*rule["models"], rule["default_model"]])
    served = placement.served_models() | {None, model_rules.AUTO}
    return [m for m in named if m not in served]


def _shown(rule: dict, names: dict) -> dict:
    at = rule.get("changed_at")
    by = rule.get("changed_by", "")
    return {
        **{k: rule[k] for k in model_rules.DEFAULTS},
        "not_served_now": _not_served(rule),
        "changed_by": by,
        "changed_by_name": names.get(by, ""),
        "changed_at": at.isoformat() if at else None,
    }


async def _body(pool, now: dict) -> dict:
    """The answer, from model_rules.overview()."""
    default, default_from = placement.default_now()
    names = await tenancy.names_of(pool, [r["changed_by"] for r in now["rules"]])
    organisation = _shown(model_rules.DEFAULTS, names)
    workspaces = []
    for row in now["rules"]:
        if row["scope"] == model_rules.ORGANISATION:
            organisation = _shown(row, names)
        else:
            workspaces.append(
                {
                    "workspace_id": row["scope"],
                    "name": row["workspace_name"],
                    **_shown(row, names),
                }
            )
    return {
        "version": now["version"],
        "organisation": organisation,
        "workspaces": workspaces,
        "workspaces_without_a_rule": now["others"],
        "served_models": sorted(placement.served_models()),
        "automatic_models": [
            e["model"] for e in router_policy.current()["auto_models"]
        ],
        # What answers a request that names no model, when the rule doesn't
        # say, and where that comes from. null: the model the NODEs have.
        "installation_default": default,
        "installation_default_from": default_from,
    }


def _unavailable(what: str, e: Exception) -> HTTPException:
    logger.error("%s: %s", what, type(e).__name__)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={"error": what}
    )


@router.get("/model-rules", dependencies=[Depends(_reader)])
async def get_model_rules(request: Request):
    """Which model answers: the rules, and what they can choose from."""
    pool = infra_pool(request)
    try:
        now = await model_rules.overview(pool)
    except Exception as e:
        raise _unavailable("the rules for the models can't be read", e) from None
    return await _body(pool, now)


@router.get("/model-rules/changes", dependencies=[Depends(_reader)])
async def get_model_rule_changes(
    request: Request, limit: int = Query(default=50, ge=1, le=500)
):
    """Who changed which rule, when, and what it was before."""
    pool = infra_pool(request)
    try:
        rows = await model_rules.changes(pool, limit)
    except Exception as e:
        raise _unavailable("the changes can't be read", e) from None
    names = await tenancy.names_of(pool, [r["changed_by"] for r in rows])
    return {
        "changes": [
            r
            | {
                "changed_by_name": names[r["changed_by"]],
                "changed_at": r["changed_at"].isoformat(),
            }
            for r in rows
        ]
    }


def _changed_meanwhile(e: Exception) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": "changed_meanwhile", "error": str(e)},
    )


def _refuse_if_nothing_would_answer(rule: dict) -> None:
    default = rule["default_model"]
    served = placement.served_models()
    if default not in (None, model_rules.AUTO):
        without = default not in served
    else:  # the router chooses, or the installation's default answers
        without = bool(rule["models"]) and not served & set(rule["models"])
    if not without:
        return
    missing = _not_served(rule)
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "not_served",
            "error": f"nothing serves {', '.join(missing)} now, so requests would"
            " get no answer; check the name, or save the rule anyway with"
            " even_if_not_served=true",
            "not_served_now": missing,
        },
    )


@router.put("/model-rules/{scope}")
async def put_model_rule(
    scope: str,
    req: _Rule,
    request: Request,
    even_if_not_served: bool = False,
    version: Optional[int] = None,
    caller: identity_access.Caller = Depends(_admin),
):
    """Decide which model answers. It applies at once here, and within
    seconds at the other replicas."""
    pool = infra_pool(request)
    try:
        rule = model_rules.validate(req.model_dump())
        if not even_if_not_served:
            _refuse_if_nothing_would_answer(rule)
        now = await model_rules.set_rule(
            pool, scope, rule, changed_by=caller.changed_by, version=version
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"error": str(e)}
        ) from None
    except model_rules.NotFound as e:
        raise HTTPException(status_code=404, detail={"error": str(e)}) from None
    except model_rules.ChangedMeanwhile as e:
        raise _changed_meanwhile(e) from None
    except HTTPException:
        raise
    except Exception as e:
        raise _unavailable("the rule was not saved", e) from None
    return await _body(pool, now)


@router.delete("/model-rules/{scope}")
async def delete_model_rule(
    scope: str,
    request: Request,
    version: Optional[int] = None,
    caller: identity_access.Caller = Depends(_admin),
):
    """Take a rule away."""
    pool = infra_pool(request)
    try:
        was, now = await model_rules.remove_rule(
            pool, scope, changed_by=caller.changed_by, version=version
        )
    except model_rules.ChangedMeanwhile as e:
        raise _changed_meanwhile(e) from None
    except Exception as e:
        raise _unavailable("the rule was not removed", e) from None
    if not was:
        raise HTTPException(status_code=404, detail={"error": "there is no such rule"})
    return await _body(pool, now)
