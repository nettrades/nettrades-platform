# -*- coding: utf-8 -*-
# FILE: src/core/routes/_shared.py
"""Shared helper functions for routes."""

from fastapi import HTTPException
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
