# -*- coding: utf-8 -*-
# FILE: src/core/routes/health.py
"""Health check endpoint."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import db

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check():
    """
    Liveness probe: the process is up and answering. Always 200.

    Use /ready to know whether it can serve (its databases answer).
    """
    return {"status": "ok", "service": "langgraph"}


@router.get("/ready")
async def readiness_check(request: Request):
    """
    Readiness probe: both of the control plane's own databases answer
    (nettrades_infra and checkpoints, issue #23). Odoo is not required.
    503 when either is unavailable. The endpoint is public, so it reports
    only "ok" or "unavailable" per database, never connection details.
    """
    databases = await db.check_pools(getattr(request.app.state, "db", None))
    listener = getattr(request.app.state, "change_listener", None)
    heard = listener is not None and listener.listening
    ok = all(v == "ok" for v in databases.values())
    return JSONResponse(
        status_code=200 if ok else 503,
        content={
            "status": "ok" if ok else "degraded",
            "service": "langgraph",
            "databases": databases,
            # Whether changes made on another replica arrive at once. When
            # not, they arrive when the settings are read again, so this
            # replica is ready all the same.
            "changes": "listening" if heard else "reconnecting",
        },
    )
