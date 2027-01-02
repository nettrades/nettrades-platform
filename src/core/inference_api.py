# =============================================================================
# FILE: src/core/inference_api.py
# PURPOSE:
#   The Coordinator's OpenAI-compatible inference API (issue #26; ADR-032,
#   ADR-044 decision 5, ADR-045): the fast path, with no agent graph.
#
#     POST /v1/chat/completions   OpenAI Chat Completions, streamed (SSE) or
#                                 not. Scope "inference".
#     POST /v1/messages           the same in the Anthropic Messages format,
#                                 which anthropic_messages.py translates at
#                                 this edge (#619). Scope "inference".
#     POST /v1/responses          the same in the OpenAI Responses format
#                                 (openai_responses.py, #823).
#     GET  /v1/models             the models this Coordinator can serve, in
#                                 the OpenAI list shape. Scope "models:read".
#
#   The routes (routes/inference.py) accept an application key with the
#   scope (#179), which also enforces its workspace and quotas, or the
#   service key. The NODE daemon serves the same two routes with the same
#   contract on one computer; this is the organisation-wide one.
#
#   One request, in order:
#     1. The body is read once the caller's key was checked, up to
#        max_body_mb(); a longer one is 413. Then it is checked before
#        anything is sent (check_body): a JSON object, 1 to MAX_MESSAGES
#        messages, each with a known role; an optional model name of safe
#        characters; stream a boolean. A bad body is 422. Neither reaches an
#        engine.
#     2. placement.plan() decides which model answers, which engines may
#        serve it and in which order they are tried (#250, #435): this
#        Coordinator's NODEs, the RPC cluster while the administrator runs
#        one (#480), and the registered data-centre engines (#180) for their
#        own models at or below their data-class ceiling. The model is the
#        one asked for, unless the administrator's rule says otherwise
#        (model_rules.py, #437): a model the rule refuses is 403. The model
#        "auto" lets the router choose. The data class comes from the
#        X-NETTRADES-Data-Class header; missing or unknown means "network",
#        the most restricted class. No external API and no marketplace is
#        ever used here. Nothing may serve: 503 with Retry-After.
#     3. The body is sent on unchanged (only the model's name is filled in
#        when it is not the one in the body, and the settings of the
#        administrator's rule), to that endpoint only, with
#        only its own key: the caller's key, cookies and other headers never
#        go further, and redirects are not followed. Just before it is sent,
#        placement.address() checks once more that the engine is still in use
#        and that the operational mode allows its address.
#     4. If an engine fails before it has sent a piece of its answer, the
#        next engine of the plan is asked, as the administrator's policy
#        allows (router_policy.py): it can't be reached, refuses the
#        Coordinator's key, doesn't have the model, is overloaded, breaks, or
#        doesn't begin in time; also when the conversation is too long for
#        it. Any other refusal is about the request itself and goes to the
#        caller. An answer that has begun is never started again (ADR-007),
#        and a request that is not streamed has placement.REQUEST_SECONDS for
#        all its attempts together.
#     5. The engine's answer comes back unchanged; streamed pieces are passed
#        on as they arrive. An engine error is reported without the engine's
#        internals: its own message for a 4xx (shortened), a plain 502 or 504
#        otherwise, or an error event once a stream has begun. The RPC
#        cluster starts again by itself when it breaks, so the caller gets a
#        503 with Retry-After for it. While no engine has answered a
#        streamed request yet, the caller gets a comment line now and then,
#        so nothing in between gives up on the connection.
#     6. One nettrades_inference_request row records the request (migrations
#        0014, 0017 and 0020): who, which model, where it ran, the data
#        class, the status, the token counts, the attempts and the timings.
#        Never the prompt, the answer or a key. A failure to write it is
#        logged and does not fail the request.
#
#   The local endpoint is placement.local_endpoint(). Requests placed there
#   hold a slot in placement's local queue while they run, so overflow to a
#   registered engine sees the real load.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable, Optional

import httpx

import egress
import inference_providers
import placement
import router_metrics
import router_policy
from engine_errors import (
    EngineFailure,
    broken,
    cannot_answer,
    comes_back,
    error_event,
    refused,
    reported_in_the_answer,
)

_logger = logging.getLogger(__name__)

MAX_MESSAGES = 2048
ROLES = ("system", "developer", "user", "assistant", "tool", "function")
NO_PLACEMENT_RETRY_AFTER = 30
DATA_CLASS_HEADER = "x-nettrades-data-class"

# About what one picture adds to a prompt.
IMAGE_TOKENS = 1_000

# The largest request, in MB: room for pictures, which are base64 text in the
# JSON, and for a long conversation. NETTRADES_MAX_CHAT_BODY_MB changes it.
MAX_BODY_MB = 32

# A streamed request: how long the caller waits for the first piece before the
# answer's headers are sent anyway (until then a failure still has its own
# HTTP status), how often a comment line follows while no engine has answered,
# and how long an engine may pause within an answer.
HEADERS_WITHIN_SECONDS = 10.0
KEEP_ALIVE_SECONDS = 15.0
STALL_SECONDS = 120.0
WAITING = b": waiting for the model\n\n"

# Another engine is asked only while at least this much of the request's time
# is left. With less, it would be cut off and look like a slow one.
ANOTHER_TRY_SECONDS = 30.0

# A streamed line longer than this is passed on without looking into it.
MAX_LINE = 1 << 20


class BadRequest(Exception):
    """The body is not a valid request; ``message`` says why, for the caller."""

    status = 422

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class TooLarge(BadRequest):
    """The body is larger than a request may be."""

    status = 413


# -----------------------------------------------------------------------------
# 1. The body
# -----------------------------------------------------------------------------
def max_body_mb() -> int:
    """NETTRADES_MAX_CHAT_BODY_MB, or MAX_BODY_MB without a usable value."""
    raw = os.environ.get("NETTRADES_MAX_CHAT_BODY_MB", "").strip()
    return int(raw) if raw.isdecimal() and int(raw) > 0 else MAX_BODY_MB


async def read_body(
    pieces: AsyncIterator[bytes],
    declared: Optional[str],
    check: Optional[Callable[[Any], dict]] = None,
) -> dict:
    """The body of a request, read from its pieces and checked. Raises
    BadRequest, or TooLarge as soon as that is known: from the length that
    the caller declared, or once too much has arrived. ``check`` is
    check_body(), or that of another format (anthropic_messages.py)."""
    most = max_body_mb()
    too_large = TooLarge(f"the request is larger than {most} MB")
    if declared and declared.isdecimal() and int(declared) > most << 20:
        raise too_large
    read = bytearray()
    async for piece in pieces:
        read += piece
        if len(read) > most << 20:
            raise too_large
    try:
        body = json.loads(read)
    except (ValueError, RecursionError):
        raise BadRequest("the body is not valid JSON") from None
    return (check or check_body)(body)


def check_body(body: Any) -> dict:
    """The body, if it is a request we may send on; else BadRequest."""
    if not isinstance(body, dict):
        raise BadRequest("the body must be a JSON object")
    messages = body.get("messages")
    more = body.get("nettrades")
    # In a conversation that is kept here (conversations.py), a question that
    # is answered again brings no message.
    least = 0 if isinstance(more, dict) and "conversation" in more else 1
    if not isinstance(messages, list) or not least <= len(messages) <= MAX_MESSAGES:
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
    if model is not None and (
        not isinstance(model, str) or not router_policy.MODEL_NAME.fullmatch(model)
    ):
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
# 2. What it needs, and where it may run
# -----------------------------------------------------------------------------
def needs_of(body: dict) -> placement.Needs:
    """What a checked body asks of a model: the size of the conversation, and
    whether it brings pictures or tools."""
    tokens, images = 0, False
    for m in body["messages"]:
        content = m.get("content")
        if isinstance(content, str):
            tokens += placement.estimate_tokens(content)
        for part in content if isinstance(content, list) else ():
            if not isinstance(part, dict):
                continue
            if part.get("type") in ("image_url", "input_image", "image"):
                images = True
                tokens += IMAGE_TOKENS
            elif isinstance(part.get("text"), str):
                tokens += placement.estimate_tokens(part["text"])
        if m.get("tool_calls"):
            tokens += placement.estimate_tokens(json.dumps(m["tool_calls"]))
    tools = body.get("tools") or body.get("functions")
    if tools:
        tokens += placement.estimate_tokens(json.dumps(tools))
    answer = body.get("max_completion_tokens") or body.get("max_tokens") or 0
    return placement.Needs(
        prompt_tokens=tokens, answer_tokens=answer, images=images, tools=bool(tools)
    )


def forward_headers(api_key: Optional[str], stream: bool) -> dict:
    """The only headers sent on: never the caller's key or cookies."""
    h = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    return h


# -----------------------------------------------------------------------------
# 6. The record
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
    served_model: Optional[str] = None
    attempts: int = 0
    # How many requests the engine had when it got this one.
    beside: Optional[int] = None
    route_us: Optional[int] = None
    # The engine didn't say how many tokens it was, so they are estimated.
    usage_estimated: bool = False
    # The assistant that was asked (assistants.py).
    assistant_id: Optional[str] = None
    assistant_version: Optional[int] = None

    def usage(self, usage: Any) -> None:
        if isinstance(usage, dict):
            for name in ("prompt_tokens", "completion_tokens"):
                v = usage.get(name)
                if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                    setattr(self, name, v)

    def estimate(self, prompt: int, completion: Optional[int]) -> None:
        """The counts that the engine left out."""
        if self.prompt_tokens is None:
            self.prompt_tokens, self.usage_estimated = prompt, True
        if self.completion_tokens is None and completion is not None:
            self.completion_tokens, self.usage_estimated = completion, True


async def write(pool, r: Record) -> None:
    """Count the finished request in the metrics and write its record. A
    failure is logged, not raised: the caller already has its answer."""
    seconds = max(0.0, time.monotonic() - r.started)
    router_metrics.count(r, seconds)
    if pool is None:
        return
    try:
        async with pool.connection() as conn:
            await conn.execute(
                "INSERT INTO nettrades_inference_request (request_id, route, key_id,"
                " principal_id, workspace_id, model, placement, provider, data_class,"
                " stream, status, http_status, prompt_tokens, completion_tokens,"
                " first_token_ms, duration_ms, served_model, attempts, route_us,"
                " usage_estimated, assistant_id, assistant_version, beside)"
                " VALUES (%s, 'chat.completions', %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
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
                    int(seconds * 1000),
                    r.served_model,
                    r.attempts,
                    r.route_us,
                    r.usage_estimated,
                    r.assistant_id,
                    r.assistant_version,
                    r.beside,
                ),
            )
    except Exception as e:
        _logger.error(
            "inference request %s not recorded: %s", r.request_id, type(e).__name__
        )


# -----------------------------------------------------------------------------
# 3 to 5. Sending and answering
# -----------------------------------------------------------------------------
# How many models an error names. GET /v1/models has them all.
NAMED_MODELS = 10

# Engines that refuse the field "stream_options". They are asked without it, and
# their tokens are estimated.
_WITHOUT_USAGE: set[tuple[Optional[str], Optional[str]]] = set()


def named_in(answer: Any) -> Optional[str]:
    """The model that an engine says it answered with, if it is a name that can
    be recorded."""
    name = answer.get("model") if isinstance(answer, dict) else None
    if isinstance(name, str) and 0 < len(name) <= 200 and name.isprintable():
        return name
    return None


class _Events:
    """Reads an engine's streamed answer as it passes: the number of pieces,
    the usage object, the end mark, and an error in place of an answer. The
    text is not changed; what is not a complete line yet is held back until
    the rest of it has arrived."""

    def __init__(self, collect: bool = False, without_usage: bool = False):
        """without_usage: the caller didn't ask for the event that has only the
        usage, so it isn't passed on."""
        self.pieces = 0
        self._without_usage = without_usage
        self._skipped = False  # the line before was left out
        # What was said, for a conversation that is kept.
        self.said: Optional[list[bytes]] = [] if collect else None
        self.usage: Optional[dict] = None
        self.model: Optional[str] = None  # what the first piece says
        self.done = False
        # The status and error answer of an error event.
        self.error: Optional[tuple[int, bytes]] = None
        self._tail = b""

    def feed(self, chunk: bytes) -> bytes:
        """What can be passed on after this chunk: every complete line up to
        an error, which is the caller's to report."""
        self._tail += chunk
        cut = self._tail.rfind(b"\n") + 1
        if not cut and len(self._tail) <= MAX_LINE:
            return b""
        cut = cut or len(self._tail)
        text, self._tail = self._tail[:cut], self._tail[cut:]
        passed: list[bytes] = []
        for line in text.splitlines(keepends=True):
            bare = line.strip()
            only_usage = self._line(bare)
            if self.error is not None:
                break
            # An event ends with an empty line, which goes with it.
            if not (only_usage or (self._skipped and not bare)):
                passed.append(line)
            self._skipped = only_usage
        return b"".join(passed)

    def rest(self) -> bytes:
        """The end of an answer that did not end with a line break."""
        text, self._tail = self._tail, b""
        only_usage = self._line(text.strip())
        return b"" if only_usage or self.error is not None else text

    def _line(self, line: bytes) -> bool:
        """Reads one line. True when it is to be left out."""
        if not line.startswith(b"data:"):
            return False
        data = line[5:].strip()
        if data == b"[DONE]":
            self.done = True
            return False
        if not data:
            return False
        first = not self.pieces
        if first or b'"usage"' in data or b'"error"' in data:
            try:
                obj = json.loads(data)
            except ValueError:
                obj = None
            if isinstance(obj, dict) and isinstance(obj.get("usage"), dict):
                self.usage = obj["usage"]
                if self._without_usage and obj.get("choices") == []:
                    return True
            self.error = reported_in_the_answer(obj)
            if first:
                self.model = named_in(obj)
        self.pieces += 1
        if self.said is not None:
            self.said.append(data)
        return False


class Exchange:
    """One request on its way through the engines of its plan.

    Not streamed: complete(). Streamed: open() returns once an engine has
    sent the first piece of its answer, stream() gives the answer, and close()
    must be awaited once the response is over, whatever happened.
    """

    def __init__(
        self,
        body: dict,
        record: Record,
        caller: Optional[str] = None,
        messages: Optional[list] = None,
        collect: bool = False,
    ):
        """Decides where a checked body may run. ``caller`` tells the
        conversations of different callers apart. ``messages`` are those of the
        person, when the body has more (grounding.py). ``collect`` keeps the
        pieces of a streamed answer (said()). Raises
        placement.NoPlacement, placement.Unsuitable, model_rules.NotAllowed
        or BadRequest."""
        self._since = time.perf_counter()
        self.body, self.record = body, record
        self.policy = router_policy.current()
        conversations = placement.conversations()
        self._conversation = conversations.key(
            body.get("model"), caller, messages or body["messages"]
        )
        needs = needs_of(body)
        self.prompt_tokens = needs.prompt_tokens
        self.plan = placement.plan(
            model=body.get("model"),
            data_class=record.data_class,
            now=placement.situation(record.workspace_id),
            needs=needs,
            previous=conversations.engine(self._conversation),
        )
        # A streamed answer says how many tokens it was only when it is asked.
        options = body.get("stream_options")
        asked = isinstance(options, dict) and options.get("include_usage") is True
        self._ask_usage = record.stream and not asked
        self._payloads: dict[tuple[Optional[str], bool], bytes] = {}
        try:
            self._payload(self.plan.first.model)
        except ValueError:  # NaN, or half of a surrogate pair
            raise BadRequest(
                "the body holds a number or a text that JSON can't carry"
            ) from None
        # Of the engine that serves a streamed request:
        self._stack: Optional[contextlib.AsyncExitStack] = None
        self._attempt = None
        self._read: Optional[AsyncIterator[bytes]] = None
        self._collect = collect
        self.broke = False  # after the answer had begun
        self._events = _Events(collect)
        self._held = b""

    def _payload(self, model: Optional[str], usage: bool = True) -> bytes:
        """The body for an engine: as it came, with the model's name when it
        is another one than in the body, the settings that the administrator's
        rule gives every answer, and the wish to know the usage."""
        usage = usage and self._ask_usage
        if (model, usage) not in self._payloads:
            body = {**self.body, **self.plan.settings}
            if model is not None:
                body["model"] = model
            if usage:
                options = body.get("stream_options") or {}
                if isinstance(options, dict):  # else the engine refuses it
                    body["stream_options"] = {**options, "include_usage": True}
            self._payloads[model, usage] = json.dumps(
                body, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode()
        return self._payloads[model, usage]

    def _left(self) -> float:
        """How much of the time for one request is left, in seconds."""
        return placement.REQUEST_SECONDS - (time.monotonic() - self.record.started)

    async def _in_turn(
        self, ask: Callable[..., Awaitable[Any]], limit: Optional[float]
    ) -> Any:
        """Ask the engines of the plan one after the other until one serves.
        ``limit`` is the time each may take to begin while a better one is
        left: one that has not just failed itself. Raises the last
        EngineFailure when none serves."""
        record = self.record
        tries = self.plan.tries(self.policy)
        failure: Optional[EngineFailure] = None
        back_soon = ""
        for n, p in enumerate(tries, 1):
            record.placement, record.provider = p.kind, p.provider
            record.served_model, record.attempts = p.model, n
            _logger.info(
                "inference request %s: %s (%s)", record.request_id, p.public(), p.reason
            )
            attempt = placement.stats().start(p.engine, p.model, self.plan.size)
            record.beside = attempt.beside
            better = any(other.state != "resting" for other in tries[n:])
            try:
                result = await ask(p, attempt, limit if better else None)
            except EngineFailure as e:
                attempt.end()
                self._failed(p, attempt, e)
                failure = e
                back_soon = back_soon or placement.lost(p, e)
                if not e.elsewhere or self._left() < ANOTHER_TRY_SECONDS:
                    break
                continue
            except BaseException:  # the caller went away, or the service stops
                attempt.end()
                raise
            if n > 1:
                router_metrics.FAILOVERS.inc()
            return result
        if back_soon and failure.elsewhere:
            failure = comes_back(back_soon, NO_PLACEMENT_RETRY_AFTER)
        record.status, record.http_status = "engine_error", failure.status
        raise failure

    def _failed(self, p: placement.Placement, attempt, e: EngineFailure) -> None:
        e.tell(attempt)
        router_metrics.FAILURES.labels(p.engine, e.why).inc()
        _logger.warning(
            "inference request %s: engine %s failed (%s)",
            self.record.request_id,
            p.engine,
            e.why,
        )

    async def _call(
        self, p: placement.Placement, stream: bool, stack: contextlib.AsyncExitStack
    ) -> httpx.Response:
        """Send the request to one engine: its answer with status 200, not
        read yet, or EngineFailure. ``stack`` closes what this opens. An
        engine that refuses its key is asked once more if the key in OpenBao
        is a new one, and one that doesn't know "stream_options", without."""
        if p.kind == "local":
            await stack.enter_async_context(placement.queue().slot())
        base, key = await placement.address(p)
        client = placement.engine_client(p)
        usage = (p.provider, p.endpoint) not in _WITHOUT_USAGE
        renewed = False
        while True:
            request = client.build_request(
                "POST",
                base + "/chat/completions",
                content=self._payload(p.model, usage),
                headers=forward_headers(key, stream),
            )
            if self.record.route_us is None:
                self.record.route_us = int((time.perf_counter() - self._since) * 1e6)
            record = self.record
            try:
                with egress.because(
                    "inference",
                    data_class=record.data_class,
                    by=record.principal_id or record.key_id or "",
                    workspace_id=record.workspace_id,
                ):
                    response = await client.send(request, stream=True)
            except httpx.HTTPError as e:
                raise broken(e) from None
            stack.push_async_callback(response.aclose)
            if response.status_code in (400, 422) and usage and self._ask_usage:
                with contextlib.suppress(httpx.HTTPError):
                    if b"stream_options" in await response.aread():
                        _WITHOUT_USAGE.add((p.provider, p.endpoint))
                        usage = False
                        continue
            refuses_the_key = response.status_code in (401, 403)
            if renewed or not refuses_the_key or p.kind != "provider":
                break
            renewed = True
            key = await inference_providers.renewed_api_key(p.provider, p.endpoint, key)
            if key is None:
                break
            await response.aclose()
        if response.status_code != 200:
            try:
                raw = await response.aread()
            except httpx.HTTPError:
                raw = b""
            raise refused(response.status_code, raw, response.headers)
        return response

    def _name_the_model(self, said: Optional[str]) -> None:
        """Where nobody chose a model, the engine uses the one that it has, and
        only its answer says which. Usage and ratings are counted by model."""
        if self.record.served_model is None:
            self.record.served_model = said

    def _served(self, tokens: Optional[int]) -> None:
        """An engine's answer is complete."""
        self._attempt.answered(tokens)
        placement.conversations().served(self._conversation, self.record.provider)

    # --- not streamed ---------------------------------------------------------
    async def complete(self) -> bytes:
        """The answer, JSON as the engine wrote it, or EngineFailure."""
        return await self._in_turn(self._whole, None)

    async def _whole(self, p, attempt, _limit) -> bytes:
        self._attempt = attempt
        async with contextlib.AsyncExitStack() as stack:
            try:
                async with asyncio.timeout(self._left()):
                    response = await self._call(p, False, stack)
                    raw = await response.aread()
            except (httpx.HTTPError, TimeoutError) as e:
                raise broken(e) from None
            try:
                answer = json.loads(raw)
            except ValueError:
                raise cannot_answer("invalid") from None
            error = reported_in_the_answer(answer)
            if error is not None:
                raise refused(*error)
        if isinstance(answer, dict):
            self.record.usage(answer.get("usage"))
        self._name_the_model(named_in(answer))
        self.record.estimate(self.prompt_tokens, None)
        self._served(self.record.completion_tokens)
        attempt.end()
        return raw

    # --- streamed ---------------------------------------------------------------
    async def open(self) -> None:
        """Returns once an engine has sent the first piece of its answer.
        Raises EngineFailure when none does."""
        self.record.status = "interrupted"  # until the answer is complete
        await self._in_turn(self._begin, self.policy["first_token_limit_seconds"])

    async def _begin(self, p, attempt, limit: Optional[float]) -> None:
        self._events = _Events(self._collect, self._ask_usage)
        async with contextlib.AsyncExitStack() as stack:
            try:
                async with asyncio.timeout(limit):
                    response = await self._call(p, True, stack)
                    # Decoded bytes: the engine may compress its answer, and
                    # the caller gets our own headers, not the engine's.
                    self._read = response.aiter_bytes()
                    self._held = await self._first_piece()
            except (httpx.HTTPError, httpx.StreamError, TimeoutError) as e:
                raise broken(e) from None
            attempt.piece()
            self._name_the_model(self._events.model)
            self._attempt = attempt
            self._stack = stack.pop_all()
        record = self.record
        record.first_token_ms = int((time.monotonic() - record.started) * 1000)

    async def _first_piece(self) -> bytes:
        """The beginning of the answer, up to its first piece. An engine can
        still report an error here, after its status 200."""
        held, events = b"", self._events
        async for chunk in self._read:
            held += events.feed(chunk)
            if events.error is not None:
                raise refused(*events.error)
            if events.pieces or events.done or len(held) > MAX_LINE:
                return held
        held += events.rest()
        if events.error is not None:
            raise refused(*events.error)
        if events.pieces or events.done:
            return held
        raise cannot_answer("invalid")

    async def stream(self, opening: asyncio.Task) -> AsyncIterator[bytes]:
        """The response's body. ``opening`` is the task that runs open(); as
        long as it isn't done, a comment line is sent now and then."""
        while not opening.done():
            await asyncio.wait({opening}, timeout=KEEP_ALIVE_SECONDS)
            if not opening.done():
                yield WAITING
        try:
            opening.result()
        except EngineFailure as e:
            self.record.http_status = 200  # the headers were sent already
            yield error_event(e.error)
            return
        async for piece in self._pieces():
            yield piece

    async def _pieces(self) -> AsyncIterator[bytes]:
        events, record = self._events, self.record
        failure: Optional[EngineFailure] = None
        text, self._held = self._held, b""
        while True:
            if events.done:
                # The answer is complete, which is noted before the end mark
                # is passed on: OpenAI clients close the stream as soon as
                # they read it, often before the engine's stream is read to
                # its end.
                self._complete()
            if text:
                yield text
            if events.error is not None:
                break
            try:
                async with asyncio.timeout(STALL_SECONDS):
                    chunk = await anext(self._read)
            except StopAsyncIteration:
                text = events.rest()
                if text:
                    yield text
                break
            except (httpx.HTTPError, httpx.StreamError, TimeoutError) as e:
                failure = broken(e)
                break
            self._attempt.piece()
            text = events.feed(chunk)
        if events.error is not None:
            failure = refused(*events.error)
            record.status = "engine_error"
        if failure is None or events.done:
            self._complete()
            return
        self.broke = True
        engine = self._tried()
        self._failed(engine, self._attempt, failure)
        back_soon = placement.lost(engine, failure)
        if back_soon:
            failure = comes_back(back_soon, NO_PLACEMENT_RETRY_AFTER)
        yield error_event(failure.error)

    def _complete(self) -> None:
        """The engine has ended its streamed answer as it should. How many
        tokens it was is known before the end of the answer is passed on: in
        Anthropic's format, the end says it."""
        self.record.status = "ok"
        self.record.usage(self._events.usage)
        self.record.estimate(self.prompt_tokens, self._events.pieces)

    def said(self) -> list[bytes]:
        """The events of the answer up to now."""
        return self._events.said or []

    @property
    def is_complete(self) -> bool:
        """Whether the engine has ended its streamed answer as it should."""
        return self.record.status == "ok"

    def _tried(self) -> placement.Placement:
        """The engine that is serving, for the log."""
        return self.plan.placements[self.record.attempts - 1]

    @property
    def answered_by(self) -> dict:
        """The model that answers and where it runs, for the caller. An engine
        is not named: that is the administrator's to know."""
        engine = self._tried()
        where = "registered_engine" if engine.kind == "provider" else "own_computers"
        return {"model": self.record.served_model, "where": where}

    async def close(self) -> None:
        """Release the engine's connection and the place in the queue."""
        stack, self._stack = self._stack, None
        if stack is None:
            return
        self.record.usage(self._events.usage)
        # An engine that was cut off says nothing; a piece is about a token.
        self.record.estimate(self.prompt_tokens, self._events.pieces)
        if self.record.status == "ok":
            self._served(self.record.completion_tokens or self._events.pieces)
        self._attempt.end()
        await stack.aclose()


def models_to_ask_for(workspace_id: Optional[str] = None) -> str:
    """A sentence for somebody who asked for a model that isn't there."""
    names = sorted(placement.allowed_models(workspace_id))
    if not names:
        return "There is no model yet: ask your administrator"
    more = ", ..." if len(names) > NAMED_MODELS else ""
    return f"Ask for one of: {', '.join(names[:NAMED_MODELS])}{more}"


def wants_the_engine(body: dict) -> bool:
    """Whether a request asks who answers it: {"nettrades": {"answered_by":
    true}}. The question leaves the body: no engine is sent it."""
    more = body.get("nettrades")
    if not isinstance(more, dict) or "answered_by" not in more:
        return False
    wants = more.pop("answered_by")
    if not more:
        del body["nettrades"]
    if not isinstance(wants, bool):
        raise BadRequest("'nettrades.answered_by' must be true or false")
    return wants


def model_list(workspace_id: Optional[str] = None) -> dict:
    """GET /v1/models: the models that something can serve now and that the
    administrator's rule allows this caller's workspace, and "auto" when it
    stands for one of them. ``default_model``, which OpenAI's list doesn't
    have, is the one that answers a request without a name, or null. Engines'
    names and endpoints are not shown. Raises placement.NoPlacement while the
    rule isn't known."""
    return {
        "object": "list",
        "default_model": placement.default_for(workspace_id),
        "data": [
            {"id": n, "object": "model", "created": 0, "owned_by": "organisation"}
            for n in sorted(placement.allowed_models(workspace_id))
        ],
    }
