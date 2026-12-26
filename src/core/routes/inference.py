# -*- coding: utf-8 -*-
# FILE: src/core/routes/inference.py
"""The OpenAI-compatible inference API (#26): POST /v1/chat/completions and
GET /v1/models. What happens to a request is described in inference_api.py.

Each route declares identity.access.require_access with its scope, so an
application key (#179) reaches it with its scope, workspace and quotas
checked; the service key also works. Every answer carries X-Request-Id, the
ID of the request's record in nettrades_inference_request, and Server-Timing
with the router's own time ("route", in milliseconds) once it was sent to an
engine.
"""

import asyncio
import json
import logging
import time

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

import engine_errors
import inference_api
import model_rules
import placement
from identity import access as identity_access

logger = logging.getLogger(__name__)
router = APIRouter(tags=["inference"])

_inference = identity_access.require_access("inference")
_models_read = identity_access.require_access("models:read")


def _pool(request: Request):
    pools = getattr(request.app.state, "db", None)
    return pools.infra if pools is not None else None


# Clean-ups still running. asyncio itself keeps only a weak reference to a
# task, so one that outlives its request is held here until it is done.
_cleanups: set[asyncio.Task] = set()


async def _finish(cleanup) -> None:
    """Run a clean-up as a task of its own, so that it also finishes when the
    request's task is cancelled."""
    task = asyncio.create_task(cleanup())
    _cleanups.add(task)
    task.add_done_callback(_cleanups.discard)
    await asyncio.shield(task)


async def finish_cleanups(within: float = 5.0) -> None:
    """Wait for the clean-ups still running, at most ``within`` seconds. The
    lifespan calls this before it closes the database pools."""
    loop = asyncio.get_running_loop()
    pending = {t for t in _cleanups if t.get_loop() is loop}
    if pending:
        await asyncio.wait(pending, timeout=within)


class _Stream(StreamingResponse):
    """A streamed answer whose clean-up always runs once the response is
    over: when the stream ends, breaks, or the caller goes away before the
    first chunk (then the body is never read, and a generator's own
    clean-up would never run).

    The clean-up is a task of its own, so it also finishes when the server
    cancels the request's task: at a forced shutdown, or, on some servers,
    as soon as the caller closes the stream."""

    def __init__(self, content, cleanup, **kw):
        super().__init__(content, **kw)
        self._cleanup = cleanup

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await _finish(self._cleanup)


@router.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    caller: identity_access.Caller = Depends(_inference),
):
    started = time.monotonic()
    request_id = inference_api.new_request_id()
    headers = {"X-Request-Id": request_id, "Cache-Control": "no-store"}

    if hasattr(request.state, "_sanitised_body"):
        body = request.state._sanitised_body
    else:
        try:
            body = json.loads(await request.body())
        except ValueError:
            return JSONResponse(
                engine_errors.error_body(
                    "the body is not valid JSON", "invalid_request_error"
                ),
                status_code=422,
                headers=headers,
            )
    try:
        body = inference_api.check_body(body)
    except inference_api.BadRequest as e:
        return JSONResponse(
            engine_errors.error_body(e.message, "invalid_request_error"),
            status_code=422,
            headers=headers,
        )

    stream = bool(body.get("stream"))
    record = inference_api.Record(
        request_id=request_id,
        key_id=caller.key_id,
        principal_id=caller.principal_id,
        workspace_id=caller.workspace_id,
        model=body.get("model"),
        data_class=inference_api.data_class_of(request.headers),
        stream=stream,
        started=started,
    )
    pool = _pool(request)

    def timed() -> dict:
        if record.route_us is not None:
            headers["Server-Timing"] = f"route;dur={record.route_us / 1000:.3f}"
        return headers

    def refusal(error: dict, status: int, **more) -> JSONResponse:
        return JSONResponse(error, status_code=status, headers={**timed(), **more})

    try:
        exchange = inference_api.Exchange(
            body, record, caller.key_id or caller.principal_id
        )
    except (inference_api.BadRequest, placement.Unsuitable) as e:
        return refusal(
            engine_errors.error_body(e.message, "invalid_request_error"), 422
        )
    except model_rules.NotAllowed as e:
        # OpenAI's answer for a model that a project may not use.
        record.status, record.http_status = "no_placement", 403
        await inference_api.write(pool, record)
        return refusal(
            engine_errors.error_body(
                e.message, "invalid_request_error", "model_not_allowed"
            ),
            403,
        )
    except placement.NoPlacement as e:
        logger.warning("inference request %s: no placement: %s", request_id, e)
        record.status, record.http_status = "no_placement", 503
        await inference_api.write(pool, record)
        return refusal(
            engine_errors.error_body(e.message, "no_placement"),
            503,
            **{"Retry-After": str(inference_api.NO_PLACEMENT_RETRY_AFTER)},
        )

    if not stream:
        try:
            result = await exchange.complete()
        except engine_errors.EngineFailure as e:
            await inference_api.write(pool, record)
            return refusal(e.error, e.status, **e.headers())
        await inference_api.write(pool, record)
        return Response(result, media_type="application/json", headers=timed())

    # The first piece comes from whichever engine gives one. If it takes
    # long, the answer's headers go out before it (Exchange.stream).
    opening = asyncio.create_task(exchange.open())

    async def cleanup():
        opening.cancel()
        await asyncio.wait({opening})
        if not opening.cancelled():
            opening.exception()  # looked at here if nobody has
        try:
            await exchange.close()
        finally:
            await inference_api.write(pool, record)

    try:
        await asyncio.wait({opening}, timeout=inference_api.HEADERS_WITHIN_SECONDS)
        failed = opening.exception() if opening.done() else None
    except BaseException:
        await _finish(cleanup)
        raise
    if failed is not None:
        await _finish(cleanup)
        if not isinstance(failed, engine_errors.EngineFailure):
            raise failed
        return refusal(failed.error, failed.status, **failed.headers())
    return _Stream(
        exchange.stream(opening),
        cleanup,
        media_type="text/event-stream",
        headers={**timed(), "X-Accel-Buffering": "no"},
    )


@router.get("/v1/models")
async def models(caller: identity_access.Caller = Depends(_models_read)):
    try:
        return inference_api.model_list(caller.workspace_id)
    except placement.NoPlacement as e:
        return JSONResponse(
            engine_errors.error_body(e.message, "no_placement"),
            status_code=503,
            headers={"Retry-After": str(inference_api.NO_PLACEMENT_RETRY_AFTER)},
        )
