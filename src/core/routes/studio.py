# -*- coding: utf-8 -*-
# FILE: src/core/routes/studio.py
"""Agent Studio: the assistants that people build without code (#288).
assistants.py does the work.

  GET    /studio/assistants                 the person's own and the shared ones
  POST   /studio/assistants                 {"name", "about", "instructions",
                                            "starters", "model", "documents",
                                            "shared"}
  GET    /studio/assistants/{id}            everything in it; ?version=3
  PUT    /studio/assistants/{id}            a new version. "version" is the one
                                            that the change was made from
  DELETE /studio/assistants/{id}
  PUT    /studio/assistants/{id}/sharing    {"shared": "workspace"} or "private"
  GET    /studio/assistants/{id}/versions
  POST   /studio/assistants/{id}/versions/{n}/restore   {"version": 4}

Only for people who are signed in, in one of their workspaces: the one that
X-NETTRADES-Workspace names. A question is put to an assistant with
POST /v1/chat/completions.
"""

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

import assistants
import files
from identity import access as identity_access
from routes._shared import infra_pool
from routes.files import workspace_of

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/studio/assistants", tags=["studio"])

_caller = identity_access.require_principal()
Sharing = Literal["private", "workspace"]


def person(
    caller: identity_access.Caller = Depends(_caller),
) -> identity_access.Caller:
    if caller.kind != "principal":
        raise HTTPException(
            status_code=403, detail="only a person who is signed in has assistants"
        )
    return caller


_REFUSALS = {
    assistants.NotFound: 404,
    assistants.NotYours: 403,
    assistants.Conflict: 409,
    assistants.Invalid: 422,
}


async def _done(work):
    """What the work gives, or the answer for what it raised."""
    try:
        return await work
    except tuple(_REFUSALS) as e:
        raise HTTPException(status_code=_REFUSALS[type(e)], detail=str(e)) from None
    except files.file_store.Damaged as e:
        _logger.error("an assistant can't be read: %s", e)
        raise HTTPException(status_code=500, detail=str(e)) from None
    except Exception as e:
        _logger.error("the assistants: %s", type(e).__name__)
        raise HTTPException(
            status_code=503, detail="the assistants can't be used right now"
        ) from None


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Definition(_Body):
    name: str = Field(max_length=4 * assistants.MAX_NAME)
    about: str = Field("", max_length=4 * assistants.MAX_ABOUT)
    instructions: str = Field(max_length=2 * assistants.MAX_INSTRUCTIONS)
    # Questions that the chat offers to begin with.
    starters: list[str] = Field([], max_length=assistants.MAX_STARTERS)
    # A name from GET /v1/models. Without one the person chooses, or the rules do.
    model: Optional[str] = Field(None, max_length=assistants.MAX_MODEL)
    # {} for all documents of the workspace, {"file_ids": [...]} for these,
    # nothing for none. As in a question (grounding.py).
    documents: Optional[dict] = None


class New(Definition):
    shared: Sharing = "private"


class Changed(Definition):
    version: int = Field(ge=1, strict=True)


class Shared(_Body):
    shared: Sharing


class From(_Body):
    version: int = Field(ge=1, strict=True)


@router.get("")
async def my_assistants(
    request: Request,
    limit: int = Query(50, ge=1, le=assistants.MAX_LIST),
    before: Optional[str] = Query(None, max_length=40),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """The person's own and the shared ones, the newest first. next goes into
    before for the next page."""
    found, following = await _done(
        assistants.page(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            limit=limit,
            before=before,
        )
    )
    return {"assistants": found, "next": following}


@router.post("", status_code=201)
async def build_an_assistant(
    body: New,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    made = await _done(
        assistants.create(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            body.model_dump(exclude={"shared"}),
            body.shared,
            by=caller.changed_by,
        )
    )
    return {"assistant_id": made, "version": 1}


@router.get("/{assistant_id}")
async def one_assistant(
    assistant_id: str,
    request: Request,
    version: Optional[int] = Query(None, ge=1),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Everything in it, as it is now or was in a version. latest is the version
    of now."""
    return await _done(
        assistants.get(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            version,
        )
    )


@router.put("/{assistant_id}")
async def change_an_assistant(
    assistant_id: str,
    body: Changed,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """All of it, as a new version. 409 when version isn't the latest one."""
    new = await _done(
        assistants.change(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            body.model_dump(exclude={"version"}),
            body.version,
            by=caller.changed_by,
        )
    )
    return {"assistant_id": assistant_id, "version": new}


@router.delete("/{assistant_id}", status_code=204)
async def delete_an_assistant(
    assistant_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """With all its versions. Its owner does it, or, when it is shared, an
    administrator."""
    await _done(
        assistants.delete(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            administrator=identity_access.has_role(caller.roles, ("admin",)),
            by=caller.changed_by,
        )
    )


@router.put("/{assistant_id}/sharing", status_code=204)
async def share_an_assistant(
    assistant_id: str,
    body: Shared,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    await _done(
        assistants.share(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            body.shared,
            by=caller.changed_by,
        )
    )


@router.get("/{assistant_id}/versions")
async def versions_of_an_assistant(
    assistant_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    found = await _done(
        assistants.versions(
            infra_pool(request), caller.principal_id, workspace_id, assistant_id
        )
    )
    return {"versions": found}


@router.post("/{assistant_id}/versions/{number}/restore")
async def go_back_to_a_version(
    assistant_id: str,
    number: int,
    body: From,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """What it was in that version, as a new one. body.version is the latest."""
    new = await _done(
        assistants.go_back(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            number,
            body.version,
            by=caller.changed_by,
        )
    )
    return {"assistant_id": assistant_id, "version": new}
