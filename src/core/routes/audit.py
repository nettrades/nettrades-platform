# -*- coding: utf-8 -*-
# FILE: src/core/routes/audit.py
"""What was changed, by whom and when (#275). audit.py does the work.

  GET /audit   the changes of every part of the platform, the newest first.
               Filters: ?domain=, ?target=, ?changed_by=, ?since=, ?until=
               (times with a time zone). ?limit=1..200 (default 50); the next
               page is ?before=<next of this one>.
  GET  /audit/check    what the last check of the record has found (#621)
  POST /audit/check    check it now
  POST /audit/explain  {"reason"}: why the record isn't as it was, for example
                       because a backup was restored. Administrators only
  GET  /audit/export   ?since=&until=, and ?domain= or ?about= (a person or a
                       thing): the record as a file, one line of JSON for each
                       entry, signed. scripts/check-audit-export.py checks it

Readers are the admin and auditor roles. The service key also works; an
application key never does.
"""

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

import audit
import audit_chain
import jobs
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

_logger = logging.getLogger(__name__)

router = APIRouter(tags=["audit"])

_reader = identity_access.require_principal("admin", "auditor")
_admin = identity_access.require_principal("admin")


@router.get("/audit", dependencies=[Depends(_reader)])
async def list_changes(
    request: Request,
    domain: Optional[Literal[audit.DOMAINS]] = None,
    target: Optional[str] = Query(default=None, min_length=1, max_length=253),
    changed_by: Optional[str] = Query(default=None, min_length=1, max_length=253),
    since: Optional[AwareDatetime] = None,
    until: Optional[AwareDatetime] = None,
    limit: int = Query(default=50, ge=1, le=audit.MAX_LIST),
    before: Optional[str] = Query(default=None, max_length=400),
):
    """What was changed, by whom and when, the newest first."""
    pool = infra_pool(request)
    try:
        changes, following = await audit.page(
            pool,
            limit=limit,
            before=before,
            domain=domain,
            target=target,
            changed_by=changed_by,
            since=since,
            until=until,
        )
    except audit.BadCursor as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except Exception as e:
        _logger.error("the changes can't be read: %s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="the changes can't be read",
        ) from None
    # The names are those of today. The records themselves only have IDs.
    names = await tenancy.names_of(
        pool, {c[k] for c in changes for k in ("changed_by", "target")}
    )
    return {
        "changes": [
            c
            | {
                "changed_by_name": names[c["changed_by"]],
                "target_name": names[c["target"]],
            }
            for c in changes
        ],
        "next": following,
    }


async def _status(request: Request, caller: identity_access.Caller) -> dict:
    return await audit_chain.status(infra_pool(request)) | {
        "may_explain": caller.kind != "principal"
        or identity_access.has_role(caller.roles, ("admin",))
    }


@router.get("/audit/check")
async def read_check(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    return await _status(request, caller)


@router.post("/audit/check", status_code=202)
async def check_now(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    await jobs.run_now(infra_pool(request), audit_chain.CHECK)
    return await _status(request, caller)


class _Reason(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: str = Field(max_length=1000)


@router.post("/audit/explain")
async def explain_findings(
    body: _Reason,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    try:
        await audit_chain.explain(
            infra_pool(request), body.reason, changed_by=caller.changed_by
        )
    except audit_chain.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return await _status(request, caller)


@router.get("/audit/export", response_class=StreamingResponse)
async def export_changes(
    request: Request,
    since: AwareDatetime,
    until: AwareDatetime,
    domain: Optional[Literal[audit.DOMAINS]] = None,
    about: Optional[str] = Query(default=None, min_length=1, max_length=253),
    caller: identity_access.Caller = Depends(_reader),
):
    """The record of a period, signed, to be handed over."""
    try:
        lines = await audit_chain.export(
            infra_pool(request),
            since=since,
            until=until,
            domain=domain,
            about=about,
            made_by=caller.changed_by,
        )
    except audit_chain.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except audit_chain.NoVault as e:
        raise HTTPException(
            status_code=503, detail=f"the record can't be signed: {e}"
        ) from None
    name = f"nettrades-changes-{since:%Y-%m-%d}-{until:%Y-%m-%d}.jsonl"
    return StreamingResponse(
        lines,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
