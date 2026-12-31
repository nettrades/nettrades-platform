# -*- coding: utf-8 -*-
# FILE: src/core/routes/_shared.py
"""Shared helper functions for routes."""

import json
import logging

from fastapi import HTTPException, Request, status
from prometheus_client import Counter

import placement

logger = logging.getLogger(__name__)

CLUSTER_RECOVERY_RETRY_AFTER_SECONDS = 30

REQUEST_COUNT = Counter(
    "langgraph_requests_total",
    "Total number of requests processed by the LangGraph agent",
    ["intent"],
)


def get_graph(app):
    """Get the compiled LangGraph from app state."""
    ml_models = getattr(app.state, "ml_models", {})
    return ml_models.get("graph")


def no_answer(e: Exception) -> HTTPException:
    """What a route for the agents answers when they gave none (#886).

    503 with the reason and the time to try again when nothing may answer now
    (placement.NoPlacement), also when the RPC cluster that a conversation runs
    on is away for a moment (ClusterRecovering). 404 for a model that isn't
    here: asking again doesn't help. 500 for anything else: what
    went wrong can name computers inside the network, so it is in the log."""
    if isinstance(e, placement.ModelNotFound):
        return HTTPException(status_code=404, detail=str(e))
    if isinstance(e, placement.NoPlacement):
        logger.warning("The agents can't be answered now: %s", e)
        wait = {"Retry-After": str(CLUSTER_RECOVERY_RETRY_AFTER_SECONDS)}
        return HTTPException(status_code=503, detail=str(e), headers=wait)
    logger.error("The agents gave no answer: %s: %r", type(e).__name__, e, exc_info=e)
    return HTTPException(status_code=500, detail="the agents could not finish it")


def record_metrics(intent: str):
    """Record request metrics."""
    REQUEST_COUNT.labels(intent=intent).inc()


def infra_pool(request: Request):
    """The nettrades_infra pool, or 503 while the database is not up."""
    pools = getattr(request.app.state, "db", None)
    pool = pools.infra if pools is not None else None
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="nettrades_infra is not available yet",
        )
    return pool


# With a certificate next to the credential.
MAX_SECRET_BODY = 100_000


async def body_with_secret(request: Request, known: set[str]) -> dict:
    """The body, read here and not by FastAPI: its answer to a body that isn't
    valid repeats it, and this one holds a credential."""
    read = bytearray()
    async for piece in request.stream():
        read += piece
        if len(read) > MAX_SECRET_BODY:
            raise HTTPException(status_code=413, detail="the body is too long")
    try:
        body = json.loads(bytes(read))
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="the body must be a JSON object")
    if set(body) - known:
        raise HTTPException(
            status_code=422, detail=f"only these fields: {', '.join(sorted(known))}"
        )
    return body
