# =============================================================================
# FILE: src/core/routes/model_store.py
# PURPOSE:
#   The models on the Coordinator's server (#617, model_store.py), for the
#   administration's screen (launcher/models-admin.js). For administrators;
#   auditors and operators read. The program on the server doesn't come this way
#   (server_console.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
"""The models on the Coordinator's server.

A program there downloads and deletes them, and comes for an order once a minute.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import model_store
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/model-store", tags=["models"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class ModelOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: str = Field(max_length=20)
    model: Optional[str] = Field(default=None, max_length=400)
    words: Optional[str] = Field(default=None, max_length=400)


async def _said(request: Request, caller: identity_access.Caller) -> dict:
    allowed = caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )
    return {**await model_store.overview(infra_pool(request)), "may_change": allowed}


async def _done(request: Request, caller: identity_access.Caller, work) -> dict:
    try:
        await work
    except model_store.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except model_store.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return await _said(request, caller)


@router.get("")
async def read_models(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """Which models are on the server, which can be downloaded, and what the
    last order did."""
    return await _said(request, caller)


@router.post("/orders", status_code=202)
async def order(
    request: Request,
    body: ModelOrder,
    caller: identity_access.Caller = Depends(_admin),
):
    """An order for the server's next visit, within a minute. search needs words,
    files a repository (owner/name), get the id of a model of the catalogue or a
    file of a repository (owner/name/file.gguf), delete a file on the server,
    speech the id of a speech model."""
    work = model_store.ask(
        infra_pool(request),
        body.what,
        model=body.model,
        words=body.words,
        changed_by=caller.changed_by,
    )
    return await _done(request, caller, work)


@router.delete("/orders")
async def take_back(request: Request, caller: identity_access.Caller = Depends(_admin)):
    """Takes an order back that the server hasn't come for."""
    work = model_store.take_back(infra_pool(request), changed_by=caller.changed_by)
    return await _done(request, caller, work)
