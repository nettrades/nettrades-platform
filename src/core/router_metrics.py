# =============================================================================
# FILE: src/core/router_metrics.py
# PURPOSE:
#   What the router did, as Prometheus metrics on /metrics (#435):
#
#     nettrades_route_seconds                    the router's own time: from
#                                                the checked request to sending
#                                                it to the first engine
#     nettrades_inference_requests_total         by engine and outcome (ok,
#                                                engine_error, interrupted,
#                                                no_placement)
#     nettrades_inference_first_token_seconds    by engine, streamed answers
#     nettrades_inference_duration_seconds       by engine, answers that came
#     nettrades_inference_tokens_total           by engine and kind (prompt,
#                                                completion)
#     nettrades_engine_failures_total            by engine and reason
#     nettrades_inference_failovers_total        requests another engine took
#                                                over after a failure
#     nettrades_engine_requests_in_flight        by engine, now
#     nettrades_engine_resting                   by engine: 1 while it, or a
#                                                model at it, rests
#
#   The engine is a registered provider's name, or "NODEs"; "none" for a
#   request that nothing could serve. There is no label for a model, a person
#   or a key: callers can send any model name, and use per key is in
#   nettrades_inference_request.
#
#   /metrics is read by Prometheus inside the stack only; the gateway does
#   not pass it on.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from prometheus_client import REGISTRY, Counter, Histogram
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

import placement

ROUTE = Histogram(
    "nettrades_route_seconds",
    "The router's own time per request, until it is sent to an engine",
    buckets=(0.0001, 0.00025, 0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1),
)
REQUESTS = Counter(
    "nettrades_inference_requests",
    "Requests to the inference API",
    ["engine", "outcome"],
)
FIRST_TOKEN = Histogram(
    "nettrades_inference_first_token_seconds",
    "Time to the first piece of a streamed answer",
    ["engine"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 15, 30, 60, 120, 300),
)
DURATION = Histogram(
    "nettrades_inference_duration_seconds",
    "Time to the end of an answer",
    ["engine"],
    buckets=(0.25, 0.5, 1, 2, 5, 10, 20, 40, 80, 160, 320, 640),
)
TOKENS = Counter(
    "nettrades_inference_tokens",
    "Tokens read (prompt) and written (completion), as the engines count them",
    ["engine", "kind"],
)
FAILURES = Counter(
    "nettrades_engine_failures",
    "Attempts an engine failed",
    ["engine", "why"],
)
FAILOVERS = Counter(
    "nettrades_inference_failovers",
    "Requests another engine took over after the first one failed",
)


class _Engines(Collector):
    """Requests in flight and resting engines, read when Prometheus asks."""

    def collect(self):
        in_flight = GaugeMetricFamily(
            "nettrades_engine_requests_in_flight",
            "Requests this service has in flight at an engine",
            labels=["engine"],
        )
        resting = GaugeMetricFamily(
            "nettrades_engine_resting",
            "1 while an engine, or a model at it, rests after a failure",
            labels=["engine"],
        )
        for engine, now in placement.stats().engines().items():
            in_flight.add_metric([engine], now["in_flight"])
            resting.add_metric([engine], 1 if now["resting"] else 0)
        yield in_flight
        yield resting


REGISTRY.register(_Engines())


def count(record, seconds: float) -> None:
    """Count a finished request (an inference_api.Record)."""
    engine = placement.NODES if record.placement == "local" else record.provider
    REQUESTS.labels(engine or "none", record.status).inc()
    if record.route_us is not None:
        ROUTE.observe(record.route_us / 1e6)
    if engine is None or record.status != "ok":
        return
    DURATION.labels(engine).observe(seconds)
    if record.first_token_ms is not None:
        FIRST_TOKEN.labels(engine).observe(record.first_token_ms / 1000)
    TOKENS.labels(engine, "prompt").inc(record.prompt_tokens or 0)
    TOKENS.labels(engine, "completion").inc(record.completion_tokens or 0)
