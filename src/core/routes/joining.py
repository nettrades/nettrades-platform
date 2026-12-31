# -*- coding: utf-8 -*-
# FILE: src/core/routes/joining.py
"""Joining by the organisation's own sign-in, without an invitation (#638,
ADR-034 d; identity/joining.py).

  PUT  /identity/providers/{kind}/joining  {who: nobody | approved | everyone}:
                                           who can join with this provider; at
                                           first nobody (admin)
  GET  /identity/join-requests?after=jrq_...
                                           who waits for an approval, the longest
                                           first (admin, auditor). "next" is the
                                           "after" of the next page
  POST /identity/join-requests/decide      {request_ids, approve} -> {decided}:
                                           up to 100 at once (admin)

GET /identity/providers says for each provider who can join, and whether it can
be allowed. Changes and decisions need a recent sign-in.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

import tenancy
from identity import access as identity_access
from identity import joining, providers
from routes._shared import infra_pool

router = APIRouter(prefix="/identity", tags=["identity"])

_reader = identity_access.require_principal("admin", "auditor")
_admin = identity_access.require_principal("admin", recent=True)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Who(_Strict):
    who: Literal["nobody", "approved", "everyone"]


class _Decision(_Strict):
    request_ids: list[str] = Field(min_length=1, max_length=joining.MOST)
    approve: bool


@router.put("/providers/{kind}/joining")
async def choose_who_joins(
    kind: str,
    body: _Who,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    try:
        organisation = await providers.organisation_of(kind)
        await joining.choose(
            infra_pool(request), kind, organisation, body.who, by=caller.changed_by
        )
    except tenancy.NotFound as e:
        raise HTTPException(404, detail=str(e)) from None
    except tenancy.Invalid as e:
        raise HTTPException(422, detail=str(e)) from None
    except providers.Unavailable as e:
        raise HTTPException(503, detail=str(e)) from None
    return {"kind": kind, "joining": body.who}


@router.get("/join-requests")
async def read_join_requests(
    request: Request,
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=joining.MOST),
    caller: identity_access.Caller = Depends(_reader),
):
    try:
        rows = await joining.waiting(infra_pool(request), limit=limit + 1, after=after)
    except tenancy.Invalid as e:
        raise HTTPException(422, detail=str(e)) from None
    return {
        "requests": [
            {**r, "asked_at": r["asked_at"].isoformat()} for r in rows[:limit]
        ],
        "next": rows[limit - 1]["request_id"] if len(rows) > limit else None,
        "may_decide": caller.kind != "principal"
        or identity_access.has_role(caller.roles, ("admin",)),
    }


@router.post("/join-requests/decide")
async def decide_join_requests(
    body: _Decision,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    try:
        decided = await joining.decide(
            infra_pool(request), body.request_ids, body.approve, by=caller.changed_by
        )
    except tenancy.Invalid as e:
        raise HTTPException(422, detail=str(e)) from None
    return {"decided": decided}
