# -*- coding: utf-8 -*-
# FILE: src/core/routes/service_accounts.py
"""Service accounts: the owners of keys for scripts and machines (#378,
ADR-034, ADR-044).

  GET  /identity/service-accounts?q=night&disabled=false&after=prn_...
        the accounts with their workspaces, the newest first, 20 at a time
        (admin, auditor). "next" is the "after" of the next page
  POST /identity/service-accounts
        {name, workspace_ids?} -> 201 (admin). Without workspaces it is a
        member of the default one. It has no role of the organisation: with
        an application key (POST /application-keys) it uses the public API,
        and it administers nothing.
  POST /identity/service-accounts/{principal_id}/disable
        {reason?} (admin). Revokes its application keys in the same
        transaction. Disabling it again changes nothing. 404 for an unknown
        ID and for a person's.

The service key also works; an application key never does. Every change
writes a tenancy change record that names the caller.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/identity/service-accounts", tags=["identity"])

_reader = identity_access.require_principal("admin", "auditor")
# Every change of an account needs a recent sign-in (#571).
_admin = identity_access.require_principal("admin", recent=True)
WORKSPACES_MAX = 100


class _Create(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=tenancy.SERVICE_ACCOUNT_NAME_MAX)
    workspace_ids: Optional[list[str]] = Field(
        default=None, min_length=1, max_length=WORKSPACES_MAX
    )


class _Disable(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: str = Field(default="", max_length=500)


def _shown(account: dict, names: dict) -> dict:
    by = account["disabled_by"]
    off = account["disabled_at"]
    return {
        **account,
        "created_at": account["created_at"].isoformat(),
        "disabled_at": off.isoformat() if off else None,
        "disabled_by_name": names.get(by, "") if by else None,
    }


async def _body(pool, accounts: list[dict]) -> list[dict]:
    by = [a["disabled_by"] for a in accounts if a["disabled_by"]]
    names = await tenancy.names_of(pool, by)
    return [_shown(a, names) for a in accounts]


@router.get("")
async def find_service_accounts(
    request: Request,
    q: str = Query("", max_length=200),
    disabled: bool = False,
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=100),
    caller: identity_access.Caller = Depends(_reader),
):
    """The service accounts, with their workspaces."""
    pool = infra_pool(request)
    try:
        rows = await tenancy.find_service_accounts(
            pool, q, limit + 1, disabled=disabled, after=after
        )
    except tenancy.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return {
        "service_accounts": await _body(pool, rows[:limit]),
        "next": rows[limit - 1]["principal_id"] if len(rows) > limit else None,
        "may_change": caller.kind != "principal"
        or identity_access.has_role(caller.roles, ("admin",)),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_service_account(
    req: _Create,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Make a service account, for the application keys of a machine."""
    pool = infra_pool(request)
    try:
        account = await tenancy.create_service_account(
            pool,
            req.name,
            workspace_ids=req.workspace_ids,
            changed_by=caller.changed_by,
        )
    except tenancy.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except tenancy.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    return (await _body(pool, [account]))[0]


@router.post("/{principal_id}/disable")
async def disable_service_account(
    principal_id: str,
    request: Request,
    req: Optional[_Disable] = None,
    caller: identity_access.Caller = Depends(_admin),
):
    """Disable a service account and revoke its application keys."""
    pool = infra_pool(request)
    reason = req.reason.strip() if req else ""
    try:
        # Only a service account: this route never disables a person.
        await tenancy.get_service_account(pool, principal_id)
        await tenancy.disable_principal(
            pool,
            principal_id,
            reason=reason or "no reason given",
            changed_by=caller.changed_by,
        )
        account = await tenancy.get_service_account(pool, principal_id)
    except (tenancy.Invalid, tenancy.NotFound):
        raise HTTPException(status_code=404, detail="no such service account") from None
    return (await _body(pool, [account]))[0]
