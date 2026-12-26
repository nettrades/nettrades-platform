# -*- coding: utf-8 -*-
# FILE: src/core/routes/first_page.py
"""What people see at the Coordinator's address (#507). first_page.py does the
work.

  GET /first-page          what is chosen, with the page and the logo
                           (readers). ?have=7 answers {"version": 7} alone
                           when that is still the version
  PUT /first-page          change it (admin). What the request leaves out
                           stays; "page": null and "logo": null remove them.
                           With "version", only if nobody changed it since:
                           409. 422 for a wrong value, 413 for too much

The logo is base64, both ways. Readers are the admin, operator and auditor
roles, and the service key, with which the web interface asks; an application
key never works.
"""

import base64
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status

import first_page
import tenancy
from identity import access as identity_access
from routes._shared import infra_pool

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/first-page", tags=["settings"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")

_FIELDS = frozenset(("version", "choice", "name", "welcome", "address", "page", "logo"))


def _unavailable(what: str, e: Exception) -> HTTPException:
    _logger.error("%s: %s", what, type(e).__name__)
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=what)


async def _said(pool, page: dict) -> dict:
    by = page["changed_by"]
    names = await tenancy.names_of(pool, {by} if by else set())
    logo = page["logo"]
    return page | {
        "logo": base64.b64encode(logo).decode() if logo else None,
        "changed_by_name": names.get(by, ""),
    }


async def _body(request: Request) -> dict:
    """Read here and not by FastAPI, because a page can be larger than other
    requests (security/prompt_injection.py, OWN_BODY)."""
    raw = bytearray()
    async for piece in request.stream():
        raw += piece
        if len(raw) > first_page.MAX_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="The files are too large")
    try:
        given = json.loads(raw)
    except ValueError:
        given = None
    if not isinstance(given, dict):
        raise HTTPException(status_code=422, detail="send a JSON object")
    unknown = sorted(set(given) - _FIELDS)
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown: {unknown[0][:40]!r}")
    return given


@router.get("", dependencies=[Depends(_reader)])
async def get_first_page(request: Request, have: Optional[int] = None):
    """What people see at the Coordinator's address."""
    pool = infra_pool(request)
    try:
        page = await first_page.get(pool, have=have)
        return {"version": have} if page is None else await _said(pool, page)
    except Exception as e:
        raise _unavailable("the first page can't be read", e) from None


@router.put("")
async def change_first_page(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Change what people see. Returns it as it is now."""
    given = await _body(request)
    version = given.pop("version", None)
    if version is not None and type(version) is not int:
        raise HTTPException(status_code=422, detail="version must be a whole number")
    pool = infra_pool(request)
    try:
        page = await first_page.change(
            pool, given, changed_by=caller.changed_by, version=version
        )
        return await _said(pool, page)
    except first_page.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except first_page.ChangedMeanwhile as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    except Exception as e:
        raise _unavailable("the first page could not be saved", e) from None
