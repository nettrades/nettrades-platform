# =============================================================================
# FILE: src/core/routes/conversation_access.py
# PURPOSE:
#   Reading other people's conversations (#622, conversation_access.py). No role
#   includes it: an administrator gives one person an access, for a reason and a
#   time. Administrators give and end them, and auditors see them, on the
#   administration's screen (launcher/conversations-access.js); the person reads
#   on the web page /reading. Every look is recorded before anything is shown.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""Reading other people's conversations, with an access that an administrator
gives to one person for a reason and a time. Every reading is recorded."""

import datetime as dt
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

import conversation_access as access
import conversation_rules as rules
from identity import access as identity_access
from routes._shared import infra_pool
from routes.conversations import person, refusal

router = APIRouter(prefix="/conversation-access", tags=["conversation access"])

_reader = identity_access.require_principal("admin", "auditor")
_admin = identity_access.require_principal("admin")
# Letting somebody read conversations needs a recent sign-in (#571).
_confirmed = identity_access.require_principal("admin", recent=True)


class Access(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reader: str = Field(max_length=40, description="the person who may read")
    reason: str = Field(max_length=5000)
    days: int = Field(ge=1, le=access.MAX_DAYS, strict=True)
    people: list[str] = Field([], max_length=access.MAX_NAMED)
    workspaces: list[str] = Field([], max_length=access.MAX_NAMED)
    first_day: Optional[dt.date] = None
    last_day: Optional[dt.date] = None
    may_download: bool = False


async def _answer(work) -> Any:
    try:
        return await work
    except rules.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except rules.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from None
    except Exception as e:
        raise refusal(e) from None


async def _all(request: Request, caller: identity_access.Caller) -> dict:
    allowed = caller.kind != "principal" or bool({"owner", "admin"} & set(caller.roles))
    return {
        "access": await _answer(access.those_open(infra_pool(request))),
        "max_days": access.MAX_DAYS,
        "may_change": allowed,
    }


@router.get("")
async def every_access(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """Who may read whose conversations now, why and until when."""
    return await _all(request, caller)


@router.post("", status_code=201)
async def give_access(
    body: Access,
    request: Request,
    caller: identity_access.Caller = Depends(_confirmed),
):
    """Let one person read. All administrators and auditors are told."""
    work = access.give(
        infra_pool(request),
        **body.model_dump(),
        changed_by=caller.changed_by,
        giver=caller.principal_id,
    )
    await _answer(work)
    return await _all(request, caller)


@router.get("/mine")
async def my_access(request: Request, principal_id: str = Depends(person)):
    """What the person who asks may read."""
    found = await _answer(access.those_open(infra_pool(request), principal_id))
    return {"access": found}


@router.delete("/{access_id}")
async def end_access(
    access_id: str, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """End it, at once."""
    work = access.end(infra_pool(request), access_id, changed_by=caller.changed_by)
    await _answer(work)
    return await _all(request, caller)


@router.get("/{access_id}/conversations")
async def list_with_access(
    access_id: str,
    request: Request,
    limit: int = Query(access.MAX_LIST, ge=1, le=access.MAX_LIST),
    before: Optional[str] = Query(None, max_length=200),
    principal_id: str = Depends(person),
):
    """The conversations that this access is for, the last one first."""
    work = access.page(
        infra_pool(request), access_id, principal_id, limit=limit, before=before
    )
    found, following = await _answer(work)
    return {"conversations": found, "next": following}


@router.get("/{access_id}/conversations/{of}/{conversation_id}")
async def read_with_access(
    access_id: str,
    of: str,
    conversation_id: str,
    request: Request,
    before: Optional[int] = Query(None, ge=1, le=2**31 - 1),
    principal_id: str = Depends(person),
):
    """One conversation of the person `of`: every message and every version."""
    work = access.read(
        infra_pool(request), access_id, principal_id, of, conversation_id, before=before
    )
    return await _answer(work)


@router.get("/{access_id}/download", response_class=StreamingResponse)
async def download_with_access(
    access_id: str, request: Request, principal_id: str = Depends(person)
):
    """All of them with the files, if the access allows a copy."""
    work = access.download(infra_pool(request), access_id, principal_id)
    return StreamingResponse(
        await _answer(work),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": 'attachment; filename="conversations.jsonl"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
