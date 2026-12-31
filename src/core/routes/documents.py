# -*- coding: utf-8 -*-
# FILE: src/core/routes/documents.py
"""The text of documents, and finding something in them (#281). documents.py
and document_search.py do the work.

  POST /documents/read?name=report.docx   the document as the body, as it is
  POST /documents/search      {"question": "...", "limit": 8}; "file_ids":
                              only in these documents; "project": also in
                              those of one of the person's projects
  GET  /documents             the documents of the workspace, the newest
                              first, each with how far it is; ?limit=1..200,
                              ?before= for the next page, ?project= those of
                              a project
  GET  /documents/{file_id}   how far an uploaded document is

What /read answers has the text in parts, each with its page (or slide, or
sheet) and the heading above it. Nothing is stored. The others are about the
documents that were uploaded to a workspace with POST /files, for its members,
as in routes/files.py. For signed-in people and for services with the service
key; application keys don't work here.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import ClientDisconnect

import document_search
import documents
import files
import settings
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool
from routes.files import in_project, must_be_in, refusal, workspace_of

router = APIRouter(prefix="/documents", tags=["documents"])

_caller = identity_access.require_principal()
_STATUS = {"size": 413, "type": 415, "empty": 422, "unreadable": 422}


@router.post(
    "/read",
    dependencies=[Depends(_caller)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        }
    },
)
async def read_document(request: Request, name: str = Query(max_length=1000)):
    """The text of the document in the body. cut: there was more text than is
    read. without_text: the pages that have none, such as scans."""
    megabytes = await settings.value(infra_pool(request), "files.document_mb")
    try:
        return await documents.read(name, request.stream(), limit=megabytes * 1024**2)
    except documents.Refused as e:
        raise HTTPException(status_code=_STATUS[e.reason], detail=str(e)) from None
    except documents.Unavailable as e:
        raise HTTPException(
            status_code=503, detail=str(e), headers={"Retry-After": "5"}
        ) from None
    except ClientDisconnect:
        raise HTTPException(status_code=400, detail="the upload was cut off") from None


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=document_search.MAX_QUESTION)
    limit: int = Field(8, ge=1, le=document_search.MAX_FOUND)
    file_ids: list[str] | None = Field(None, max_length=1000)
    project: str | None = Field(None, max_length=40)


@router.post("/search")
async def search_documents(
    request: Request,
    body: Search,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """The passages of the workspace's documents that have most to do with the
    question, the best first."""
    pool = infra_pool(request)
    try:
        await must_be_in(pool, caller, workspace_id, body.project)
        found = await document_search.search(
            pool,
            workspace_id,
            body.question,
            limit=body.limit,
            file_ids=body.file_ids,
            person=caller.principal_id,
            project_id=body.project,
        )
    except Exception as e:
        raise refusal(e) from None
    return {"passages": found}


@router.get("")
async def list_documents(
    request: Request,
    limit: int = Query(50, ge=1, le=files.MAX_LIST),
    before: str | None = Query(None, max_length=40),
    project: str | None = in_project,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """The documents of the workspace, or of one project, the newest first.
    state, reason: how far each is, as in GET /documents/{file_id}."""
    pool = infra_pool(request)
    try:
        await must_be_in(pool, caller, workspace_id, project)
        found, following = await files.current().page(
            pool,
            workspace_id,
            kind="document",
            limit=limit,
            before=before,
            person=caller.principal_id,
            project_id=project,
        )
        states = await document_search.states(
            pool,
            workspace_id,
            [f["file_id"] for f in found],
            person=caller.principal_id,
        )
        names = await tenancy.names_of(pool, {f["created_by"] for f in found})
    except Exception as e:
        raise refusal(e) from None
    # One without a state was uploaded before documents were searched.
    unknown = {"state": "failed", "reason": "upload it again to find it"}
    return {
        "documents": [
            {
                **{k: f[k] for k in ("file_id", "name", "size", "created_at")},
                "created_by_name": names.get(f["created_by"], ""),
                **{
                    k: states.get(f["file_id"], unknown).get(k)
                    for k in ("state", "reason", "without_text", "cut", "by_meaning")
                },
            }
            for f in found
        ],
        "next": following,
    }


@router.get("/{file_id}")
async def document_state(
    request: Request,
    file_id: str,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """Whether an uploaded document can be found, and if not, why."""
    try:
        return await document_search.state(
            infra_pool(request), workspace_id, file_id, person=caller.principal_id
        )
    except Exception as e:
        raise refusal(e) from None
