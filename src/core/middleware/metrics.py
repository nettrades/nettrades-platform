# -*- coding: utf-8 -*-
# FILE: src/core/middleware/metrics.py
"""Metrics tracking middleware."""

import time

from prometheus_client import Histogram

# A computer keeps these open until there is a question for it, and while it
# answers (node_work.py). That time says nothing about how fast this service is.
KEPT_OPEN = frozenset({"/nodes/work", "/nodes/work/answer"})

REQUEST_DURATION = Histogram(
    "langgraph_request_duration_seconds", "Time taken to process a LangGraph request"
)


async def metrics_middleware(request, call_next):
    """Middleware that tracks request duration for Prometheus."""
    start = time.time()
    response = await call_next(request)
    if request.scope["path"] not in KEPT_OPEN:
        REQUEST_DURATION.observe(time.time() - start)
    return response
