# -*- coding: utf-8 -*-
# FILE: src/core/routes/api_description.py
"""What the Coordinator's API can do (#637), for programs and for the page
/api-docs of the web interface (deploy/docker/nettrades-ui/app/api_docs.py).

  GET /openapi.json   every address with what it takes and answers, in the
                      OpenAPI format

The admin, operator and auditor roles may read it, and so may the service key.
Everybody else who is signed in may when an administrator allows it (the
setting "api.description_for_everybody"). An application key never does.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request

import settings
from identity import access as identity_access
from routes._shared import infra_pool

_logger = logging.getLogger(__name__)

router = APIRouter()

READERS = ("admin", "operator", "auditor")
SETTING = "api.description_for_everybody"
_somebody = identity_access.require_principal()


@router.get("/openapi.json", include_in_schema=False)
async def describe(
    request: Request, caller: identity_access.Caller = Depends(_somebody)
):
    """The description of this API."""
    if caller.kind == "principal" and not identity_access.has_role(
        caller.roles, READERS
    ):
        try:
            allowed = await settings.value(infra_pool(request), SETTING)
        except HTTPException:
            raise
        except Exception as e:
            _logger.error("the settings can't be read: %s", type(e).__name__)
            raise HTTPException(
                status_code=503, detail="the settings can't be read"
            ) from None
        if not allowed:
            raise HTTPException(
                status_code=403,
                detail="an administrator can allow this for everybody, in the"
                " settings",
            )
    return request.app.openapi()  # made once, and kept by FastAPI
