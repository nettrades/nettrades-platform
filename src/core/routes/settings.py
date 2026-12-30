# -*- coding: utf-8 -*-
# FILE: src/core/routes/settings.py
"""How the platform behaves, for administrators (#277). settings.py does the
work.

  GET /settings         every setting: what it does, its value, its default
                        and its limits, and who changed it last (readers)
  PUT /settings/{key}   {"value": 180}; null: the default again (admin). 422
                        for a value outside the limits, 404 for a setting
                        that there isn't

Readers are the admin, operator and auditor roles. The service key also
works; an application key never does.
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict

import settings
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class _Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Any  # settings.py knows its kind and limits


def _unavailable(what: str, e: Exception) -> HTTPException:
    _logger.error("%s: %s", what, type(e).__name__)
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=what)


async def _all(pool) -> dict:
    try:
        found = await settings.overview(pool)
    except Exception as e:
        raise _unavailable("the settings can't be read", e) from None
    by = {s["changed_by"] for s in found if s["changed_by"]}
    names = await tenancy.names_of(pool, by)
    return {
        "settings": [
            s | {"changed_by_name": names.get(s["changed_by"], "")} for s in found
        ]
    }


@router.get("", dependencies=[Depends(_reader)])
async def list_settings(request: Request):
    """Every setting, with its value, default and limits."""
    return await _all(infra_pool(request))


@router.put("/{key}")
async def change_setting(
    key: str,
    req: _Change,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Change a setting; null is its default. Returns all of them."""
    pool = infra_pool(request)
    if key == identity_access.RECENT:
        await identity_access.require_recent_sign_in(request, pool)
    try:
        await settings.change(pool, key, req.value, changed_by=caller.changed_by)
    except settings.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except settings.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except Exception as e:
        raise _unavailable("the setting could not be saved", e) from None
    return await _all(pool)
