# -*- coding: utf-8 -*-
# FILE: src/core/routes/audit.py
"""What was changed, by whom and when (#275). audit.py does the work.

  GET /audit   the changes of every part of the platform, the newest first.
               Filters: ?domain=, ?target=, ?changed_by=, ?since=, ?until=
               (times with a time zone). ?limit=1..200 (default 50); the next
               page is ?before=<next of this one>.

Readers are the admin and auditor roles. The service key also works; an
application key never does.
"""

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime

import audit
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

_logger = logging.getLogger(__name__)

router = APIRouter(tags=["audit"])

_reader = identity_access.require_principal("admin", "auditor")


@router.get("/audit", dependencies=[Depends(_reader)])
async def list_changes(
    request: Request,
    domain: Optional[Literal[audit.DOMAINS]] = None,
    target: Optional[str] = Query(default=None, min_length=1, max_length=253),
    changed_by: Optional[str] = Query(default=None, min_length=1, max_length=253),
    since: Optional[AwareDatetime] = None,
    until: Optional[AwareDatetime] = None,
    limit: int = Query(default=50, ge=1, le=audit.MAX_LIST),
    before: Optional[str] = Query(default=None, max_length=400),
):
    """What was changed, by whom and when, the newest first."""
    pool = infra_pool(request)
    try:
        changes, following = await audit.page(
            pool,
            limit=limit,
            before=before,
            domain=domain,
            target=target,
            changed_by=changed_by,
            since=since,
            until=until,
        )
    except audit.BadCursor as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except Exception as e:
        _logger.error("the changes can't be read: %s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="the changes can't be read",
        ) from None
    # The names are those of today. The records themselves only have IDs.
    names = await tenancy.names_of(
        pool, {c[k] for c in changes for k in ("changed_by", "target")}
    )
    return {
        "changes": [
            c
            | {
                "changed_by_name": names[c["changed_by"]],
                "target_name": names[c["target"]],
            }
            for c in changes
        ],
        "next": following,
    }
