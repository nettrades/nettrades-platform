# -*- coding: utf-8 -*-
# FILE: src/core/routes/application_keys.py
"""Application keys for the public API (#179, #272, ADR-044).

  GET  /application-keys?q=report&ended=false&mine=false&after=key_...
        the caller's keys; an administrator or auditor sees every key, or with
        mine=true their own. The newest first, 20 at a time. "next" is the
        "after" of the next page
  POST /application-keys
        {name, scopes, ...} -> 201 with the key, which is in this answer only
  POST /application-keys/{key_id}/revoke
        {reason?}: the key's owner or an administrator. It can't be undone

A person makes keys for themselves, unless an administrator has turned that off
(setting keys.people_may_make). A key for a machine belongs to a service
account, made by an administrator (principal_id names it).

These routes need somebody who is signed in, or the service key. An application
key never manages keys (403).
"""

import os
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import application_keys
import settings
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/application-keys", tags=["identity"])

_signed_in = identity_access.require_principal()
# Making a key and stopping one need a recent sign-in (#571).
_confirmed = identity_access.require_principal(recent=True)


class _Create(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=application_keys.MAX_NAME)
    scopes: list[
        Literal["inference", "models:read", "agents", "review", "mcp", "documents:read"]
    ] = Field(min_length=1, max_length=len(application_keys.SCOPES))
    workspace_id: Optional[str] = None
    principal_id: Optional[str] = None
    expires_in_days: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_DAYS
    )
    quota_per_minute: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_PER_MINUTE
    )
    quota_per_day: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_PER_DAY
    )
    # For each visitor of a website that asks with this key (#843).
    visitor_per_minute: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_PER_MINUTE
    )
    visitor_per_day: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_PER_DAY
    )


class _Revoke(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: str = Field(default="", max_length=500)


def _administers(caller: identity_access.Caller) -> bool:
    """The service key, the development opt-out, or an administrator."""
    return caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )


async def _may_make(pool, caller: identity_access.Caller) -> bool:
    return _administers(caller) or bool(
        await settings.value(pool, "keys.people_may_make")
    )


@router.get("")
async def find_application_keys(
    request: Request,
    q: str = Query("", max_length=200),
    ended: bool = False,
    mine: bool = False,
    principal_id: Optional[str] = None,
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=application_keys.MAX_FOUND),
    caller: identity_access.Caller = Depends(_signed_in),
):
    """The keys that the caller may see, those in use or those that ended."""
    sees_all = _administers(caller) or identity_access.has_role(
        caller.roles, ("auditor",)
    )
    if mine or not sees_all:
        if principal_id not in (None, caller.principal_id):
            raise HTTPException(status_code=403, detail="you can list only your keys")
        if caller.principal_id is None:
            raise HTTPException(status_code=422, detail="the service key has no keys")
        principal_id = caller.principal_id
    pool = infra_pool(request)
    try:
        rows = await application_keys.find(
            pool, q, limit + 1, principal_id=principal_id, ended=ended, after=after
        )
    except tenancy.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    by = {r["revoked_by"] for r in rows if r["revoked_by"].startswith("prn_")}
    names = await tenancy.names_of(pool, sorted(by))
    web = os.environ.get("NETTRADES_WEB_URL", "").strip().rstrip("/")
    return {
        "keys": [
            {
                **application_keys.public({k: v for k, v in r.items() if k != "many"}),
                "revoked_by_name": names.get(r["revoked_by"]),
            }
            for r in rows[:limit]
        ],
        "many": any(r["many"] for r in rows),
        "next": rows[limit - 1]["key_id"] if len(rows) > limit else None,
        # What the caller may do here, for a screen.
        "may_make": await _may_make(pool, caller),
        "administers": _administers(caller),
        "max_days": await settings.value(pool, "keys.max_days"),
        # Where a program sends its requests.
        "base_url": f"{web}/api/v1" if web else None,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_application_key(
    req: _Create,
    request: Request,
    caller: identity_access.Caller = Depends(_confirmed),
):
    """Make a key. It is in this answer only."""
    pool = infra_pool(request)
    owner = req.principal_id or caller.principal_id
    if owner is None:
        raise HTTPException(
            status_code=422,
            detail="principal_id is needed: name the service account the key is for",
        )
    if owner != caller.principal_id:
        # Only an administrator makes a key for someone else, and only for a
        # service account: a person's key is made by that person.
        if not _administers(caller):
            raise HTTPException(
                status_code=403, detail="only an administrator makes keys for others"
            )
        try:
            target = await tenancy.resolve_principal(pool, owner)
        except tenancy.Invalid as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        if target is None:
            raise HTTPException(status_code=404, detail=f"no principal {owner}")
        if target["kind"] != "service_account":
            raise HTTPException(
                status_code=403,
                detail="a key for a person is made by that person; keys for "
                "machines belong to a service account",
            )
    elif not await _may_make(pool, caller):
        raise HTTPException(
            status_code=403, detail="only administrators make API keys here"
        )
    try:
        key, record = await application_keys.create(
            pool,
            principal_id=owner,
            workspace_id=req.workspace_id,
            name=req.name,
            scopes=list(req.scopes),
            expires_in_days=req.expires_in_days,
            quota_per_minute=req.quota_per_minute,
            quota_per_day=req.quota_per_day,
            visitor_per_minute=req.visitor_per_minute,
            visitor_per_day=req.visitor_per_day,
            created_by=caller.changed_by,
        )
    except (application_keys.Invalid, tenancy.Invalid) as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except application_keys.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    # Shown once; the Coordinator keeps only its hash.
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content={**application_keys.public(record), "key": key},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/{key_id}/revoke")
async def revoke_application_key(
    key_id: str,
    request: Request,
    req: Optional[_Revoke] = None,
    caller: identity_access.Caller = Depends(_confirmed),
):
    """Revoke a key. It stops at once, for good."""
    owner = None if _administers(caller) else caller.principal_id
    try:
        row = await application_keys.revoke(
            infra_pool(request),
            key_id,
            reason=req.reason if req else "",
            changed_by=caller.changed_by,
            owner=owner,
        )
    except (application_keys.NotFound, tenancy.Invalid):
        raise HTTPException(status_code=404, detail="no such application key") from None
    except application_keys.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return application_keys.public(row)
