# -*- coding: utf-8 -*-
# FILE: src/core/routes/jobs.py
"""Background jobs, for administrators (#273). jobs.py does the work.

  GET  /jobs               every job with its settings, its last run and when
                           it is due (readers)
  GET  /jobs/{name}/runs   its last runs, the newest first; ?limit=1..200
                           (default 50), ?before=<run_id> for the next page
                           (readers)
  PUT  /jobs/{name}        {enabled, every_seconds}: switch a regular job on
                           or off, and set the time between two runs; null is
                           the default (admin)
  POST /jobs/{name}/run    run it now, once: 202, or 409 when a run waits or
                           goes on already (admin, operator)

Readers are the admin, operator and auditor roles. The service key also
works; an application key never does. No answer holds the payload of a run.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

import jobs
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/jobs", tags=["jobs"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_operator = identity_access.require_principal("admin", "operator")
_admin = identity_access.require_principal("admin")


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    every_seconds: Optional[int] = Field(ge=jobs.MIN_EVERY, le=jobs.MAX_EVERY)


@router.get("", dependencies=[Depends(_reader)])
async def list_jobs(request: Request):
    """Every background job, with its settings and last run."""
    return await jobs.overview(infra_pool(request))


@router.get("/{name}/runs", dependencies=[Depends(_reader)])
async def list_runs(
    name: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=jobs.MAX_LIST),
    before: Optional[int] = Query(default=None, ge=1),
):
    """The last runs of a job."""
    try:
        return await jobs.runs(infra_pool(request), name, limit=limit, before=before)
    except jobs.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@router.put("/{name}")
async def change_job(
    name: str,
    req: _Settings,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Switch a regular job on or off, and set how often it runs."""
    try:
        return await jobs.change(
            infra_pool(request),
            name,
            enabled=req.enabled,
            every_seconds=req.every_seconds,
            changed_by=caller.changed_by,
        )
    except jobs.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@router.post(
    "/{name}/run",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_operator)],
)
async def run_job(name: str, request: Request):
    """Run a regular job now, once."""
    try:
        queued = await jobs.run_now(infra_pool(request), name)
    except jobs.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    if not queued:
        raise HTTPException(status_code=409, detail="a run waits or goes on already")
    return {"status": "queued"}
