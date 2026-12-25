# -*- coding: utf-8 -*-
# FILE: src/core/routes/_shared.py
"""Shared helper functions for routes."""

from fastapi import HTTPException, Request, status
from prometheus_client import Counter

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


def cluster_recovering(e: Exception) -> HTTPException:
    """The answer when the RPC cluster that a conversation runs on is away
    (supervisor.ClusterRecovering): 503 with the time to try again."""
    wait = {"Retry-After": str(CLUSTER_RECOVERY_RETRY_AFTER_SECONDS)}
    return HTTPException(status_code=503, detail=str(e), headers=wait)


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
