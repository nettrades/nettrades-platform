# =============================================================================
# FILE: src/core/routes/backups.py
# PURPOSE:
#   The backups of this Coordinator (#636, backups.py), for the administration's
#   screen (launcher/backups-admin.js). For administrators; auditors and
#   operators read. The program on the server doesn't come this way
#   (backup_console.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""The backups of the Coordinator.

A program on the server makes them, and comes for an order once a minute.
"""

from fastapi import APIRouter, Depends, HTTPException, Request

import backups
from identity import access as identity_access
from routes._shared import body_with_secret, infra_pool

router = APIRouter(prefix="/backups", tags=["backups"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")
_FIELDS = {"what", "place", "own", "password", "user", "secret"}


async def _said(request: Request, caller: identity_access.Caller) -> dict:
    allowed = caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )
    return {**await backups.overview(infra_pool(request)), "may_change": allowed}


async def _done(request: Request, caller: identity_access.Caller, work) -> dict:
    try:
        await work
    except backups.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except backups.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return await _said(request, caller)


@router.get("")
async def read_backups(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """What backups there are, where they go, and what the last order did."""
    return await _said(request, caller)


@router.post("/orders", status_code=202)
async def order(request: Request, caller: identity_access.Caller = Depends(_admin)):
    """An order for the server's next visit, within a minute: {"what"} is test,
    use, forget or run. For test and use also {"place", "own"}, and what the
    place needs of {"password", "user", "secret"}. These three are encrypted
    for the server at once and never read back."""
    body = await body_with_secret(request, _FIELDS)
    entered = {k: body.pop(k) for k in ("password", "user", "secret") if k in body}
    what = body.pop("what", None)
    work = backups.ask(
        infra_pool(request),
        what,
        **body,
        entered=entered,
        changed_by=caller.changed_by,
    )
    return await _done(request, caller, work)


@router.delete("/orders")
async def cancel_order(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Takes an order back that the server hasn't come for."""
    work = backups.cancel(infra_pool(request), changed_by=caller.changed_by)
    return await _done(request, caller, work)
