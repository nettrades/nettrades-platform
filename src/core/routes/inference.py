# -*- coding: utf-8 -*-
# FILE: src/core/routes/inference.py
"""The OpenAI-compatible inference API (#26): POST /v1/chat/completions and
GET /v1/models. What happens to a request is described in inference_api.py.

Each route declares identity.access.require_access with its scope, so an
application key (#179) reaches it with its scope, workspace and quotas
checked; the service key also works. Every answer carries X-Request-Id, the
ID of the request's record in nettrades_inference_request.
"""

import asyncio
import json
import logging
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

import inference_api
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
            task = asyncio.create_task(self._cleanup())
            _cleanups.add(task)
            task.add_done_callback(_cleanups.discard)
            await asyncio.shield(task)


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
                inference_api.error_body(
                    "the body is not valid JSON", "invalid_request_error"
                ),
                status_code=422,
                headers=headers,
            )
    try:
        body = inference_api.check_body(body)
    except inference_api.BadRequest as e:
        return JSONResponse(
            inference_api.error_body(str(e), "invalid_request_error"),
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

    try:
        target = await inference_api.choose(record.model, record.data_class)
    except placement.NoPlacement as e:
        logger.warning("inference request %s: no placement: %s", request_id, e)
        record.status, record.http_status = "no_placement", 503
        await inference_api.write(pool, record)
        return JSONResponse(
            inference_api.error_body(str(e), "no_placement"),
            status_code=503,
            headers={
                **headers,
                "Retry-After": str(inference_api.NO_PLACEMENT_RETRY_AFTER),
            },
        )
    record.placement, record.provider = target.kind, target.provider
    logger.info(
        "inference request %s: %s (%s)",
        request_id,
        target.placement.public(),
        target.placement.reason,
    )

    if not stream:
        status, answer = await inference_api.complete(target, body, record)
        record.http_status = status
        await inference_api.write(pool, record)
        return JSONResponse(answer, status_code=status, headers=headers)

    status, err, chunks, close = await inference_api.open_stream(target, body, record)
    if chunks is None:
        record.http_status = status
        await inference_api.write(pool, record)
        return JSONResponse(err, status_code=status, headers=headers)

    async def cleanup():
        try:
            await close()
        finally:
            await inference_api.write(pool, record)

    return _Stream(
        chunks,
        cleanup,
        media_type="text/event-stream",
        headers={**headers, "X-Accel-Buffering": "no"},
    )


@router.get("/v1/models")
async def models(
    request: Request,
    caller: identity_access.Caller = Depends(_models_read),
):
    return await inference_api.model_list(_pool(request))
