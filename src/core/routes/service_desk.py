# =============================================================================
# FILE: src/core/routes/service_desk.py
# PURPOSE:
#   The services of the Coordinator's server (#778, service_desk.py), for the
#   administration's screen (launcher/services-admin.js). For administrators;
#   auditors and operators read. The program on the server doesn't come this way
#   (server_console.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""The services of the Coordinator's server.

A program there says how they are, and comes for an order once a minute.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import service_desk
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/service-desk", tags=["services"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class ServiceOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: str = Field(max_length=20)
    service: str = Field(max_length=100)
    # The check on the page Diagnosis that it is for. Only for the record.
    check: Optional[str] = Field(
        default=None, max_length=60, pattern=r"^[a-z_]+(\.[a-z_]+)*$"
    )


async def _said(request: Request, caller: identity_access.Caller) -> dict:
    allowed = caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )
    return {**await service_desk.overview(infra_pool(request)), "may_change": allowed}


async def _done(request: Request, caller: identity_access.Caller, work) -> dict:
    try:
        await work
    except service_desk.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except service_desk.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return await _said(request, caller)


@router.get("")
async def read_services(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """How each service is, what can be asked for it, and what the last order
    did."""
    return await _said(request, caller)


@router.post("/orders", status_code=202)
async def order(
    request: Request,
    body: ServiceOrder,
    caller: identity_access.Caller = Depends(_admin),
):
    """An order for the server's next visit, within a minute: restart, start or
    stop one service. Its "may" says which of them are possible."""
    work = service_desk.ask(
        infra_pool(request),
        body.what,
        service=body.service,
        check=body.check,
        changed_by=caller.changed_by,
    )
    return await _done(request, caller, work)


@router.delete("/orders")
async def take_back(request: Request, caller: identity_access.Caller = Depends(_admin)):
    """Takes an order back that the server hasn't come for."""
    work = service_desk.take_back(infra_pool(request), changed_by=caller.changed_by)
    return await _done(request, caller, work)
