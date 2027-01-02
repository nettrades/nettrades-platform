# -*- coding: utf-8 -*-
# FILE: src/core/routes/studio.py
"""Agent Studio: the assistants that people build without code (#288).
assistants.py does the work.

  GET    /studio/assistants                 the person's own and the shared ones
  POST   /studio/assistants                 {"name", "about", "instructions",
                                            "starters", "model", "documents",
                                            "checks", "shared"}
  GET    /studio/assistants/{id}            everything in it; ?version=3
  PUT    /studio/assistants/{id}            a new version. "version" is the one
                                            that the change was made from
  DELETE /studio/assistants/{id}
  PUT    /studio/assistants/{id}/sharing    {"shared": "workspace"} or "private"
  PUT    /studio/assistants/{id}/offer      {"version": 3}: an administrator offers
                                            this version to the whole organisation
  DELETE /studio/assistants/{id}/offer      only its own workspace has it again
  GET    /studio/assistants/{id}/versions
  POST   /studio/assistants/{id}/versions/{n}/restore   {"version": 4}
  POST   /studio/assistants/{id}/versions/{n}/checks/{i}   asks this version its
                                            question i, and says how it went
  GET    /studio/assistants/{id}/file       as a signed file; ?version=3
  POST   /studio/assistants/from-file/look  what is in such a file: the body
  POST   /studio/assistants/from-file       add it; ?keep_model=false

Only for people who are signed in, in one of their workspaces: the one that
X-NETTRADES-Workspace names. A question is put to an assistant with
POST /v1/chat/completions.
"""

import dataclasses
import json
import logging
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import ClientDisconnect

import agent_packages
import assistant_checks
import assistants
import conversations
import files
import grounding
import settings
import workflow_format
import workflow_runs
from identity import access as identity_access
from routes import inference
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
    agent_packages.Invalid: 422,
    agent_packages.NoKey: 503,
    workflow_format.Invalid: 422,
    workflow_format.Unknown: 422,
    workflow_runs.NotFound: 404,
    workflow_runs.Conflict: 409,
}


async def done(work):
    """What the work gives, or the answer for what it raised."""
    try:
        return await work
    except HTTPException:
        raise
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


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


_Lines = Annotated[
    list[Annotated[str, Field(max_length=assistant_checks.MAX_LINE)]],
    Field(max_length=assistant_checks.MAX_LINES),
]


class Check(Body):
    question: str = Field(max_length=2 * assistant_checks.MAX_QUESTION)
    # Each line must be in the answer; "3 months | three months": one of them.
    says: _Lines = []
    # None of these is in the answer.
    never: _Lines = []
    # The answer names a passage of a document, such as [1].
    names_passage: bool = Field(False, strict=True)


class Definition(Body):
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
    # Questions that a new version answers before it is used
    # (assistant_checks.py).
    checks: list[Check] = Field([], max_length=assistant_checks.MAX_CHECKS)


class New(Definition):
    shared: Sharing = "private"


class Changed(Definition):
    version: int = Field(ge=1, strict=True)


class Shared(Body):
    shared: Sharing


class From(Body):
    version: int = Field(ge=1, strict=True)


@router.get("")
async def my_assistants(
    request: Request,
    limit: int = Query(50, ge=1, le=assistants.MAX_LIST),
    before: Optional[str] = Query(None, max_length=40),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """The person's own, the shared ones and those that are offered to everybody
    (offered: which version), the newest first. here says whether one belongs to
    this workspace. next goes into before for the next page."""
    found, following = await done(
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
    made = await done(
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


# -----------------------------------------------------------------------------
# As a file (agent_packages.py)
# -----------------------------------------------------------------------------
_A_FILE = {
    "requestBody": {
        "required": True,
        "content": {
            "application/zip": {"schema": {"type": "string", "format": "binary"}}
        },
    }
}


async def _files_are_allowed(pool) -> None:
    if not await settings.value(pool, "assistants.files"):
        raise HTTPException(
            status_code=403, detail="your administrator has turned these files off"
        )


async def _opened(request: Request) -> agent_packages.Opened:
    """The file in the body, checked."""
    await _files_are_allowed(infra_pool(request))
    read = bytearray()
    try:
        async for piece in request.stream():
            read += piece
            if len(read) > agent_packages.MAX_BYTES:
                raise HTTPException(status_code=413, detail="the file is too large")
    except ClientDisconnect:
        raise HTTPException(status_code=400, detail="the upload was cut off") from None
    opened = agent_packages.open_(bytes(read))
    assistants.checked(opened.definition)
    return opened


@router.post("/from-file/look", openapi_extra=_A_FILE)
async def look_into_a_file(
    request: Request, caller: identity_access.Caller = Depends(person)
):
    """What is in a file, before it is added. Nothing is kept. documents: which
    ones it answered from where it was made (none, all, chosen); they are not in
    the file. from_here: whether this Coordinator signed it, null when that can't
    be said now."""

    async def look():
        opened = await _opened(request)
        return {
            "assistant": opened.definition,
            "documents": opened.documents,
            "key": opened.key,
            "from_here": await agent_packages.is_from_here(opened),
        }

    return await done(look())


@router.post("/from-file", status_code=201, openapi_extra=_A_FILE)
async def add_from_a_file(
    request: Request,
    keep_model: bool = Query(True),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Add the assistant in a file, as a private one of this person. It answers
    from no documents until the person chooses some. keep_model=false: without
    the model that the file names."""

    async def add():
        opened = await _opened(request)
        definition = dict(opened.definition)
        if not keep_model:
            definition["model"] = None
        return await assistants.create(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            definition,
            "private",
            by=caller.changed_by,
            from_file={"sha256": opened.sha256, "key": opened.key},
        )

    return {"assistant_id": await done(add()), "version": 1}


@router.get(
    "/{assistant_id}/file",
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}}},
)
async def assistant_as_a_file(
    assistant_id: str,
    request: Request,
    version: Optional[int] = Query(None, ge=1),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """One version as a signed file, for another Coordinator. It holds the
    instructions, and neither documents nor who built it. The header
    X-NETTRADES-Key has the short form of the key that signed it."""
    pool = infra_pool(request)

    async def save():
        await _files_are_allowed(pool)
        one = await assistants.get(
            pool, caller.principal_id, workspace_id, assistant_id, version
        )
        saved = await agent_packages.save(one)
        await assistants.saved_as_file(
            pool, caller.principal_id, workspace_id, one, by=caller.changed_by
        )
        return saved

    saved = await done(save())
    return Response(
        saved.data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{saved.name}"',
            "Cache-Control": "private, no-store",
            "X-NETTRADES-Key": saved.key,
        },
    )


@router.get("/{assistant_id}")
async def one_assistant(
    assistant_id: str,
    request: Request,
    version: Optional[int] = Query(None, ge=1),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Everything in it, as it is now or in a version. in_use is the version that
    answers, and latest the last one: it is newer while it waits for its checks.
    outcomes, for the owner only: how the last run of each check went."""
    return await done(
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
    """All of it, as a new version. 409 when version isn't the latest one. A
    version with checks waits for them: in_use says so."""
    new = await done(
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
    return {"assistant_id": assistant_id, **new}


@router.delete("/{assistant_id}", status_code=204)
async def delete_an_assistant(
    assistant_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """With all its versions. Its owner does it, or, when it is shared, an
    administrator."""
    await done(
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
    await done(
        assistants.share(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            body.shared,
            by=caller.changed_by,
        )
    )


@router.put("/{assistant_id}/offer", status_code=204)
async def offer_an_assistant_to_everybody(
    assistant_id: str,
    body: From,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Everybody in the organisation can use this version, in every workspace.
    For an administrator; 409 when it isn't the version in use. A later version
    has to be offered again."""
    if not identity_access.has_role(caller.roles, ("admin",)):
        raise HTTPException(
            status_code=403, detail="only an administrator can offer it to everybody"
        )
    await done(
        assistants.offer(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            body.version,
            by=caller.changed_by,
        )
    )


@router.delete("/{assistant_id}/offer", status_code=204)
async def take_an_assistant_back(
    assistant_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Only its own workspace has it from now on. For its owner, and for an
    administrator in every workspace."""
    await done(
        assistants.take_back(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            administrator=identity_access.has_role(caller.roles, ("admin",)),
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
    found = await done(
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
    new = await done(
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
    return {"assistant_id": assistant_id, **new}


# -----------------------------------------------------------------------------
# Checks: a new version is used when all of them have passed
# -----------------------------------------------------------------------------
@router.post("/{assistant_id}/versions/{number}/checks/{check}")
async def run_a_check(
    assistant_id: str,
    number: int,
    check: int,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Asks this version one of its questions, and keeps how it went. One request
    for each check, so nothing is lost when one of them breaks off, and the
    person sees how far it is. When the last one passes, the version is used."""
    pool = infra_pool(request)
    asked = pool, caller.principal_id, workspace_id
    one, wanted = await done(assistants.check_of(*asked, assistant_id, number, check))
    # workspace_of() has checked it: the person may be in more than one.
    asks = dataclasses.replace(caller, workspace_id=workspace_id)
    answer = await inference.answer_of_a_version(
        request, asks, assistant_id, number, wanted["question"]
    )
    if answer.status_code != 200:
        # The model didn't answer, so this says nothing about the assistant.
        return answer
    said = json.loads(answer.body)
    passages = (said.get(grounding.FIELD) or {}).get("sources") or []
    return await done(
        assistants.checked_once(
            *asked,
            one,
            check,
            conversations.answer_of([answer.body])["content"],
            len(passages),
            by=caller.changed_by,
        )
    )
