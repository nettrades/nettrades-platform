# -*- coding: utf-8 -*-
# FILE: src/core/routes/documents.py
"""The text of documents, and finding something in them (#281). documents.py
and document_search.py do the work.

  POST /documents/read?name=report.docx   the document as the body, as it is
  POST /documents/search      {"question": "...", "limit": 8}; "file_ids":
                              only in these documents
  GET  /documents/{file_id}   how far an uploaded document is

What /read answers has the text in parts, each with its page (or slide, or
sheet) and the heading above it. Nothing is stored. The other two are about the
documents that were uploaded to a workspace with POST /files, for its members,
as in routes/files.py. For signed-in people and for services with the service
key; application keys don't work here.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import ClientDisconnect

import document_search
import documents
import settings
from identity import access as identity_access
from routes._shared import infra_pool
from routes.files import refusal, workspace_of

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


@router.post("/search")
async def search_documents(
    request: Request, body: Search, workspace_id: str = Depends(workspace_of)
):
    """The passages of the workspace's documents that have most to do with the
    question, the best first."""
    try:
        found = await document_search.search(
            infra_pool(request),
            workspace_id,
            body.question,
            limit=body.limit,
            file_ids=body.file_ids,
        )
    except Exception as e:
        raise refusal(e) from None
    return {"passages": found}


@router.get("/{file_id}")
async def document_state(
    request: Request, file_id: str, workspace_id: str = Depends(workspace_of)
):
    """Whether an uploaded document can be found, and if not, why."""
    try:
        return await document_search.state(infra_pool(request), workspace_id, file_id)
    except Exception as e:
        raise refusal(e) from None
