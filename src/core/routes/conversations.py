# -*- coding: utf-8 -*-
# FILE: src/core/routes/conversations.py
"""A person's conversations (#643). conversations.py does the work, and says
how a question to a model or an agent becomes part of one.

  GET    /conversations                 the last one first; ?limit=1..100,
                                        ?before= for the next page, ?project=
                                        only those in one project
  POST   /conversations                 a new one; {"title": "...",
                                        "project": "prj_..."}
  GET    /conversations/search?text=    the ones with a message that has all
                                        the words
  GET    /conversations/download        all of them, a line of JSON for each
  POST   /conversations/upload          one that a browser kept
  DELETE /conversations?all=true        delete all
  GET    /conversations/rules           how long they are kept, and whether
                                        the person may delete them
  GET    /conversations/{id}            its last messages; ?before= a message
  PATCH  /conversations/{id}            {"title": "..."}; {"show": 7} shows
                                        that version and what follows it
  DELETE /conversations/{id}
  PUT    /conversations/{id}/project    {"project": "prj_..."}; null takes it
                                        out of its project
  GET    /conversations/{id}/download
  GET    /conversations/{id}/messages/{number}         with its files
  PUT    /conversations/{id}/messages/{number}/marks   what the person noted

Only for people who are signed in, and only their own: an administrator, a
service and an application key have no way in here. A new conversation is made
in the workspace that X-NETTRADES-Workspace names.
"""

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import ClientDisconnect

import conversation_access
import conversation_rules
import conversations
import files
import projects
import web_search
from identity import access as identity_access
from routes._shared import infra_pool
from routes.files import workspace_of

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/conversations", tags=["conversations"])

_caller = identity_access.require_principal()


def refusal(e: Exception) -> HTTPException:
    """The answer for what conversations.py raised."""
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, (conversations.NotFound, projects.NotFound)):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, conversations.NotAllowed):
        return HTTPException(status_code=403, detail=str(e))
    if isinstance(e, conversations.OtherWorkspace):
        return HTTPException(status_code=409, detail=str(e))
    if isinstance(e, conversations.Invalid):
        return HTTPException(status_code=422, detail=str(e))
    if isinstance(e, files.file_store.Damaged):
        _logger.error("a conversation can't be read: %s", e)
        return HTTPException(status_code=500, detail=str(e))
    _logger.error("the conversations: %s", type(e).__name__)
    return HTTPException(
        status_code=503, detail="the conversations can't be used right now"
    )


async def conversation_turn(
    pool,
    caller: identity_access.Caller,
    asked: conversations.Asked,
    messages: list,
    *,
    agents: bool = False,
) -> conversations.Turn:
    """Store a question that belongs to a conversation, before anybody is
    asked for the answer."""
    if caller is None or caller.kind != "principal":
        raise HTTPException(
            status_code=403, detail="only a person who is signed in has conversations"
        )
    if pool is None:
        raise HTTPException(status_code=503, detail="Database not configured")
    try:
        return await conversations.begin(
            pool,
            caller.principal_id,
            caller.workspace_id,
            asked,
            messages,
            agents=agents,
        )
    except Exception as e:
        raise refusal(e) from None


async def without_a_record(
    pool, caller: Optional[identity_access.Caller], *, agents: bool = False
) -> None:
    """Refuse a person's question that belongs to no conversation, unless the
    organisation allows chats without a record (conversation_rules.py)."""
    if caller is None or caller.kind != "principal":
        return
    if pool is None:
        raise HTTPException(status_code=503, detail="Database not configured")
    try:
        rules = await conversation_rules.current(pool)
    except Exception as e:
        raise refusal(e) from None
    kind = "agents" if agents else "models"
    if not rules.unrecorded(caller.workspace_id, kind):
        raise HTTPException(
            status_code=403,
            detail="your organisation doesn't allow chats without a record",
        )


def person(caller: identity_access.Caller = Depends(_caller)) -> str:
    if caller.kind != "principal":
        raise HTTPException(
            status_code=403, detail="only a person who is signed in has conversations"
        )
    return caller.principal_id


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class New(_Body):
    title: str = Field(conversations.NEW, max_length=1000)
    project: Optional[str] = Field(None, max_length=40)
    web: bool = False


class InProject(_Body):
    project: Optional[str] = Field(max_length=40)


class Change(_Body):
    title: Optional[str] = Field(None, max_length=1000)
    show: Optional[int] = Field(None, ge=1, le=2**31 - 1)


class Marks(_Body):
    review: Optional[str] = Field(None, max_length=60)
    rating: Optional[bool] = None
    reason: Optional[str] = Field(None, max_length=60)
    example: Optional[bool] = None


@router.get("")
async def list_conversations(
    request: Request,
    limit: int = Query(50, ge=1, le=conversations.MAX_LIST),
    before: Optional[str] = Query(None, max_length=200),
    project: Optional[str] = Query(None, max_length=40),
    principal_id: str = Depends(person),
):
    """The person's own. Also those in a project that they aren't in any more,
    because what they wrote stays theirs."""
    try:
        found, following = await conversations.page(
            infra_pool(request),
            principal_id,
            limit=limit,
            before=before,
            project_id=project,
        )
    except Exception as e:
        raise refusal(e) from None
    return {"conversations": found, "next": following}


@router.get("/web")
async def may_search_the_web(
    request: Request,
    _: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Whether the person can begin a chat that searches the web here."""
    try:
        return {"allowed": await web_search.allowed(infra_pool(request), workspace_id)}
    except Exception as e:
        raise refusal(e) from None


@router.post("", status_code=201)
async def new_conversation(
    request: Request,
    body: New,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    pool = infra_pool(request)
    try:
        if body.project is not None:
            await projects.must_be_in(pool, principal_id, workspace_id, body.project)
        if body.web and not await web_search.allowed(pool, workspace_id):
            raise HTTPException(
                status_code=403,
                detail="searching the web isn't allowed in this workspace",
            )
        return await conversations.create(
            pool, principal_id, workspace_id, body.title, body.project, body.web
        )
    except Exception as e:
        raise refusal(e) from None


@router.delete("")
async def delete_all_conversations(
    request: Request,
    every: bool = Query(alias="all"),
    principal_id: str = Depends(person),
):
    """Delete all of the person's conversations. all=true, so that nobody does
    it by leaving something out."""
    if not every:
        raise HTTPException(status_code=422, detail="say all=true")
    try:
        count = await conversations.delete(infra_pool(request), principal_id)
    except Exception as e:
        raise refusal(e) from None
    return {"deleted": count}


@router.get("/search")
async def search_conversations(
    request: Request,
    text: str = Query(min_length=1, max_length=1000),
    limit: int = Query(20, ge=1, le=conversations.MAX_FOUND),
    principal_id: str = Depends(person),
):
    try:
        found = await conversations.search(
            infra_pool(request), principal_id, text, limit=limit
        )
    except Exception as e:
        raise refusal(e) from None
    return {"found": found}


async def _download(request: Request, principal_id: str, one: Optional[str]):
    try:
        lines = await conversations.download(infra_pool(request), principal_id, one)
    except Exception as e:
        raise refusal(e) from None
    return StreamingResponse(
        lines,
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": 'attachment; filename="conversations.jsonl"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/download", response_class=StreamingResponse)
async def download_all(request: Request, principal_id: str = Depends(person)):
    """Everything that is stored of the person's conversations."""
    return await _download(request, principal_id, None)


@router.post(
    "/upload",
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
    },
)
async def upload_conversation(
    request: Request,
    principal_id: str = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Store a conversation that a browser kept until now: {"title",
    "created_at", "messages": [{"role", "content", "model"}]}."""
    read = bytearray()
    try:
        async for piece in request.stream():
            read += piece
            if len(read) > conversations.UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413, detail="the conversation is too large"
                )
        body = json.loads(read)
    except ClientDisconnect:
        raise HTTPException(status_code=400, detail="the upload was cut off") from None
    except (ValueError, RecursionError):
        raise HTTPException(status_code=422, detail="this is not valid JSON") from None
    try:
        return await conversations.upload(
            infra_pool(request), principal_id, workspace_id, body
        )
    except Exception as e:
        raise refusal(e) from None


@router.get("/rules")
async def rules_of_my_conversations(
    request: Request, principal_id: str = Depends(person)
):
    """For each of the person's workspaces, and for conversations with models
    and with agents: keep_days, delete_days (null: never) and people_delete
    (yes, list: only from their own list, no). reads_others: an administrator
    allowed this person to read some of others (GET /conversation-access/mine)."""
    pool = infra_pool(request)
    try:
        found = await conversations.rules_for(pool, principal_id)
        reads = bool(await conversation_access.those_open(pool, principal_id))
    except Exception as e:
        raise refusal(e) from None
    return {"workspaces": found, "reads_others": reads}


@router.get("/{conversation_id}")
async def one_conversation(
    conversation_id: str,
    request: Request,
    limit: int = Query(conversations.MAX_MESSAGES, ge=1, le=conversations.MAX_MESSAGES),
    before: Optional[int] = Query(None, ge=1, le=2**31 - 1),
    principal_id: str = Depends(person),
):
    try:
        return await conversations.get(
            infra_pool(request),
            principal_id,
            conversation_id,
            limit=limit,
            before=before,
        )
    except Exception as e:
        raise refusal(e) from None


@router.patch("/{conversation_id}", status_code=204)
async def change_conversation(
    conversation_id: str,
    body: Change,
    request: Request,
    principal_id: str = Depends(person),
):
    try:
        await conversations.change(
            infra_pool(request),
            principal_id,
            conversation_id,
            title=body.title,
            show=body.show,
        )
    except Exception as e:
        raise refusal(e) from None


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str, request: Request, principal_id: str = Depends(person)
):
    """Delete a conversation. The person can't open it from then on; how long
    the organisation keeps it, GET /conversations/rules says."""
    try:
        await conversations.delete(infra_pool(request), principal_id, conversation_id)
    except Exception as e:
        raise refusal(e) from None


@router.put("/{conversation_id}/project", status_code=204)
async def put_conversation_into_project(
    conversation_id: str,
    body: InProject,
    request: Request,
    principal_id: str = Depends(person),
):
    """Put a chat into a project of its workspace, or take it out. It counts from
    the next question on. The chat stays the person's own."""
    pool = infra_pool(request)
    try:
        there = await conversations.workspace_of(pool, principal_id, conversation_id)
        if body.project is not None:
            await projects.must_be_in(pool, principal_id, there, body.project)
        await conversations.put_into_project(
            pool, principal_id, conversation_id, body.project
        )
    except Exception as e:
        raise refusal(e) from None


@router.get("/{conversation_id}/download", response_class=StreamingResponse)
async def download_one(
    conversation_id: str, request: Request, principal_id: str = Depends(person)
):
    return await _download(request, principal_id, conversation_id)


@router.get("/{conversation_id}/messages/{number}")
async def one_message(
    conversation_id: str,
    number: int,
    request: Request,
    principal_id: str = Depends(person),
):
    try:
        return await conversations.message(
            infra_pool(request), principal_id, conversation_id, number
        )
    except Exception as e:
        raise refusal(e) from None


@router.put("/{conversation_id}/messages/{number}/marks", status_code=204)
async def mark_message(
    conversation_id: str,
    number: int,
    body: Marks,
    request: Request,
    principal_id: str = Depends(person),
):
    try:
        await conversations.mark(
            infra_pool(request),
            principal_id,
            conversation_id,
            number,
            body.model_dump(exclude_unset=True),
        )
    except Exception as e:
        raise refusal(e) from None
