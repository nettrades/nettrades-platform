# -*- coding: utf-8 -*-
# FILE: src/core/routes/files.py
"""The files of a workspace (#274). files.py does the work.

  POST   /files?kind=document&name=report.pdf   the file as the body, as it
                              is; &keep_days=30 deletes it by itself later
  GET    /files               the newest first; ?kind=, ?limit=1..200,
                              ?before= for the next page
  GET    /files/{id}          what is known about a file
  GET    /files/{id}/content  the file
  DELETE /files/{id}          who uploaded it, or an administrator of the
                              workspace

Every member of a workspace can read its files, and nobody else: also an
administrator of the organisation must be a member. With ?project= a file is
stored in one of the person's projects (projects.py), or the list is that of the
project: only its members see those, and only its managers and who uploaded one
delete it. The addresses with an ID find both kinds. A person with more than
one workspace names it in the header X-NETTRADES-Workspace. A service with the
service key always names it. Application keys don't work here.
"""

import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from psycopg.errors import ForeignKeyViolation
from starlette.requests import ClientDisconnect

import document_search
import file_checks
import files
import projects
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/files", tags=["files"])

_caller = identity_access.require_principal()

# The project that a person names, checked where the file is stored or read.
in_project = Query(None, alias="project", max_length=40)

# The answer to a file that is refused, by its reason.
_STATUS = {"size": 413, "scan_size": 413, "type": 415, "empty": 422, "malware": 422}


async def workspace_of(
    request: Request, caller: identity_access.Caller = Depends(_caller)
) -> str:
    named = request.headers.get(identity_access.WORKSPACE_HEADER, "").strip()
    if caller.principal_id is None:
        if not named:
            raise HTTPException(
                status_code=400,
                detail="name the workspace in the header X-NETTRADES-Workspace",
            )
        return named
    mine = await files.workspaces_of(infra_pool(request), caller.principal_id)
    if named:
        if named not in mine:
            raise HTTPException(status_code=403, detail="not a member of the workspace")
        return named
    if len(mine) == 1:
        return mine[0]
    raise HTTPException(
        status_code=400 if mine else 403,
        detail=(
            "name one of your workspaces in the header X-NETTRADES-Workspace"
            if mine
            else "not a member of any workspace"
        ),
    )


async def must_be_in(
    pool, caller: identity_access.Caller, workspace_id: str, project_id: str | None
) -> None:
    """The caller is a person in this project, or names none. For everybody else
    there is no such project."""
    if project_id is None:
        return
    if caller.principal_id is None:
        raise files.NotFound("no such project")
    try:
        await projects.must_be_in(pool, caller.principal_id, workspace_id, project_id)
    except projects.NotFound as e:
        raise files.NotFound(str(e)) from None


def refusal(e: Exception) -> HTTPException:
    """The answer for what files.py raised."""
    if isinstance(e, files.Refused):
        return HTTPException(status_code=_STATUS[e.reason], detail=str(e))
    if isinstance(e, ForeignKeyViolation):  # a service named one that isn't there
        return HTTPException(status_code=404, detail="no such workspace")
    if isinstance(e, files.NotFound):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, files.NotAllowed):
        return HTTPException(status_code=403, detail=str(e))
    if isinstance(e, files.NoRoom):
        return HTTPException(status_code=409, detail=str(e))
    if isinstance(e, (files.Invalid, tenancy.Invalid)):
        return HTTPException(status_code=422, detail=str(e))
    if isinstance(e, files.file_store.Damaged):
        _logger.error("a file can't be read: %s", e)
        return HTTPException(status_code=500, detail=str(e))
    if isinstance(e, (files.StoreError, file_checks.ScannerUnavailable)):
        _logger.error("the file store: %s", e)
        return HTTPException(status_code=503, detail=str(e))
    if isinstance(e, TimeoutError):
        return HTTPException(status_code=408, detail="the upload took too long")
    if isinstance(e, ClientDisconnect):
        return HTTPException(status_code=400, detail="the upload was cut off")
    _logger.error("the file store: %s", type(e).__name__)
    return HTTPException(status_code=503, detail="the file store can't be used now")


@router.post(
    "",
    status_code=201,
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
async def upload_file(
    request: Request,
    kind: str = Query(max_length=40),
    name: str = Query(max_length=1000),
    keep_days: int | None = Query(None, ge=1, le=files.MAX_KEEP_DAYS),
    project: str | None = in_project,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """Store the body as a file. Its type is found from its content."""
    declared = request.headers.get("content-length", "")
    try:
        await must_be_in(infra_pool(request), caller, workspace_id, project)
        stored = await files.current().put(
            infra_pool(request),
            workspace_id,
            kind,
            name,
            request.stream(),
            by=caller.changed_by,
            declared=int(declared) if declared.isdigit() else None,
            keep_days=keep_days,
            person=caller.principal_id,
            project_id=project,
        )
        if kind == "document":
            await document_search.uploaded(infra_pool(request), stored["file_id"])
        return stored
    except HTTPException:
        raise
    except Exception as e:
        raise refusal(e) from None


@router.get("")
async def list_files(
    request: Request,
    kind: str | None = Query(None, max_length=40),
    limit: int = Query(50, ge=1, le=files.MAX_LIST),
    before: str | None = Query(None, max_length=40),
    project: str | None = in_project,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """The files of the workspace, or of one project, the newest first."""
    pool = infra_pool(request)
    try:
        await must_be_in(pool, caller, workspace_id, project)
        found, following = await files.current().page(
            pool,
            workspace_id,
            kind=kind,
            limit=limit,
            before=before,
            person=caller.principal_id,
            project_id=project,
        )
    except Exception as e:
        raise refusal(e) from None
    names = await tenancy.names_of(pool, {f["created_by"] for f in found})
    return {
        "files": [
            f | {"created_by_name": names.get(f["created_by"], "")} for f in found
        ],
        "next": following,
    }


@router.get("/{file_id}")
async def file_details(
    file_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """What is known about a file."""
    try:
        return await files.current().stat(
            infra_pool(request), workspace_id, file_id, person=caller.principal_id
        )
    except Exception as e:
        raise refusal(e) from None


@router.get("/{file_id}/content", response_class=StreamingResponse)
async def download_file(
    file_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """The file, as a download: a browser never shows it as a page."""
    try:
        found, content = await files.current().get(
            infra_pool(request), workspace_id, file_id, person=caller.principal_id
        )
    except Exception as e:
        raise refusal(e) from None
    return StreamingResponse(
        content,
        media_type=found["media_type"],
        headers={
            "Content-Length": str(found["size"]),
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(found["name"], safe=""),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{file_id}", status_code=204)
async def delete_file(
    file_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
    workspace_id: str = Depends(workspace_of),
):
    """Delete a file. Nobody can open it from then on."""
    try:
        await files.current().delete(
            infra_pool(request),
            workspace_id,
            file_id,
            by=caller.changed_by,
            principal_id=caller.principal_id,
        )
    except Exception as e:
        raise refusal(e) from None
