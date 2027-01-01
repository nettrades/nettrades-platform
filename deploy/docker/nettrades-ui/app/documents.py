# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/documents.py
# PURPOSE:
#   The page /documents (#281): the documents of a workspace, which the chat
#   can answer from. People add them here, see how far each one is, and delete
#   them. The Coordinator decides who may do what; a file goes there and back
#   piece by piece and is kept nowhere here.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import re
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates

from app import coordinator

router = APIRouter()
templates = Jinja2Templates(
    directory=Path(__file__).resolve().parent.parent / "templates"
)

_FILE = r"fil_[0-9A-Z]{26}"
_WORKSPACE = "X-NETTRADES-Workspace"
PASSED_ON = [
    ("GET", r"identity/me"),  # the person's workspaces
    ("GET", r"documents"),
    ("DELETE", rf"files/{_FILE}"),
]


@router.get("/documents", response_class=HTMLResponse)
async def documents_page(request: Request):
    """The documents of the person's workspaces."""
    user = coordinator.signed_in(request)
    return templates.TemplateResponse(
        request, "documents.html", {"user_name": user["name"]}
    )


# PUT, because no form of another site can send that.
@router.put("/ui/documents/upload")
async def upload(request: Request, name: str, project: str = "") -> Response:
    """Passes a document on to the Coordinator while it arrives. The
    Coordinator knows how large it may be. project: into this project (#281)
    and not for the whole workspace."""
    coordinator.signed_in(request)
    headers = {"Content-Type": "application/octet-stream"}
    for given in (_WORKSPACE, "Content-Length"):
        if request.headers.get(given):
            headers[given] = request.headers[given]
    return await coordinator.relay(
        "POST",
        "/files",
        person=request.state.token,
        headers=headers,
        params={"kind": "document", "name": name}
        | ({"project": project} if project else {}),
        content=request.stream(),
        # Checking and encrypting a large file takes its time.
        timeout=httpx.Timeout(330, connect=5),
    )


@router.get("/ui/documents/content/{file_id}")
async def download(request: Request, file_id: str, workspace: str = "") -> Response:
    """A document, as a download. A link can't have a header, so the
    workspace is in the address."""
    coordinator.signed_in(request)
    if not re.fullmatch(_FILE, file_id):
        raise HTTPException(status_code=404, detail="Not found")
    return await coordinator.relay(
        "GET",
        f"/files/{file_id}/content",
        person=request.state.token,
        headers={_WORKSPACE: workspace} if workspace else None,
    )


@router.api_route(
    "/ui/documents/{path:path}", methods=sorted({m for m, _ in PASSED_ON})
)
async def ask_the_coordinator(path: str, request: Request) -> Response:
    return await coordinator.pass_on(request, path, PASSED_ON, max_body=10_000)
