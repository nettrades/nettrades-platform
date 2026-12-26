# -*- coding: utf-8 -*-
# FILE: src/core/routes/usage.py
"""How much the models are used (#272). usage.py does the work.

  GET /usage?days=30                 requests, tokens and failures of the last
                                     days: by day, model, workspace and engine
  GET /usage/requests?before=<time>  the last requests that failed
  GET /usage/requests?request_id=... one request; the ID is the header
                                     X-Request-Id of its answer

For administrators, operators and auditors. No route says who asked, or what.
"""

import datetime as dt
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

import usage
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/usage", tags=["usage"])

_reader = identity_access.require_principal("admin", "operator", "auditor")


@router.get("")
async def read_usage(
    request: Request,
    days: int = Query(30, ge=1, le=usage.MAX_DAYS),
    caller: identity_access.Caller = Depends(_reader),
):
    return await usage.overview(infra_pool(request), days)


@router.get("/requests")
async def read_requests(
    request: Request,
    request_id: Optional[str] = Query(None, max_length=60),
    before: Optional[dt.datetime] = None,
    limit: int = Query(20, ge=1, le=usage.MAX_FAILED),
    caller: identity_access.Caller = Depends(_reader),
):
    if before is not None and before.tzinfo is None:
        raise HTTPException(status_code=422, detail="before needs a time zone")
    found = await usage.requests(
        infra_pool(request), request_id=request_id, before=before, limit=limit
    )
    return {"requests": found}
