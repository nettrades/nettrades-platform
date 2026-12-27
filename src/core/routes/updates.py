# =============================================================================
# FILE: src/core/routes/updates.py
# PURPOSE:
#   The updates of this Coordinator (#602, updates.py), for the administration's
#   screen (launcher/updates-admin.js). Administrators, operators and auditors
#   read; administrators choose. The updater on the server doesn't come this
#   way (update_console.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""The updates of the Coordinator.

Patches and minor versions install by themselves in the hours that an
administrator chose. A new major version waits for an administrator.
"""

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import updates
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/updates", tags=["updates"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class _Settings(BaseModel):
    """What is left out stays as it is; null is the default again."""

    model_config = ConfigDict(extra="forbid", strict=True)
    automatic: Optional[bool] = None
    channel: Optional[Literal[updates.CHANNELS]] = None
    window_start: Optional[str] = Field(default=None, max_length=5)
    window_end: Optional[str] = Field(default=None, max_length=5)
    defer_days: Optional[int] = Field(default=None, ge=0, le=updates.MAX_DEFER_DAYS)


class _Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    major: int = Field(ge=1, le=999999)


class _Wish(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    what: Literal[updates.WISHES]


async def _done(request: Request, caller: identity_access.Caller, work) -> Any:
    try:
        await work
    except updates.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except updates.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return await _said(request, caller)


async def _said(request: Request, caller: identity_access.Caller) -> dict:
    allowed = caller.kind != "principal" or bool({"owner", "admin"} & set(caller.roles))
    return {**await updates.overview(infra_pool(request)), "may_change": allowed}


@router.get("")
async def read_updates(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """The installed version, what the updater did, and what it waits for."""
    return await _said(request, caller)


@router.put("/settings")
async def change_settings(
    body: _Settings, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """When updates are installed. It counts from the updater's next visit on."""
    given = body.model_dump(exclude_unset=True)
    work = updates.change_settings(
        infra_pool(request), given, changed_by=caller.changed_by
    )
    return await _done(request, caller, work)


@router.put("/approval")
async def approve_major_version(
    body: _Approval, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Lets the new major version be installed, as every other update."""
    work = updates.decide(infra_pool(request), body.major, changed_by=caller.changed_by)
    return await _done(request, caller, work)


@router.delete("/approval")
async def withdraw_approval(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Takes the approval back, as long as the version isn't installed."""
    work = updates.decide(infra_pool(request), 0, changed_by=caller.changed_by)
    return await _done(request, caller, work)


@router.post("/requests", status_code=202)
async def ask_the_updater(
    body: _Wish, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Look for updates, or install what is there, within a few minutes."""
    work = updates.ask(infra_pool(request), body.what, changed_by=caller.changed_by)
    return await _done(request, caller, work)
