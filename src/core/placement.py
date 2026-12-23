# =============================================================================
# FILE: src/core/placement.py
# PURPOSE:
#   Where a general request runs (issue #250, ADR-045): on this Coordinator's
#   NODE replicas, or on a data-centre engine registered with
#   inference_providers (#180).
#
#   The order:
#     1. The previous turn's engine, if the previous turn ran on a registered
#        engine and that engine still qualifies (per-turn affinity: it still
#        holds the conversation's cache).
#     2. The NODEs, when they serve the requested model and the local queue
#        is below its target (NETTRADES_LOCAL_QUEUE_TARGET, default 4
#        requests in flight in this process).
#     3. A registered engine, chosen by inference_providers.choose(): only
#        for its own models, at or below its data-class ceiling, enabled and
#        last tested OK. Registered engines are the organisation's own
#        computing, so they serve in every mode, including 100% Sovereign AI.
#        The marketplace and external APIs are never used here.
#     4. With the NODEs busy and no engine qualifying, the request waits for
#        the NODEs. With no NODE serving the model and no engine qualifying,
#        it fails with NoPlacement, whose message says why (ADR-007).
#
#   Data classes are ADR-037's names. The older names (restricted,
#   confidential, internal, public), an unknown name or no class at all are
#   treated as "network", the most restricted class, so a guess never sends
#   data further than it may go.
#
#   The provider's key: resolve() reads it from OpenBao for this request. It
#   lives only in the Placement object (kept out of repr) and in the chat
#   client built from it, and is sent only to that provider's endpoint.
#   Placement.public() is what goes into the graph state, which is
#   checkpointed: the kind, the provider's name and the model, never the
#   endpoint's key.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import contextlib
import functools
import logging
import os
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import httpx

import inference_providers

_logger = logging.getLogger(__name__)

DEFAULT_QUEUE_TARGET = 4
NETWORK = inference_providers.DATA_CLASSES[0]


class NoPlacement(Exception):
    """No NODE and no registered engine may serve the request; the message
    says why."""


def normalise_data_class(value) -> str:
    """ADR-037's class names pass through; anything else is "network"."""
    if isinstance(value, str) and value in inference_providers.DATA_CLASSES:
        return value
    return NETWORK


# -----------------------------------------------------------------------------
# The local queue
# -----------------------------------------------------------------------------
class LocalQueue:
    """Requests this process has in flight on the NODEs. At ``target`` or
    more, the NODEs count as busy and a qualifying engine takes the next
    request. The count is per process: each replica of the service measures
    its own load."""

    def __init__(self, target: int = DEFAULT_QUEUE_TARGET):
        if not isinstance(target, int) or target < 1:
            raise ValueError("the local queue target must be a positive number")
        self.target = target
        self.in_flight = 0

    @classmethod
    def from_env(cls) -> "LocalQueue":
        raw = os.environ.get("NETTRADES_LOCAL_QUEUE_TARGET", "").strip()
        if not raw:
            return cls()
        try:
            target = int(raw)
        except ValueError:
            target = 0
        if target < 1:
            raise ValueError(
                f"NETTRADES_LOCAL_QUEUE_TARGET must be a positive number, not {raw!r}"
            )
        return cls(target)

    def busy(self) -> bool:
        return self.in_flight >= self.target

    @contextlib.asynccontextmanager
    async def slot(self):
        self.in_flight += 1
        try:
            yield
        finally:
            self.in_flight -= 1


# -----------------------------------------------------------------------------
# The decision
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Placement:
    kind: str  # "local" or "provider"
    model: Optional[str]
    reason: str
    provider: Optional[str] = None
    endpoint: Optional[str] = None
    api_key: Optional[str] = field(default=None, repr=False)

    def public(self) -> dict:
        """What may be stored in the graph state and the logs."""
        return {"kind": self.kind, "provider": self.provider, "model": self.model}


Resolver = Callable[..., Awaitable[dict]]


async def place(
    *,
    model: Optional[str],
    data_class,
    mode: str,
    resolver: Resolver,
    queue: LocalQueue,
    local_models: Optional[set] = None,
    previous: Optional[str] = None,
) -> Placement:
    """Decide where a request runs; see the order in the file header.

    ``local_models`` is the set of models the NODEs serve, or None when they
    serve whatever is asked (no list configured). ``previous`` is the
    previous turn's provider name, or None for a NODE or a first turn.
    """
    data_class = normalise_data_class(data_class)
    model = model or os.environ.get("NETTRADES_DEFAULT_MODEL", "").strip() or None
    local_serves = local_models is None or (model is not None and model in local_models)

    async def engine(reason: str) -> Placement:
        r = await resolver(
            model=model, data_class=data_class, mode=mode, prefer=previous
        )
        return Placement(
            kind="provider",
            model=model,
            reason=reason,
            provider=r["provider"],
            endpoint=r["endpoint"],
            api_key=r["api_key"],
        )

    if model is None:
        # No model is named and none is configured: only the NODEs' own
        # default model can serve, and engines are chosen per model.
        return Placement("local", None, "no model named; the NODEs' default model")

    if previous is not None:
        try:
            p = await engine("the previous turn's engine")
        except inference_providers.NoProvider:
            p = None
        if p is not None and p.provider == previous:
            return p

    if local_serves and not queue.busy():
        return Placement("local", model, "a NODE is free")

    if local_serves:
        try:
            return await engine(
                f"overflow: {queue.in_flight} requests in flight on the NODEs "
                f"(target {queue.target})"
            )
        except inference_providers.NoProvider as e:
            return Placement("local", model, f"NODEs busy and {e}; waiting for a NODE")

    try:
        return await engine(f"no NODE serves model {model!r}")
    except inference_providers.NoProvider as e:
        raise NoPlacement(str(e)) from None


# -----------------------------------------------------------------------------
# Module state used by the supervisor
# -----------------------------------------------------------------------------
_pool = None
_queue: Optional[LocalQueue] = None
_transport = None  # httpx transport for engine calls; None = the network


def configure(pool, *, transport=None) -> None:
    """Set the nettrades_infra pool the provider registry is read from (None
    = no registry) and, in tests, the transport engine calls use. Reads
    NETTRADES_LOCAL_QUEUE_TARGET, so a wrong value stops the start."""
    global _pool, _queue, _transport
    _pool = pool
    _queue = LocalQueue.from_env()
    _transport = transport


def queue() -> LocalQueue:
    global _queue
    if _queue is None:
        _queue = LocalQueue.from_env()
    return _queue


def local_models() -> Optional[set]:
    """NETTRADES_LOCAL_MODELS: the models the NODEs serve, comma-separated.
    Unset means the NODEs serve whatever is asked."""
    raw = os.environ.get("NETTRADES_LOCAL_MODELS", "")
    names = {m.strip() for m in raw.split(",") if m.strip()}
    return names or None


def resolver() -> Resolver:
    """inference_providers.resolve() bound to the registry, or a resolver
    that finds nothing when the registry or the credential store is not
    configured."""
    store = inference_providers.store()
    if _pool is None or store is None:

        async def unavailable(**_kw):
            raise inference_providers.NoProvider(
                "the provider registry is not available"
            )

        return unavailable
    return functools.partial(inference_providers.resolve, _pool, store)


def engine_client() -> httpx.AsyncClient:
    """The HTTP client for one engine call; the caller closes it. Redirects
    are not followed, so the key is sent to the registered endpoint only."""
    return httpx.AsyncClient(
        transport=_transport,
        timeout=inference_providers.COMPLETION_TIMEOUT,
        follow_redirects=False,
    )


def chat_model(p: Placement, client: httpx.AsyncClient):
    """A chat client for a placement on an engine. The key goes only into
    this client, which sends it only to the engine's endpoint."""
    if p.kind != "provider":
        raise ValueError("chat_model() is for a placement on a registered engine")
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=p.model,
        base_url=p.endpoint + "/v1",
        api_key=p.api_key,
        http_async_client=client,
        max_retries=0,
    )


async def answer(state: dict, local_llm: Callable[[], object]) -> dict:
    """Answer a general request where place() puts it.

    Records in the state only the ADR-037 data class and the provider's name
    (None for a NODE). Raises NoPlacement when nothing may serve.
    """
    from operational_mode import cached_mode

    data_class = normalise_data_class(state.get("data_class"))
    state["data_class"] = data_class
    q = queue()
    p = await place(
        model=state.get("model"),
        data_class=data_class,
        mode=cached_mode(),
        resolver=resolver(),
        queue=q,
        local_models=local_models(),
        previous=state.get("inference_provider"),
    )
    _logger.info("placement: %s (%s)", p.public(), p.reason)
    state["inference_provider"] = p.provider
    user_msg = (state.get("messages") or [{}])[-1].get("content", "")
    if p.kind == "provider":
        async with engine_client() as client:
            response = await chat_model(p, client).ainvoke(user_msg)
        return {"analysis": response.content}
    llm = local_llm()
    if not llm:
        return {"analysis": "I'm sorry, I couldn't process your request."}
    async with q.slot():
        response = await llm.ainvoke(user_msg)
    return {"analysis": response.content}
