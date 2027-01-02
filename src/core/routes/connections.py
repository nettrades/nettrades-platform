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
  PUT    /connections/{name}         {title, capabilities, workspaces, enabled,
                                     asks_as?}: one credential for all, or that
                                     of "each" person (my_connections.py)
                                     views, of a database: {"report.sales":
                                     {about, columns: [...]}}, all that are open
  GET    /connections/{name}/views   the views of a database that could be
                                     opened; ?q= a part of the name
  PUT    /connections/{name}/access  another credential, with its address
  POST   /connections/{name}/test    ask the system now whether it answers
  DELETE /connections/{name}         forget it, and its credential

Administrators change; operators test; auditors read.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

import connection_steps
import connections
import tenancy
from identity import access as identity_access
from routes._shared import body_with_secret, infra_pool

router = APIRouter(prefix="/connections", tags=["connections"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_operator = identity_access.require_principal("admin", "operator")
# A connection holds a secret of a business system (#571).
_admin = identity_access.require_principal("admin", recent=True)
_opener = identity_access.require_principal("admin")
_NAME = Path(pattern="^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


class _View(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    about: str = Field(default="", max_length=300)
    columns: list[str] = Field(min_length=1, max_length=100)


class _Use(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(max_length=100)
    capabilities: list[str] = Field(max_length=100)
    workspaces: Optional[list[str]] = Field(max_length=1000)
    enabled: bool
    # Left out: as it is.
    asks_as: Optional[Literal["one", "each"]] = None
    views: Optional[dict[str, _View]] = None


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


@router.get("")
async def read_all(request: Request, caller: identity_access.Caller = Depends(_reader)):
    pool = infra_pool(request)
    found = await connections.listed(pool)
    names = await tenancy.names_of(pool, {c["changed_by"] for c in found})
    for c in found:
        c["changed_by_name"] = names.get(c["changed_by"])
        c["problem"] = connection_steps.problem(c["last_test_step"])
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
    spec = await body_with_secret(request, _ACCESS | {"name", "title", "place"})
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


@router.get("/{name}/views")
async def views(
    request: Request,
    name: str = _NAME,
    q: str = Query(default="", max_length=100),
    caller: identity_access.Caller = Depends(_opener),
):
    return await _done(
        connections.views(infra_pool(request), name, q, by=caller.changed_by)
    )


@router.put("/{name}/access")
async def renew(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_admin),
):
    spec = await body_with_secret(request, _ACCESS)
    return await _done(
        connections.renew(infra_pool(request), name, spec, changed_by=caller.changed_by)
    )


@router.post("/{name}/test")
async def test(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_operator),
):
    row = await _done(connections.test(infra_pool(request), name))
    return row | {"problem": connection_steps.problem(row["last_test_step"])}


@router.delete("/{name}", status_code=204)
async def disconnect(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_admin),
):
    await _done(
        connections.remove(infra_pool(request), name, changed_by=caller.changed_by)
    )
