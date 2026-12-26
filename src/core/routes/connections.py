# -*- coding: utf-8 -*-
# FILE: src/core/routes/connections.py
"""The organisation's business systems (#267). connections.py does the work.

  GET    /connections                the systems, never their credentials; what
                                     can be asked, and which kinds there are
  POST   /connections                connect one: {name, title, kind, endpoint,
                                     place, database?, user?, ca?, api_key,
                                     key_ends_on?} -> 201. The credential is
                                     tried first; 422 with the reason when it
                                     doesn't work. Nothing may be asked yet
  PUT    /connections/{name}         {title, capabilities, workspaces, enabled}
  PUT    /connections/{name}/access  another credential, with its address
  POST   /connections/{name}/test    ask the system now whether it answers
  DELETE /connections/{name}         forget it, and its credential

Administrators change; operators test; auditors read.
"""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field

import connections
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/connections", tags=["connections"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_operator = identity_access.require_principal("admin", "operator")
_admin = identity_access.require_principal("admin")
_NAME = Path(pattern="^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
MAX_BODY = 100_000


class _Use(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(max_length=100)
    capabilities: list[str] = Field(max_length=100)
    workspaces: Optional[list[str]] = Field(max_length=1000)
    enabled: bool


_STATUS = {
    connections.Invalid: 422,
    connections.Refused: 422,
    connections.Exists: 409,
    connections.NotFound: 404,
    connections.Unavailable: 503,
}


async def _done(work):
    try:
        return await work
    except connections.ConnectionProblem as e:
        raise HTTPException(
            status_code=_STATUS.get(type(e), 503), detail=str(e)
        ) from None


_ACCESS = {"kind", "endpoint", "database", "user", "ca", "api_key", "key_ends_on"}


async def _with_credential(request: Request, known: set[str]) -> dict:
    """The body, read here and not by FastAPI: its answer to a body that isn't
    valid repeats it, and this one holds a credential."""
    read = bytearray()
    async for piece in request.stream():
        read += piece
        if len(read) > MAX_BODY:
            raise HTTPException(status_code=413, detail="the body is too long")
    try:
        body = json.loads(bytes(read))
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="the body must be a JSON object")
    if set(body) - known:
        raise HTTPException(
            status_code=422, detail=f"only these fields: {', '.join(sorted(known))}"
        )
    return body


@router.get("")
async def read_all(request: Request, caller: identity_access.Caller = Depends(_reader)):
    pool = infra_pool(request)
    found = await connections.listed(pool)
    names = await tenancy.names_of(pool, {c["changed_by"] for c in found})
    for c in found:
        c["changed_by_name"] = names.get(c["changed_by"])
    of = {w for c in found for w in c["workspaces"] or ()}
    can, problem = await connections.what_can_be_asked()

    def may(*roles):
        return caller.kind != "principal" or identity_access.has_role(
            caller.roles, roles
        )

    return {
        "connections": found,
        "workspace_names": await tenancy.workspace_names(pool, of),
        "may_change": may("admin"),
        "may_test": may("admin", "operator"),
        "problem": problem,
        **can,
    }


@router.post("", status_code=201)
async def connect(request: Request, caller: identity_access.Caller = Depends(_admin)):
    spec = await _with_credential(request, _ACCESS | {"name", "title", "place"})
    return await _done(
        connections.add(infra_pool(request), spec, changed_by=caller.changed_by)
    )


@router.put("/{name}")
async def change(
    body: _Use,
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_admin),
):
    return await _done(
        connections.change(
            infra_pool(request), name, body.model_dump(), changed_by=caller.changed_by
        )
    )


@router.put("/{name}/access")
async def renew(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_admin),
):
    spec = await _with_credential(request, _ACCESS)
    return await _done(
        connections.renew(infra_pool(request), name, spec, changed_by=caller.changed_by)
    )


@router.post("/{name}/test")
async def test(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_operator),
):
    return await _done(connections.test(infra_pool(request), name))


@router.delete("/{name}", status_code=204)
async def disconnect(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_admin),
):
    await _done(
        connections.remove(infra_pool(request), name, changed_by=caller.changed_by)
    )
