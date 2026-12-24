# =============================================================================
# FILE: src/core/inference_api.py
# PURPOSE:
#   The Coordinator's OpenAI-compatible inference API (issue #26; ADR-032,
#   ADR-044 decision 5, ADR-045): the fast path, with no agent graph.
#
#     POST /v1/chat/completions   OpenAI Chat Completions, streamed (SSE) or
#                                 not. Scope "inference".
#     GET  /v1/models             the models this Coordinator can serve, in
#                                 the OpenAI list shape. Scope "models:read".
#
#   The routes (routes/inference.py) accept an application key with the
#   scope (#179), which also enforces its workspace and quotas, or the
#   service key. The NODE daemon serves the same two routes with the same
#   contract on one computer; this is the organisation-wide one.
#
#   One request, in order:
#     1. The body is checked before anything is sent (check_body): a JSON
#        object, 1 to MAX_MESSAGES messages, each with a known role; an
#        optional model name of safe characters; stream a boolean. A bad body
#        is 422 and reaches no engine.
#     2. placement.place() decides where it runs (#250): this Coordinator's
#        NODEs, or a registered data-centre engine (#180) for its own models
#        at or below its data-class ceiling. The data class comes from the
#        X-NETTRADES-Data-Class header; missing or unknown means "network",
#        the most restricted class. No external API and no marketplace is
#        ever used here. Nothing may serve: 503 with Retry-After.
#     3. The body is sent on unchanged, to that endpoint only, with only its
#        own key: the caller's key, cookies and other headers never go
#        further, and redirects are not followed. The local endpoint is also
#        checked against the operational mode.
#     4. The engine's answer comes back unchanged; streamed chunks are
#        passed on as they arrive. An engine error is reported without the
#        engine's internals: its own message for a 4xx (shortened), a plain
#        502 otherwise.
#     5. One nettrades_inference_request row records the request (migration
#        0014): who, which model, where it ran, the data class, the status,
#        the token counts and the timings. Never the prompt, the answer or a
#        key. A failure to write it is logged and does not fail the request.
#
#   The local endpoint: LLM_BASE_URL, else OPENAI_BASE_URL, else the
#   llama-cpp service (http://llama-cpp:8080/v1), with DYNAMO_API_KEY when
#   set. Requests placed there hold a slot in placement's local queue while
#   they run, so overflow to a registered engine sees the real load.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional

import httpx

import inference_providers
import operational_mode
import placement

_logger = logging.getLogger(__name__)

DEFAULT_LOCAL_BASE = "http://llama-cpp:8080/v1"
MAX_MESSAGES = 2048
ROLES = ("system", "developer", "user", "assistant", "tool", "function")
NO_PLACEMENT_RETRY_AFTER = 30
DATA_CLASS_HEADER = "x-nettrades-data-class"

_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}$")


class BadRequest(Exception):
    """The body is not a valid request; the message is safe to show."""


def error_body(message: str, kind: str, code: Optional[str] = None) -> dict:
    """An error in the OpenAI shape, which OpenAI clients read."""
    return {"error": {"message": message, "type": kind, "code": code}}


# -----------------------------------------------------------------------------
# 1. The body
# -----------------------------------------------------------------------------
def check_body(body: Any) -> dict:
    """The body, if it is a request we may send on; else BadRequest."""
    if not isinstance(body, dict):
        raise BadRequest("the body must be a JSON object")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= MAX_MESSAGES:
        raise BadRequest(f"'messages' must be a list of 1 to {MAX_MESSAGES} messages")
    for i, m in enumerate(messages):
        if not isinstance(m, dict) or m.get("role") not in ROLES:
            raise BadRequest(
                f"messages[{i}] must be an object with a role of {', '.join(ROLES)}"
            )
        content = m.get("content")
        if content is not None and not isinstance(content, (str, list)):
            raise BadRequest(f"messages[{i}].content must be text or a list of parts")
    model = body.get("model")
    if model is not None and (not isinstance(model, str) or not _MODEL.match(model)):
        raise BadRequest("'model' must be a model name from GET /v1/models")
    if "stream" in body and not isinstance(body["stream"], bool):
        raise BadRequest("'stream' must be true or false")
    for field in ("max_tokens", "max_completion_tokens", "n"):
        v = body.get(field)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 1):
            raise BadRequest(f"'{field}' must be a positive whole number")
    return body


def data_class_of(headers) -> str:
    """The request's ADR-037 data class; missing or unknown is "network"."""
    return placement.normalise_data_class(headers.get(DATA_CLASS_HEADER))


# -----------------------------------------------------------------------------
# 2. Where it runs
# -----------------------------------------------------------------------------
def local_endpoint() -> tuple[str, Optional[str]]:
    """The NODEs' OpenAI base URL (ending in /v1) and its key, if any."""
    base = (
        os.environ.get("LLM_BASE_URL", "").strip()
        or os.environ.get("OPENAI_BASE_URL", "").strip()
        or DEFAULT_LOCAL_BASE
    )
    key = os.environ.get("DYNAMO_API_KEY", "").strip() or None
    return base.rstrip("/"), key


@dataclass
class Target:
    placement: placement.Placement
    url: str  # the chat completions URL
    api_key: Optional[str]

    @property
    def kind(self) -> str:
        return self.placement.kind

    @property
    def provider(self) -> Optional[str]:
        return self.placement.provider


async def choose(model: Optional[str], data_class: str) -> Target:
    """Where the request runs, or placement.NoPlacement saying why not."""
    mode = operational_mode.cached_mode()
    p = await placement.place(
        model=model,
        data_class=data_class,
        mode=mode,
        resolver=placement.resolver(),
        queue=placement.queue(),
        local_models=placement.local_models(),
    )
    if p.kind == "provider":
        return Target(p, p.endpoint.rstrip("/") + "/v1/chat/completions", p.api_key)
    base, key = local_endpoint()
    destination = operational_mode.destination_of_url(base)
    if not operational_mode.allows(mode, destination):
        raise placement.NoPlacement(
            f"the local endpoint is {destination} and the "
            f"{operational_mode.DISPLAY[mode]} mode does not allow it"
        )
    return Target(p, base + "/chat/completions", key)


def forward_headers(target: Target, stream: bool) -> dict:
    """The only headers sent on: never the caller's key or cookies."""
    h = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    if target.api_key:
        h["Authorization"] = f"Bearer {target.api_key}"
    return h


def engine_error(status: int, raw: bytes) -> tuple[int, dict]:
    """What the caller sees for an engine's error answer."""
    if 400 <= status < 500 and status not in (401, 403, 407):
        message = "the engine refused the request"
        try:
            err = json.loads(raw).get("error")
            text = err.get("message") if isinstance(err, dict) else err
            if isinstance(text, str) and text.strip():
                message = text.strip()[:500]
        except (ValueError, AttributeError):
            pass
        return status, error_body(message, "invalid_request_error")
    # 5xx, or the engine refusing our own key: not the caller's doing.
    return 502, error_body("the engine could not answer", "engine_error")


# -----------------------------------------------------------------------------
# 5. The record
# -----------------------------------------------------------------------------
def new_request_id() -> str:
    return "req_" + uuid.uuid4().hex


@dataclass
class Record:
    request_id: str
    key_id: Optional[str]
    principal_id: Optional[str]
    workspace_id: Optional[str]
    model: Optional[str]
    data_class: str
    stream: bool
    started: float
    placement: Optional[str] = None
    provider: Optional[str] = None
    status: str = "ok"
    http_status: int = 200
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    first_token_ms: Optional[int] = None

    def usage(self, usage: Any) -> None:
        if isinstance(usage, dict):
            for name in ("prompt_tokens", "completion_tokens"):
                v = usage.get(name)
                if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                    setattr(self, name, v)


async def write(pool, r: Record) -> None:
    """Write the request's record. A failure is logged, not raised: the
    caller already has its answer."""
    if pool is None:
        return
    duration = max(0, int((time.monotonic() - r.started) * 1000))
    try:
        async with pool.connection() as conn:
            await conn.execute(
                "INSERT INTO nettrades_inference_request (request_id, route, key_id,"
                " principal_id, workspace_id, model, placement, provider, data_class,"
                " stream, status, http_status, prompt_tokens, completion_tokens,"
                " first_token_ms, duration_ms)"
                " VALUES (%s, 'chat.completions', %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, %s, %s, %s, %s)",
                (
                    r.request_id,
                    r.key_id,
                    r.principal_id,
                    r.workspace_id,
                    r.model,
                    r.placement,
                    r.provider,
                    r.data_class,
                    r.stream,
                    r.status,
                    r.http_status,
                    r.prompt_tokens,
                    r.completion_tokens,
                    r.first_token_ms,
                    duration,
                ),
            )
    except Exception as e:
        _logger.error(
            "inference request %s not recorded: %s", r.request_id, type(e).__name__
        )


# -----------------------------------------------------------------------------
# 3 and 4. Sending and answering
# -----------------------------------------------------------------------------
def engine_client() -> httpx.AsyncClient:
    """placement's engine client: no redirects, the engine timeout."""
    return placement.engine_client()


async def complete(target: Target, body: dict, record: Record) -> tuple[int, Any]:
    """A request that is not streamed: (status, JSON answer)."""
    async with contextlib.AsyncExitStack() as stack:
        if target.kind == "local":
            await stack.enter_async_context(placement.queue().slot())
        client = await stack.enter_async_context(engine_client())
        try:
            r = await client.post(
                target.url, json=body, headers=forward_headers(target, False)
            )
        except httpx.HTTPError as e:
            _logger.warning(
                "inference request %s: engine unreachable (%s)",
                record.request_id,
                type(e).__name__,
            )
            record.status, record.http_status = "engine_error", 502
            return 502, error_body("the engine could not be reached", "engine_error")
        if r.status_code != 200:
            status, err = engine_error(r.status_code, r.content)
            _logger.warning(
                "inference request %s: engine answered %d",
                record.request_id,
                r.status_code,
            )
            record.status, record.http_status = "engine_error", status
            return status, err
        try:
            answer = r.json()
        except ValueError:
            record.status, record.http_status = "engine_error", 502
            return 502, error_body("the engine's answer was not JSON", "engine_error")
        if isinstance(answer, dict):
            record.usage(answer.get("usage"))
        return 200, answer


class _SSEUsage:
    """Reads the usage object and the end mark from streamed chunks as they
    pass, without changing them. Only complete lines are parsed."""

    def __init__(self, record: Record):
        self.record = record
        self.buffer = b""

    def feed(self, chunk: bytes) -> None:
        self.buffer += chunk
        *lines, self.buffer = self.buffer.split(b"\n")
        for line in lines:
            line = line.strip()
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                # The answer is complete. OpenAI clients close the stream as
                # soon as they read this, often before the engine's stream
                # is read to its end.
                self.record.status = "ok"
                continue
            if not data:
                continue
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("usage"):
                self.record.usage(obj["usage"])
        if len(self.buffer) > 1 << 20:  # a line this long is not usage
            self.buffer = b""


async def open_stream(target: Target, body: dict, record: Record):
    """Start a streamed request. Returns (status, error JSON, None, None)
    when the engine refuses, or (200, None, chunks, close): chunks passes
    the engine's bytes on; close releases the engine connection and the
    local queue slot, and must be awaited once the response is over, even
    when chunks was never read (the caller went away first)."""
    stack = contextlib.AsyncExitStack()
    if target.kind == "local":
        await stack.enter_async_context(placement.queue().slot())
    client = await stack.enter_async_context(engine_client())
    try:
        req = client.build_request(
            "POST", target.url, json=body, headers=forward_headers(target, True)
        )
        resp = await client.send(req, stream=True)
    except httpx.HTTPError as e:
        await stack.aclose()
        _logger.warning(
            "inference request %s: engine unreachable (%s)",
            record.request_id,
            type(e).__name__,
        )
        record.status, record.http_status = "engine_error", 502
        return (
            502,
            error_body("the engine could not be reached", "engine_error"),
            None,
            None,
        )
    stack.push_async_callback(resp.aclose)
    if resp.status_code != 200:
        raw = await resp.aread()
        await stack.aclose()
        status, err = engine_error(resp.status_code, raw)
        record.status, record.http_status = "engine_error", status
        return status, err, None, None

    usage = _SSEUsage(record)

    record.status = "interrupted"  # until the stream ends cleanly

    async def chunks():
        try:
            # Decoded bytes: the engine may compress its answer, and the
            # caller gets our own headers, not the engine's encoding.
            async for chunk in resp.aiter_bytes():
                if record.first_token_ms is None:
                    record.first_token_ms = int(
                        (time.monotonic() - record.started) * 1000
                    )
                usage.feed(chunk)
                yield chunk
            record.status = "ok"
        except (httpx.HTTPError, httpx.StreamError) as e:
            _logger.warning(
                "inference request %s: stream broke (%s)",
                record.request_id,
                type(e).__name__,
            )

    return 200, None, chunks(), stack.aclose


async def model_list(pool) -> dict:
    """GET /v1/models: the NODEs' models and the models of registered
    engines that may serve now. Engines' names and endpoints are not shown."""
    names = set(placement.local_models() or ())
    if not names:
        default = (
            os.environ.get("NETTRADES_DEFAULT_MODEL", "").strip()
            or os.environ.get("MODEL_NAME", "").strip()
        )
        if default:
            names.add(default)
    mode = operational_mode.cached_mode()
    if pool is not None and operational_mode.allows(mode, operational_mode.LOCAL):
        try:
            for p in await inference_providers.list_providers(pool):
                if p["enabled"] and p["status"] == "ok":
                    names.update(m["name"] for m in p["models"])
        except Exception as e:
            _logger.error("provider models not listed: %s", type(e).__name__)
    return {
        "object": "list",
        "data": [
            {"id": n, "object": "model", "created": 0, "owned_by": "organisation"}
            for n in sorted(names)
        ],
    }
