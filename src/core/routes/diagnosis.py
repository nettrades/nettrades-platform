# =============================================================================
# FILE: src/core/routes/diagnosis.py
# PURPOSE:
#   What works and what doesn't (#891, diagnosis.py), for the administration's
#   screen (launcher/diagnosis-admin.js). Administrators can have the connected
#   systems tested again and switch on more detail; operators and auditors read.
#   Nobody else sees it: somebody who uses the platform hears that a system
#   doesn't answer, and that their administrator can find out why.
#
#   The support file (#893, support_files.py) is for administrators only, also
#   reading it: it says how the server is made.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""What works and what doesn't, and what to do about it."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

import diagnosis
import support_files
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/diagnosis", tags=["diagnosis"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    on: bool


class SupportFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    logs: bool = False  # also the faults in the logs of the last 24 hours


async def _said(request: Request, caller: identity_access.Caller) -> dict:
    infra_pool(request)  # 503 while the Coordinator starts
    allowed = caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )
    return {**await diagnosis.page(request.app.state.db), "may_change": allowed}


@router.get("")
async def read_diagnosis(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """Every check with its outcome: works, limited, fails, not_known or
    not_used. "because" names the check that is the cause."""
    return await _said(request, caller)


@router.post("/checks", status_code=202)
async def check_again(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Test the connected systems and the installation on the server now.
    "checking" is true until both are done, ten minutes at most for the server."""
    await diagnosis.check_again(infra_pool(request))
    return await _said(request, caller)


@router.put("/details")
async def change_details(
    request: Request,
    body: Details,
    caller: identity_access.Caller = Depends(_admin),
):
    """More detail for developers, for one hour: times, versions and the
    technical answers. Everybody who can read the page sees it."""
    await diagnosis.show_details(
        infra_pool(request), body.on, changed_by=caller.changed_by
    )
    return await _said(request, caller)


@router.get("/support-file")
async def read_support_file(
    request: Request, _: identity_access.Caller = Depends(_admin)
):
    """The support file with its whole text, or whether the server is making one.
    "failed": it couldn't. "late": it hasn't brought it in 15 minutes."""
    return await support_files.overview(infra_pool(request))


@router.post("/support-file", status_code=202)
async def make_support_file(
    request: Request,
    body: SupportFile,
    caller: identity_access.Caller = Depends(_admin),
):
    """Has the server make a new one with its next visit, within a minute. It
    takes the place of the one that is there. NETTRADES sends it nowhere."""
    pool = infra_pool(request)
    try:
        await support_files.ask(pool, logs=body.logs, changed_by=caller.changed_by)
    except support_files.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return await support_files.overview(pool)


@router.delete("/support-file")
async def delete_support_file(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Deletes it from the Coordinator. A copy that somebody saved stays."""
    pool = infra_pool(request)
    await support_files.delete(pool, changed_by=caller.changed_by)
    return await support_files.overview(pool)
