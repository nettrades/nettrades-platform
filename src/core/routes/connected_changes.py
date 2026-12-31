# -*- coding: utf-8 -*-
# FILE: src/core/routes/connected_changes.py
"""Changes in the connected business systems that a person approves one by one
(#293). connected_changes.py does the work.

  GET  /connected-changes                 {changes, next}: what was proposed to
                                          this person, and what became of it
  POST /connected-changes                 propose: {tool, arguments} -> 201 with
                                          the record and each field, before and
                                          after. Nothing is changed yet
  POST /connected-changes/{id}/approve    make it -> {state: done, failed or
                                          unknown, said, record_id, ...}
  POST /connected-changes/{id}/refuse     don't

For somebody who is signed in, and only for what was proposed to themselves; a
key can't do it. The tools are those of GET /connected-tools?changes=true.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

import connected_changes
import file_store
from identity import access as identity_access
from routes._shared import infra_pool
from routes.connected_tools import _done as _tools_done
from routes.connected_tools import _workspace

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/connected-changes", tags=["connections"])

_caller = identity_access.require_principal()
_ID = Path(pattern="^chg_[0-9A-HJKMNP-TV-Z]{26}$")


class _Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str = Field(max_length=100)
    arguments: dict = Field(default_factory=dict)


async def _done(work):
    try:
        return await _tools_done(work)
    except connected_changes.NotWaiting as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    except connected_changes.TooMany as e:
        raise HTTPException(status_code=429, detail=str(e)) from None
    except file_store.StoreError as e:  # what is proposed can't be kept or read
        _logger.error("a change in a system: %s", type(e).__name__)
        raise HTTPException(
            status_code=503, detail="changes can't be kept right now"
        ) from None


def _person(caller: identity_access.Caller) -> str:
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="a signed-in person has to do this")
    return caller.principal_id


@router.get("")
async def read(
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    before: Optional[str] = Query(None, max_length=40),
    caller: identity_access.Caller = Depends(_caller),
):
    found, following = await _done(
        connected_changes.page(
            infra_pool(request), _person(caller), limit=limit, before=before
        )
    )
    return {"changes": found, "next": following}


@router.post("", status_code=201)
async def propose(
    body: _Proposal,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    workspace_id = await _workspace(request, caller)
    return await _done(
        connected_changes.propose(
            infra_pool(request),
            body.tool,
            body.arguments,
            workspace_id=workspace_id,
            person=caller.principal_id,
        )
    )


@router.post("/{change_id}/approve")
async def approve(
    request: Request,
    change_id: str = _ID,
    caller: identity_access.Caller = Depends(_caller),
):
    return await _done(
        connected_changes.approve(
            infra_pool(request), change_id, person=_person(caller)
        )
    )


@router.post("/{change_id}/refuse")
async def refuse(
    request: Request,
    change_id: str = _ID,
    caller: identity_access.Caller = Depends(_caller),
):
    return await _done(
        connected_changes.refuse(infra_pool(request), change_id, person=_person(caller))
    )
