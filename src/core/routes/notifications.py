# -*- coding: utf-8 -*-
# FILE: src/core/routes/notifications.py
"""The signed-in principal's notifications (#266), from notifications.py.

  GET  /notifications                  newest first; ?unread_only=true,
                                       ?limit=1..200 (default 50)
  POST /notifications/{id}/read        mark one read for this principal
  POST /notifications/read-all         mark everything it can see read

Any signed-in principal may call them; each sees only its own
notifications, its workspaces' and its roles'. A notification belongs to a
person, so the service key and application keys get 403.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

import notifications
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
    rows = await notifications.list_for(
        _pool(request), _principal(caller), unread_only=unread_only, limit=limit
    )
    return {
        "notifications": [notifications.public(r) for r in rows],
        "unread": sum(1 for r in rows if r["read_at"] is None),
    }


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
