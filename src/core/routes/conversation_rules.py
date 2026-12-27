# =============================================================================
# FILE: src/core/routes/conversation_rules.py
# PURPOSE:
#   How long conversations are kept, and holds (#622, conversation_rules.py), for
#   the administration's screen (launcher/conversations-admin.js).
#   Administrators and auditors read; administrators choose. None of it shows
#   what is in a conversation.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""How long conversations are kept, and holds.

A rule is for the organisation, a workspace, a kind of conversation, or a kind
in a workspace. A change by which more is deleted counts after seven days.
"""

import datetime as dt
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import conversation_rules as rules
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/conversation-rules", tags=["conversation rules"])

_reader = identity_access.require_principal("admin", "auditor")
_admin = identity_access.require_principal("admin")


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rule(_Body):
    """null: as a wider rule says."""

    workspace_id: Optional[str] = Field(None, max_length=40)
    kind: Optional[Literal[rules.KINDS]] = None
    keep_days: Optional[int] = Field(None, ge=0, le=rules.MAX_DAYS, strict=True)
    delete_days: Optional[int] = Field(
        None, ge=0, le=rules.MAX_DAYS, strict=True, description="0: never"
    )
    people_delete: Optional[Literal[rules.PEOPLE_DELETE]] = None
    unrecorded: Optional[bool] = Field(
        None, strict=True, description="whether people may chat without a record"
    )


class Look(_Body):
    rules: list[Rule] = Field(max_length=rules.MAX_RULES)


class Change(Look):
    version: int = Field(ge=0, description="the one that was looked at")


class End(_Body):
    reason: str = Field(max_length=5000)


class Hold(_Body):
    name: str = Field(max_length=1000)
    reason: str = Field(max_length=5000)
    people: list[str] = Field([], max_length=rules.MAX_COVERED)
    workspaces: list[str] = Field([], max_length=rules.MAX_COVERED)
    first_day: Optional[dt.date] = None
    last_day: Optional[dt.date] = None
    everything: bool = False


async def _answer(work) -> Any:
    try:
        return await work
    except rules.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except rules.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    except rules.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


async def _said(request: Request, caller: identity_access.Caller) -> dict:
    allowed = caller.kind != "principal" or bool({"owner", "admin"} & set(caller.roles))
    return {
        **await _answer(rules.overview(infra_pool(request))),
        "may_change": allowed,
    }


@router.get("")
async def read_rules(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """The rules, those that count until new ones do, and the holds."""
    return await _said(request, caller)


@router.put("")
async def change_rules(
    body: Change, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """All of the rules. When they would delete more, they wait."""
    given = [r.model_dump() for r in body.rules]
    work = rules.change(
        infra_pool(request), given, version=body.version, changed_by=caller.changed_by
    )
    await _answer(work)
    return await _said(request, caller)


@router.post("/preview")
async def what_would_be_deleted(
    body: Look, request: Request, _: identity_access.Caller = Depends(_admin)
):
    """How many more conversations these rules would delete, by their age today."""
    given = [r.model_dump() for r in body.rules]
    return await _answer(rules.more_deleted(infra_pool(request), given))


@router.post("/holds", status_code=201)
async def new_hold(
    body: Hold, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Keep what people, workspaces and days have in common, from now on."""
    work = rules.hold(
        infra_pool(request), **body.model_dump(), changed_by=caller.changed_by
    )
    await _answer(work)
    return await _said(request, caller)


@router.post("/holds/{hold_id}/end")
async def end_hold(
    hold_id: str,
    body: End,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """End a hold, in seven days, and say why."""
    work = rules.end_hold(
        infra_pool(request), hold_id, reason=body.reason, changed_by=caller.changed_by
    )
    await _answer(work)
    return await _said(request, caller)


@router.post("/holds/{hold_id}/go-on")
async def hold_goes_on(
    hold_id: str, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """It doesn't end after all."""
    work = rules.end_hold(
        infra_pool(request), hold_id, goes_on=True, changed_by=caller.changed_by
    )
    await _answer(work)
    return await _said(request, caller)
