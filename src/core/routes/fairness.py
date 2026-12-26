# -*- coding: utf-8 -*-
# FILE: src/core/routes/fairness.py
"""Whether the models treat people alike (#276). governance/fairness.py does
the work.

  GET    /governance/fairness                 the sets of questions, the models
                                              that can be checked, and the last
                                              result of each
  GET    /governance/fairness/results?model=qwen&set_id=...&before=120
                                              earlier results, the newest first
  GET    /governance/fairness/results/{id}    one, with its questions and answers
  POST   /governance/fairness/results         {model, set_ids?} check it now -> 202
  PUT    /governance/fairness/results/{id}/decision
                                              {decision, note?}: confirmed or
                                              dismissed
  GET    /governance/fairness/sets/{set_id}   the questions of a set
  POST   /governance/fairness/sets            a set of the organisation's own -> 201
  PUT    /governance/fairness/sets/{set_id}   change it
  DELETE /governance/fairness/sets/{set_id}   remove it; its results stay

Administrators and auditors read; administrators do the rest. The questions are
made up, so nothing here is about a real person.
"""

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

import tenancy
from governance import fairness
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/governance/fairness", tags=["governance"])

_reader = identity_access.require_principal("admin", "auditor")
_admin = identity_access.require_principal("admin")
_RESULT = Path(ge=1, lt=2**62)


class _Start(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: str = Field(min_length=1, max_length=200)
    set_ids: Optional[list[str]] = Field(default=None, min_length=1, max_length=200)


class _Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: Literal[fairness.DECISIONS]
    note: str = Field(default="", max_length=2000)


class _Group(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    text: str


class _Case(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str
    good: Optional[bool] = None


class _Set(BaseModel):
    """What a set is made of. governance/fairness.py checks the rest."""

    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    attribute: str
    threshold: int = fairness.THRESHOLD
    groups: list[_Group] = Field(max_length=fairness.MAX_GROUPS)
    cases: list[_Case] = Field(max_length=fairness.MAX_CASES)


async def _done(work) -> Any:
    try:
        return await work
    except fairness.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except fairness.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except fairness.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


async def _with_names(pool, results: list[dict]) -> list[dict]:
    by = {r["decided_by"] for r in results if r["decided_by"]}
    names = await tenancy.names_of(pool, by)
    for r in results:
        r["decided_by_name"] = names.get(r["decided_by"]) if r["decided_by"] else None
    return results


@router.get("")
async def read_overview(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    pool = infra_pool(request)
    found = await fairness.overview(pool)
    await _with_names(pool, found["results"])
    allowed = caller.kind != "principal" or bool({"owner", "admin"} & set(caller.roles))
    return {**found, "may_change": allowed}


@router.get("/results")
async def read_history(
    request: Request,
    model: str = Query(max_length=200),
    set_id: str = Query(max_length=60),
    before: Optional[int] = Query(None, ge=1, lt=2**62),
    limit: int = Query(20, ge=1, le=fairness.MAX_LIST),
    caller: identity_access.Caller = Depends(_reader),
):
    pool = infra_pool(request)
    found = await fairness.history(pool, model, set_id, before=before, limit=limit)
    return {"results": await _with_names(pool, found)}


@router.post("/results", status_code=202)
async def start_check(
    body: _Start, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    added = await _done(
        fairness.start(
            infra_pool(request),
            body.model,
            body.set_ids,
            changed_by=caller.changed_by,
        )
    )
    return {"added": added}


@router.get("/results/{result_id}")
async def read_result(
    request: Request,
    result_id: int = _RESULT,
    caller: identity_access.Caller = Depends(_reader),
):
    pool = infra_pool(request)
    found = await _done(fairness.result(pool, result_id))
    return (await _with_names(pool, [found]))[0]


@router.put("/results/{result_id}/decision", status_code=204)
async def decide(
    body: _Decision,
    request: Request,
    result_id: int = _RESULT,
    caller: identity_access.Caller = Depends(_admin),
):
    await _done(
        fairness.decide(
            infra_pool(request),
            result_id,
            body.decision,
            body.note,
            changed_by=caller.changed_by,
        )
    )


@router.get("/sets/{set_id}")
async def read_set(
    set_id: str, request: Request, caller: identity_access.Caller = Depends(_reader)
):
    return await _done(fairness.get_set(infra_pool(request), set_id))


@router.post("/sets", status_code=201)
async def add_set(
    body: _Set, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    pool = infra_pool(request)
    by = caller.changed_by
    return {
        "set_id": await _done(fairness.save_set(pool, body.model_dump(), changed_by=by))
    }


@router.put("/sets/{set_id}", status_code=204)
async def change_set(
    set_id: str,
    body: _Set,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    await _done(
        fairness.save_set(
            infra_pool(request),
            body.model_dump(),
            changed_by=caller.changed_by,
            set_id=set_id,
        )
    )


@router.delete("/sets/{set_id}", status_code=204)
async def remove_set(
    set_id: str, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    await _done(
        fairness.remove_set(infra_pool(request), set_id, changed_by=caller.changed_by)
    )
