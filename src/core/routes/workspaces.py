# -*- coding: utf-8 -*-
# FILE: src/core/routes/workspaces.py
"""The workspaces and who is in them (#272, ADR-044 decision 3).

  GET    /workspaces?q=res&archived=false&after=wsp_...
          by name, 20 at a time. "next" is the "after" of the next page
  POST   /workspaces                       {name} -> 201 (admin)
  PUT    /workspaces/{id}                  {name} (admin)
  POST   /workspaces/{id}/archive          (admin)
  POST   /workspaces/{id}/restore          (admin)
  PUT    /workspaces/{id}/memory           {allowed}: whether people may have a
                                           memory there (admin)
  GET    /workspaces/{id}/members?q=&after=
  GET    /workspaces/{id}/candidates?q=ada people who can be added, by at least
                                           two letters of the name or address
  PUT    /workspaces/{id}/members/{person} {role}: admin or member
  DELETE /workspaces/{id}/members/{person} -> 204. Their application keys for
                                           this workspace are revoked

An administrator of the organisation manages every workspace, and an auditor
reads them all. The administrator of a workspace manages the members of that
workspace and nothing else: for everybody else the other workspaces are not
there (404).
"""

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

import tenancy
import workspaces
from identity import access as identity_access
from identity import people
from routes._shared import infra_pool

router = APIRouter(prefix="/workspaces", tags=["identity"])

_signed_in = identity_access.require_principal()
_admin = identity_access.require_principal("admin")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Name(_Strict):
    name: str = Field(min_length=1, max_length=200)


class _Memory(_Strict):
    allowed: bool


class _Role(_Strict):
    role: Literal["admin", "member"]


# -----------------------------------------------------------------------------
# Who may do what
# -----------------------------------------------------------------------------
def _everywhere(caller: identity_access.Caller, *roles: str) -> bool:
    return caller.kind != "principal" or identity_access.has_role(caller.roles, roles)


def _manager(caller: identity_access.Caller, workspace_id: str) -> None:
    if not (_everywhere(caller, "admin") or workspace_id in caller.administers):
        raise HTTPException(status_code=404, detail="no such workspace")


def _reader(caller: identity_access.Caller, workspace_id: str) -> None:
    if not _everywhere(caller, "auditor"):
        _manager(caller, workspace_id)


def _refusal(e: tenancy.TenancyError) -> HTTPException:
    code = 404 if isinstance(e, tenancy.NotFound) else 422
    return HTTPException(status_code=code, detail=str(e))


def _plain(row: dict) -> dict:
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


# -----------------------------------------------------------------------------
# The workspaces
# -----------------------------------------------------------------------------
@router.get("")
async def find_workspaces(
    request: Request,
    q: str = Query("", max_length=200),
    archived: bool = False,
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=workspaces.MAX_FOUND),
    caller: identity_access.Caller = Depends(_signed_in),
):
    """The workspaces that the caller manages, or may read."""
    everywhere = _everywhere(caller, "admin", "auditor")
    try:
        rows = await workspaces.find(
            infra_pool(request),
            q,
            limit + 1,
            archived=archived,
            after=after,
            only=None if everywhere else caller.administers,
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return {
        "workspaces": [_plain(r) for r in rows[:limit]],
        "next": rows[limit - 1]["workspace_id"] if len(rows) > limit else None,
        "count_max": workspaces.COUNT_MAX,
        # What the caller may do here, for a screen.
        "me": caller.principal_id,
        "may_change": _everywhere(caller, "admin"),
        "administers": list(caller.administers),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_workspace(
    req: _Name, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Make a workspace. Nobody is in it yet."""
    pool = infra_pool(request)
    try:
        made = await tenancy.create_workspace(
            pool, req.name, changed_by=caller.changed_by
        )
        return _plain(await workspaces.get(pool, made["workspace_id"]))
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.put("/{workspace_id}")
async def rename_workspace(
    workspace_id: str,
    req: _Name,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Give a workspace another name."""
    pool = infra_pool(request)
    try:
        await workspaces.get(pool, workspace_id)
        await workspaces.rename(
            pool, workspace_id, req.name, changed_by=caller.changed_by
        )
        return _plain(await workspaces.get(pool, workspace_id))
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.post("/{workspace_id}/{action}")
async def archive_or_restore(
    workspace_id: str,
    action: Literal["archive", "restore"],
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Put a workspace away with everything in it, or bring it back."""
    pool = infra_pool(request)
    do = workspaces.archive if action == "archive" else workspaces.restore
    try:
        await workspaces.get(pool, workspace_id)
        await do(pool, workspace_id, changed_by=caller.changed_by)
        return _plain(await workspaces.get(pool, workspace_id))
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.put("/{workspace_id}/memory")
async def allow_memory(
    workspace_id: str,
    req: _Memory,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Whether the people of a workspace may have a memory there (#282). Each
    of them still turns their own on."""
    pool = infra_pool(request)
    try:
        await workspaces.get(pool, workspace_id)
        await workspaces.allow_memory(
            pool, workspace_id, req.allowed, changed_by=caller.changed_by
        )
        return _plain(await workspaces.get(pool, workspace_id))
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


# -----------------------------------------------------------------------------
# Their members
# -----------------------------------------------------------------------------
def _person(row: dict) -> dict:
    """What a workspace's administrator sees of a person."""
    return {k: row[k] for k in ("principal_id", "name", "email", "workspace_role")}


@router.get("/{workspace_id}/members")
async def list_members(
    workspace_id: str,
    request: Request,
    q: str = Query("", max_length=200),
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=people.MAX_FOUND),
    caller: identity_access.Caller = Depends(_signed_in),
):
    """The people in a workspace, by name."""
    _reader(caller, workspace_id)
    pool = infra_pool(request)
    try:
        await workspaces.get(pool, workspace_id)
        rows = await people.find(
            pool, q, limit + 1, after=after, workspace=workspace_id
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return {
        "members": [_person(r) for r in rows[:limit]],
        "next": rows[limit - 1]["principal_id"] if len(rows) > limit else None,
    }


@router.get("/{workspace_id}/candidates")
async def find_candidates(
    workspace_id: str,
    request: Request,
    q: str = Query(min_length=2, max_length=200),
    caller: identity_access.Caller = Depends(_signed_in),
):
    """Up to 8 people of the organisation, to add one. workspace_role is null
    for those who are not in the workspace."""
    _manager(caller, workspace_id)
    pool = infra_pool(request)
    try:
        await workspaces.get(pool, workspace_id)
        rows = await people.find(pool, q, 8, role_in=workspace_id)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return {"people": [_person(r) for r in rows]}


@router.put("/{workspace_id}/members/{principal_id}")
async def set_member(
    workspace_id: str,
    principal_id: str,
    req: _Role,
    request: Request,
    caller: identity_access.Caller = Depends(_signed_in),
):
    """Add a person, or change what they are in the workspace."""
    _manager(caller, workspace_id)
    pool = infra_pool(request)
    try:
        if (await workspaces.get(pool, workspace_id))["archived_at"]:
            raise tenancy.Invalid("this workspace is archived")
        person = await people.get(pool, principal_id)
        if person["disabled_at"]:
            raise tenancy.Invalid("this person's account is closed")
        await tenancy.add_member(
            pool, workspace_id, principal_id, req.role, changed_by=caller.changed_by
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return _person({**person, "workspace_role": req.role})


@router.delete(
    "/{workspace_id}/members/{principal_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_member(
    workspace_id: str,
    principal_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_signed_in),
):
    """Remove a person from the workspace. What they wrote there stays."""
    _manager(caller, workspace_id)
    pool = infra_pool(request)
    try:
        await people.get(pool, principal_id)
        await tenancy.remove_member(
            pool, workspace_id, principal_id, changed_by=caller.changed_by
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
