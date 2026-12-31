# -*- coding: utf-8 -*-
# FILE: src/core/routes/working_hours.py
"""When the organisation works, for administrators (#174). working_hours.py
does the work and says how the hours are written.

  GET /working-hours   the hours, or null when there are none; whether it is
                       one of them now, and when that changes (readers)
  PUT /working-hours   {"hours": {...}}; null: none any more (admin). 422 with
                       the reason for hours that can't be
  GET /working-hours/holidays            the countries whose public holidays
                                         are known, and their parts (readers)
  GET /working-hours/holidays/GB?part=ENG  those of the next twelve months

Readers are the admin, operator and auditor roles. The service key also
works; an application key never does.
"""

import datetime as dt
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict

import tenancy
import working_hours
from identity import access as identity_access
from routes._shared import infra_pool

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/working-hours", tags=["settings"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class _Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hours: Any  # working_hours.validate() says what is wrong with them


def _unavailable(what: str, e: Exception) -> HTTPException:
    _logger.error("%s: %s", what, type(e).__name__)
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=what)


async def _shown(pool, caller: identity_access.Caller) -> dict:
    try:
        row = await working_hours.read(pool)
    except Exception as e:
        raise _unavailable("the working hours can't be read", e) from None
    hours, now = row["hours"], dt.datetime.now(dt.timezone.utc)
    until = hours and working_hours.next_change(hours, now)
    names = await tenancy.names_of(pool, {row["changed_by"]} - {None})
    allowed = caller.kind != "principal" or bool({"owner", "admin"} & set(caller.roles))
    return {
        **row,
        "changed_by_name": names.get(row["changed_by"], ""),
        "working_now": hours and working_hours.working(hours, now),
        "until": until and until.isoformat(),
        "may_change": allowed,
    }


@router.get("")
async def read_working_hours(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """The organisation's working hours, and what is now."""
    return await _shown(infra_pool(request), caller)


@router.get("/holidays", dependencies=[Depends(_reader)])
async def holiday_countries():
    """The countries whose public holidays are known, by their codes, and the
    parts of each that have holidays of their own."""
    return {"countries": working_hours.countries()}


@router.get("/holidays/{country}", dependencies=[Depends(_reader)])
async def next_holidays(country: str, part: Optional[str] = None):
    """The public holidays of the next twelve months there."""
    today = dt.datetime.now(dt.timezone.utc).date()
    try:
        return {"days": working_hours.next_holidays(country, part or None, today)}
    except working_hours.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


@router.put("")
async def change_working_hours(
    req: _Change,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Set the working hours; null takes them away. Big background jobs wait
    until they are over."""
    pool = infra_pool(request)
    try:
        await working_hours.change(pool, req.hours, changed_by=caller.changed_by)
    except working_hours.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except Exception as e:
        raise _unavailable("the working hours could not be saved", e) from None
    return await _shown(pool, caller)
