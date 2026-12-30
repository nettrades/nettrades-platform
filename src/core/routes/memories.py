# -*- coding: utf-8 -*-
# FILE: src/core/routes/memories.py
"""What the assistant remembers about a person (#282). memories.py does the
work.

  GET    /memories              whether the memory is allowed, wanted and on in
                                this workspace, and everything that is in it
  PUT    /memories/choice       {"wanted": true}: turn it on, or off
  POST   /memories              {"text": "...", "conversation_id": "cnv_..."}
  DELETE /memories?all=true     forget everything in this workspace
  GET    /memories/download     all of it, as JSON
  POST   /memories/upload       {"content": "..."}: what another assistant gave
                                out, as text or JSON
  PUT    /memories/{id}         {"text": "..."}
  DELETE /memories/{id}

Only for people who are signed in, and only their own: an administrator, a
service and an application key have no way in here. The workspace is the one
that X-NETTRADES-Workspace names. An administrator allows it with
PUT /workspaces/{id}/memory.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import files
import memories
from identity import access as identity_access
from routes._shared import infra_pool
from routes.files import workspace_of

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/memories", tags=["memories"])

_caller = identity_access.require_principal()


def person(caller: identity_access.Caller = Depends(_caller)) -> str:
    if caller.kind != "principal":
        raise HTTPException(
            status_code=403, detail="only a person who is signed in has a memory"
        )
    return caller.principal_id


def _refusal(e: Exception) -> HTTPException:
    """The answer for what memories.py raised."""
    if isinstance(e, memories.NotFound):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, memories.Off):
        return HTTPException(status_code=403, detail=str(e))
    if isinstance(e, memories.Invalid):
        return HTTPException(status_code=422, detail=str(e))
    if isinstance(e, files.file_store.Damaged):
        _logger.error("a memory can't be read: %s", e)
        return HTTPException(status_code=500, detail=str(e))
    _logger.error("the memories: %s", type(e).__name__)
    return HTTPException(status_code=503, detail="the memory can't be used right now")


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Choice(_Body):
    wanted: bool = Field(strict=True)


class New(_Body):
    text: str = Field(max_length=4 * memories.MAX_TEXT)
    conversation_id: Optional[str] = Field(None, max_length=40)


class Text(_Body):
    text: str = Field(max_length=4 * memories.MAX_TEXT)


class Upload(_Body):
    content: str = Field(max_length=memories.MAX_UPLOAD)


@router.get("")
async def my_memory(
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """allowed: by the organisation; wanted: by the person; on: both."""
    try:
        return await memories.overview(infra_pool(request), principal_id, workspace_id)
    except Exception as e:
        raise _refusal(e) from None


@router.put("/choice", status_code=204)
async def turn_my_memory_on_or_off(
    body: Choice,
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Off: nothing is used or added, and what is there stays until the person
    deletes it."""
    try:
        await memories.choose(
            infra_pool(request), principal_id, workspace_id, body.wanted
        )
    except Exception as e:
        raise _refusal(e) from None


@router.post("", status_code=201)
async def remember(
    body: New,
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Remember one thing. memory_id is null when it was there already."""
    try:
        done = await memories.add(
            infra_pool(request),
            principal_id,
            workspace_id,
            [body.text],
            conversation_id=body.conversation_id,
        )
    except Exception as e:
        raise _refusal(e) from None
    if done["full"]:
        raise HTTPException(
            status_code=409,
            detail=f"there are {memories.MAX_ITEMS} memories: delete one first",
        )
    return {"memory_id": done["added"][0] if done["added"] else None}


@router.delete("")
async def forget_everything(
    request: Request,
    every: bool = Query(alias="all"),
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Delete everything that is remembered in this workspace. all=true, so
    that nobody does it by leaving something out."""
    if not every:
        raise HTTPException(status_code=422, detail="say all=true")
    try:
        count = await memories.forget(infra_pool(request), principal_id, workspace_id)
    except Exception as e:
        raise _refusal(e) from None
    return {"deleted": count}


@router.get("/download")
async def download_my_memory(
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    try:
        found = await memories.download(infra_pool(request), principal_id, workspace_id)
    except Exception as e:
        raise _refusal(e) from None
    for one in found["memories"]:
        for name in ("created_at", "changed_at"):
            one[name] = one[name].isoformat()
    return JSONResponse(
        found,
        headers={
            "Content-Disposition": 'attachment; filename="memory.json"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/upload")
async def upload_a_memory(
    body: Upload,
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Remember what another assistant gave out: a text with one thing on each
    line, or its JSON. The answer says how many were added, how many were there
    already, how many are too long, and how many found no room."""
    try:
        return await memories.upload(
            infra_pool(request), principal_id, workspace_id, body.content
        )
    except Exception as e:
        raise _refusal(e) from None


@router.put("/{memory_id}", status_code=204)
async def change_a_memory(
    memory_id: str,
    body: Text,
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    try:
        await memories.change(
            infra_pool(request), principal_id, workspace_id, memory_id, body.text
        )
    except Exception as e:
        raise _refusal(e) from None


@router.delete("/{memory_id}", status_code=204)
async def forget_one(
    memory_id: str,
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    try:
        await memories.forget(
            infra_pool(request), principal_id, workspace_id, memory_id
        )
    except Exception as e:
        raise _refusal(e) from None
