# -*- coding: utf-8 -*-
# FILE: src/core/routes/groups.py
"""Groups for departments, for the administration (#842, ADR-034; the rules are
in groups.py).

  GET    /groups?q=&after=                    by name, with what each opens
  POST   /groups                              {name}: opens nothing yet
  PUT    /groups/{id}                         {name}
  DELETE /groups/{id}                         -> 204. What it opened closes
  GET    /groups/{id}/people?q=&after=
  PUT    /groups/{id}/workspaces/{workspace}  the group opens it -> 204
  DELETE /groups/{id}/workspaces/{workspace}  -> 204
  GET    /identity/people/{id}/access         what somebody can open, and why
  PUT    /identity/people/{id}/groups         {groups: [id]}: these and no
                                              others, so changing the department
                                              is one step

An administrator changes them, and an auditor reads them. Whoever loses a
workspace loses their application keys for it too.
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

import groups
import tenancy
from identity import access as identity_access
from identity import people
from routes._shared import infra_pool

router = APIRouter(tags=["identity"])

_reader = identity_access.require_principal("admin", "auditor")
_admin = identity_access.require_principal("admin")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Name(_Strict):
    name: str = Field(min_length=1, max_length=200)


class _Groups(_Strict):
    groups: list[str] = Field(max_length=groups.MOST)


def _refusal(e: tenancy.TenancyError) -> HTTPException:
    for kind, code in ((tenancy.NotFound, 404), (tenancy.Exists, 409)):
        if isinstance(e, kind):
            return HTTPException(status_code=code, detail=str(e))
    return HTTPException(status_code=422, detail=str(e))


def _plain(row: dict) -> dict:
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


# -----------------------------------------------------------------------------
# The groups
# -----------------------------------------------------------------------------
@router.get("/groups")
async def find_groups(
    request: Request,
    q: str = Query("", max_length=200),
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=groups.MAX_FOUND),
    caller: identity_access.Caller = Depends(_reader),
):
    """The groups, by name, with how many people are in each and what it opens."""
    try:
        rows = await groups.find(infra_pool(request), q, limit + 1, after=after)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return {
        "groups": [_plain(r) for r in rows[:limit]],
        "next": rows[limit - 1]["group_id"] if len(rows) > limit else None,
        "count_max": groups.COUNT_MAX,
        "may_change": caller.kind != "principal"
        or identity_access.has_role(caller.roles, ("admin",)),
    }


@router.post("/groups", status_code=status.HTTP_201_CREATED)
async def create_group(
    req: _Name, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Make a group. Nobody is in it, and it opens nothing yet."""
    try:
        return _plain(
            await groups.create(
                infra_pool(request), req.name, changed_by=caller.changed_by
            )
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.put("/groups/{group_id}")
async def rename_group(
    group_id: str,
    req: _Name,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Give a group another name."""
    pool = infra_pool(request)
    try:
        await groups.rename(pool, group_id, req.name, changed_by=caller.changed_by)
        return _plain(await groups.get(pool, group_id))
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    group_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Remove a group. Its people lose what only this group opened."""
    try:
        await groups.delete(infra_pool(request), group_id, changed_by=caller.changed_by)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.get("/groups/{group_id}/people")
async def list_group_people(
    group_id: str,
    request: Request,
    q: str = Query("", max_length=200),
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=people.MAX_FOUND),
    caller: identity_access.Caller = Depends(_reader),
):
    """The people in a group, by name."""
    pool = infra_pool(request)
    try:
        await groups.get(pool, group_id)
        rows = await people.find(pool, q, limit + 1, after=after, group=group_id)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return {
        "people": [
            {k: r[k] for k in ("principal_id", "name", "email")} for r in rows[:limit]
        ],
        "next": rows[limit - 1]["principal_id"] if len(rows) > limit else None,
    }


@router.put(
    "/groups/{group_id}/workspaces/{workspace_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def open_workspace(
    group_id: str,
    workspace_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """The people of the group are members of the workspace too."""
    try:
        await groups.opens(
            infra_pool(request), group_id, workspace_id, changed_by=caller.changed_by
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.delete(
    "/groups/{group_id}/workspaces/{workspace_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def close_workspace(
    group_id: str,
    workspace_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """The group doesn't open the workspace any more."""
    try:
        await groups.closes(
            infra_pool(request), group_id, workspace_id, changed_by=caller.changed_by
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


# -----------------------------------------------------------------------------
# One person
# -----------------------------------------------------------------------------
@router.get("/identity/people/{principal_id}/access")
async def access_of(
    principal_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_reader),
):
    """What a person can open, and which group each right comes from."""
    pool = infra_pool(request)
    try:
        person = await people.get(pool, principal_id)
        return {
            "name": person["name"],
            "closed": person["disabled_at"] is not None,
            "roles": person["roles"],
            **await groups.access_of(pool, principal_id),
        }
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.put("/identity/people/{principal_id}/groups")
async def set_groups(
    principal_id: str,
    req: _Groups,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """The person is in these groups and no others."""
    pool = infra_pool(request)
    try:
        if (await people.get(pool, principal_id))["disabled_at"] and req.groups:
            raise tenancy.Invalid("this person's account is closed")
        await groups.move(pool, principal_id, req.groups, changed_by=caller.changed_by)
        return await groups.access_of(pool, principal_id)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
