# -*- coding: utf-8 -*-
# FILE: src/core/routes/documents.py
"""The text of a document (#281). documents.py does the work.

  POST /documents/read?name=report.docx   the document as the body, as it is

The answer has the text in parts, each with its page (or slide, or sheet) and
the heading above it. Nothing is stored. For signed-in people and for services
with the service key; application keys don't work here.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.requests import ClientDisconnect

import documents
import settings
from identity import access as identity_access
from routes._shared import infra_pool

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
