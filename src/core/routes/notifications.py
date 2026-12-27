# -*- coding: utf-8 -*-
# FILE: src/core/routes/notifications.py
"""The signed-in principal's notifications (#266), from notifications.py.

  GET  /notifications                  newest first; ?unread_only=true,
                                       ?limit=1..200 (default 50)
  GET  /notifications/unread           how many are new (at most 100), and in
                                       how many seconds to ask again
  POST /notifications/{id}/read        mark one read for this principal
  POST /notifications/read-all         mark everything it can see read
  GET  /notifications/mail             which kinds also come by e-mail, and to
                                       which address
  PUT  /notifications/mail             {"kinds": [...]}: another choice (#624)

Any signed-in principal may call them; each sees only its own
notifications, its workspaces' and its roles'. A notification belongs to a
person, so the service key and application keys get 403.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

import connections
import mail
import notifications
import settings
from identity import access as identity_access

router = APIRouter(prefix="/notifications", tags=["notifications"])

_signed_in = identity_access.require_principal()


def _pool(request: Request):
    pools = getattr(request.app.state, "db", None)
    pool = pools.infra if pools is not None else None
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="nettrades_infra is not available yet",
        )
    return pool


def _principal(caller: identity_access.Caller) -> str:
    if caller.principal_id is None:
        raise HTTPException(
            status_code=403, detail="notifications belong to a person: sign in"
        )
    return caller.principal_id


@router.get("")
async def list_notifications(
    request: Request,
    unread_only: bool = False,
    limit: int = Query(50, ge=1, le=notifications.MAX_LIST),
    caller: identity_access.Caller = Depends(_signed_in),
):
    pool, who = _pool(request), _principal(caller)
    rows = await notifications.list_for(pool, who, unread_only=unread_only, limit=limit)
    return {
        "notifications": [notifications.public(r) for r in rows],
        "unread": await notifications.unread(pool, who),
    }


@router.get("/unread")
async def count_unread_notifications(
    request: Request, caller: identity_access.Caller = Depends(_signed_in)
):
    """How many are new. Open pages ask this again and again."""
    pool = _pool(request)
    return {
        "unread": await notifications.unread(pool, _principal(caller)),
        "again_in": await settings.value(pool, "notifications.check_seconds"),
    }


class _ByMail(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kinds: list[str] = Field(max_length=100)


@router.get("/mail")
async def what_comes_by_mail(
    request: Request, caller: identity_access.Caller = Depends(_signed_in)
):
    return await mail.choice(_pool(request), _principal(caller), caller.roles)


@router.put("/mail")
async def choose_what_comes_by_mail(
    body: _ByMail,
    request: Request,
    caller: identity_access.Caller = Depends(_signed_in),
):
    pool, who = _pool(request), _principal(caller)
    try:
        await mail.choose(pool, who, body.kinds)
    except connections.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return await mail.choice(pool, who, caller.roles)


@router.post("/read-all")
async def read_all_notifications(
    request: Request, caller: identity_access.Caller = Depends(_signed_in)
):
    marked = await notifications.mark_all_read(_pool(request), _principal(caller))
    return {"marked": marked}


@router.post("/{notification_id}/read")
async def read_notification(
    notification_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_signed_in),
):
    try:
        await notifications.mark_read(
            _pool(request), _principal(caller), notification_id
        )
    except notifications.NotFound:
        raise HTTPException(status_code=404, detail="no such notification") from None
    return {"notification_id": notification_id, "read": True}
