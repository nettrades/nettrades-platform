# -*- coding: utf-8 -*-
# FILE: src/core/routes/inference.py
"""The OpenAI-compatible inference API (#26): POST /v1/chat/completions and
GET /v1/models. What happens to a request is described in inference_api.py.

POST /v1/messages takes the same questions in the Anthropic Messages format
(#619). Only the form differs: anthropic_messages.py rewrites the question
before anything else is done with it, and the answer at the end. POST
/v1/responses does the same for the OpenAI Responses format (#823,
openai_responses.py).

Each route declares identity.access.require_access with its scope, so an
application key (#179) reaches it with its scope, workspace and quotas
checked; the service key also works, and so does the access token of somebody
who is signed in, in one of their workspaces. Every answer carries X-Request-Id, the
ID of the request's record in nettrades_inference_request, and Server-Timing
with the router's own time ("route", in milliseconds) once it was sent to an
engine.

A question can be asked in a project (projects.py), can be put to an assistant
that somebody built (assistants.py), can
ask for an answer from the documents of its workspace
(grounding.py), can let the model have what the person wanted to be remembered
(memories.py), and can belong to a conversation that is kept here
(conversations.py).
"""

import asyncio
import logging
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.requests import ClientDisconnect

import anthropic_messages
import assistants
import conversations
import engine_errors
import grounding
import inference_api
import memories
import model_rules
import openai_responses
import placement
import projects
import web_search
from identity import access as identity_access
from routes.conversations import conversation_turn, without_a_record

logger = logging.getLogger(__name__)
router = APIRouter(tags=["inference"])

_INVALID = "invalid_request_error"
_inference = identity_access.require_access("inference", people=True)
_models_read = identity_access.require_access("models:read", people=True)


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


class _Gone(Exception):
    """The caller has closed the connection."""


async def _unless_gone(request: Request, answer):
    """The answer, or _Gone as soon as the caller has left: then the work for
    it stops, and its place at the engine is free. The body was read before, so
    the only thing that can still arrive is that the caller has left."""

    async def left():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    working, leaving = asyncio.create_task(answer), asyncio.create_task(left())
    try:
        await asyncio.wait({working, leaving}, return_when=asyncio.FIRST_COMPLETED)
        if not working.done() and leaving.exception() is None:
            raise _Gone
        return await working  # also when it can't be seen whether they left
    finally:
        for task in (working, leaving):
            task.cancel()
        await asyncio.wait({working, leaving})


@router.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    caller: identity_access.Caller = Depends(_inference),
):
    return await _chat(request, caller)


async def _chat(request: Request, caller, check=None) -> Response:
    """The answer to a chat completion. ``check`` reads the body of another
    format (inference_api.read_body)."""
    started = time.monotonic()
    request_id = inference_api.new_request_id()
    headers = {"X-Request-Id": request_id, "Cache-Control": "no-store"}

    try:
        body = await inference_api.read_body(
            request.stream(), request.headers.get("content-length"), check
        )
    except inference_api.BadRequest as e:
        return JSONResponse(
            engine_errors.error_body(e.message, "invalid_request_error"),
            status_code=e.status,
            headers=headers,
        )
    except ClientDisconnect:  # the caller left before the body was complete
        return Response(status_code=400, headers=headers)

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
    request.state.inference = record  # for an answer in another format
    pool = _pool(request)
    turn = None
    try:
        try:
            asked = conversations.taken_from(body)
        except conversations.Invalid as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        if asked is not None:
            turn = await conversation_turn(pool, caller, asked, body["messages"])
            body["messages"] = turn.messages
        else:
            await without_a_record(pool, caller)
    except HTTPException as e:
        kind = "service_unavailable" if e.status_code == 503 else _INVALID
        return JSONResponse(
            engine_errors.error_body(e.detail, kind, "conversation"),
            status_code=e.status_code,
            headers=headers,
        )
    if turn is None:
        return await _answer(request, pool, caller, body, record, headers, None)

    # However this ends, the conversation says how.
    async def no_answer():
        await turn.keep({"content": "", "request": request_id}, "failed")

    try:
        response = await _answer(request, pool, caller, body, record, headers, turn)
    except BaseException:
        await _finish(no_answer)
        raise
    if not isinstance(response, _Stream):
        await _finish(no_answer)  # nothing, when the answer is stored
    return response


async def answer_of_a_version(
    request: Request, caller, assistant_id: str, version: int, question: str
) -> Response:
    """What a version of the person's own assistant answers, for its checks
    (routes/studio.py). It is a question like any other: with the person's
    rights, the organisation's rules and a place in the queue. Only the version
    can be one that isn't in use yet. The temperature is 0, so that the same
    version answers as evenly as the model can."""
    body = inference_api.check_body(
        {
            "messages": [{"role": "user", "content": question}],
            "temperature": 0,
            grounding.FIELD: {"assistant": assistant_id},
        }
    )
    record = inference_api.Record(
        request_id=inference_api.new_request_id(),
        key_id=caller.key_id,
        principal_id=caller.principal_id,
        workspace_id=caller.workspace_id,
        model=None,
        data_class=inference_api.data_class_of(request.headers),
        stream=False,
        started=time.monotonic(),
    )
    headers = {"X-Request-Id": record.request_id, "Cache-Control": "no-store"}
    pool = _pool(request)
    return await _answer(
        request, pool, caller, body, record, headers, None, version=version
    )


async def _answer(
    request: Request,
    pool,
    caller,
    body: dict,
    record,
    headers: dict,
    turn,
    *,
    version: Optional[int] = None,
) -> Response:
    """The answer to a checked body. turn: the conversation it belongs to.
    version: of the assistant that it names, when it isn't the one in use."""
    request_id, stream = record.request_id, record.stream

    def about(sources) -> dict:
        """What NETTRADES says about an answer, beside it."""
        return {
            **({} if turn is None else {"conversation": turn.public()}),
            **({} if sources is None else {"sources": sources}),
            **({} if searched is None else {"searched": searched}),
            **({} if remembered is None else {"memories": remembered}),
            **({} if assistant is None else {"assistant": assistant.public()}),
            **({} if project is None else {"project": project.public()}),
        }

    def timed() -> dict:
        if record.route_us is not None:
            headers["Server-Timing"] = f"route;dur={record.route_us / 1000:.3f}"
        return headers

    def refusal(error: dict, status: int, **more) -> JSONResponse:
        if turn is not None:
            error = {**error, conversations.FIELD: about(None)}
        return JSONResponse(error, status_code=status, headers={**timed(), **more})

    def only_people(what: str, code: str) -> JSONResponse:
        """The answer to a key or a service that asks for what belongs to a
        person who is signed in, in one of their workspaces."""
        return refusal(
            engine_errors.error_body(
                f"only a person who is signed in {what}", "invalid_request_error", code
            ),
            403,
        )

    is_person = caller.kind == "principal" and bool(caller.workspace_id)
    asked, sources, remembered = body["messages"], None, None
    searched = None  # the words that were sent to the web
    assistant = project = None
    missing = "the assistant can't be used right now", "assistant_unavailable"
    try:
        names_engine = inference_api.wants_the_engine(body)
        wants_memory = memories.taken_from(body)
        named_assistant = assistants.taken_from(body)
        named_project = projects.taken_from(body)
        wants_web = web_search.taken_from(body)
        documents = grounding.taken_from(body)
        if turn is not None and turn.web:
            # Nothing of the organisation gets into a chat that searches the web.
            if wants_memory or named_assistant or named_project or documents:
                raise web_search.Invalid(web_search.APART)
        elif wants_web:
            raise web_search.Invalid(web_search.NOT_HERE)
        if named_assistant is not None:
            if not is_person:
                return only_people("can ask an assistant", "assistant_not_allowed")
            assistant = await assistants.of(
                pool, caller.principal_id, caller.workspace_id, named_assistant, version
            )
            assistant.put_into(body)
            asked = body["messages"]
            documents = documents or assistant.documents
            record.model = body.get("model")
            record.assistant_id = assistant.assistant_id
            record.assistant_version = assistant.version
            if turn is not None:
                turn.assistant = assistant.public()
        if turn is not None:
            # The chat says which project it is in, not the program: a chat of
            # one project never gets the documents of another.
            if named_project not in (None, turn.project_id):
                raise projects.Invalid("this conversation isn't in that project")
            named_project = turn.project_id
        if named_project is not None:
            missing = "the project can't be used right now", "project_unavailable"
            if not is_person:
                return only_people("has projects", "project_not_allowed")
            project = await projects.of(
                pool, caller.principal_id, caller.workspace_id, named_project
            )
            project.put_into(body)
            asked = body["messages"]
            documents = grounding.in_project(documents, project.files)
        if wants_memory and not is_person:
            return only_people("has a memory", "memory_not_allowed")
        if documents is not None:
            missing = (
                "the documents can't be searched right now",
                "documents_unavailable",
            )
            # A key is for the models only: what it may read is its owner's to
            # say, and there is no way yet to say it.
            if caller.key_id is not None:
                return refusal(
                    engine_errors.error_body(
                        "an API key can't read the documents of a workspace",
                        "invalid_request_error",
                        "documents_not_allowed",
                    ),
                    403,
                )
            sources = await grounding.ground(
                pool,
                body,
                documents,
                caller.workspace_id,
                person=caller.principal_id if project is not None else None,
                project_id=None if project is None else project.project_id,
            )
            if turn is not None:
                turn.sources = sources
        if wants_web:
            missing = "the web can't be searched right now", "web_unavailable"
            searched, sources = await web_search.ground(
                pool,
                body,
                workspace_id=caller.workspace_id,
                asked_by=caller.principal_id,
            )
            turn.searched, turn.sources = searched, sources
        if wants_memory:
            missing = "the memory can't be used right now", "memory_unavailable"
            remembered = await memories.use(
                pool,
                body,
                grounding.question_of(asked),
                caller.principal_id,
                caller.workspace_id,
            )
            if turn is not None:
                turn.memories = remembered
    except assistants.NotFound as e:
        return refusal(
            engine_errors.error_body(
                str(e), "invalid_request_error", "assistant_not_found"
            ),
            404,
        )
    except projects.NotFound as e:
        return refusal(
            engine_errors.error_body(
                str(e), "invalid_request_error", "project_not_found"
            ),
            404,
        )
    except (
        assistants.Invalid,
        projects.Invalid,
        grounding.Invalid,
        memories.Invalid,
        inference_api.BadRequest,
    ) as e:
        return refusal(engine_errors.error_body(str(e), "invalid_request_error"), 422)
    except web_search.Unavailable as e:
        return refusal(
            engine_errors.error_body(str(e), "service_unavailable", missing[1]), 503
        )
    except Exception:
        # Never an answer without what was asked for.
        logger.exception("inference request %s: %s", request_id, missing[1])
        return refusal(
            engine_errors.error_body(missing[0], "service_unavailable", missing[1]),
            503,
        )

    try:
        exchange = inference_api.Exchange(
            body,
            record,
            caller.key_id or caller.principal_id,
            asked,
            collect=turn is not None,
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
    except placement.ModelNotFound as e:
        # OpenAI's answer for a name that it doesn't know.
        record.status, record.http_status = "no_placement", 404
        await inference_api.write(pool, record)
        there = inference_api.models_to_ask_for(caller.workspace_id)
        return refusal(
            engine_errors.error_body(
                f"{e.message}. {there}", "invalid_request_error", e.code
            ),
            404,
        )
    except placement.NoPlacement as e:
        logger.warning("inference request %s: no placement: %s", request_id, e)
        record.status, record.http_status = "no_placement", 503
        await inference_api.write(pool, record)
        return refusal(
            engine_errors.error_body(e.message, "no_placement", e.code),
            503,
            **{"Retry-After": str(inference_api.NO_PLACEMENT_RETRY_AFTER)},
        )

    if not stream:
        try:
            result = await _unless_gone(request, exchange.complete())
        except _Gone:
            record.status, record.http_status = "interrupted", 499
            record.estimate(exchange.prompt_tokens, None)
            await inference_api.write(pool, record)
            if turn is not None:
                said = {"content": "", "request": request_id}
                await turn.keep(said, "stopped")
            return Response(status_code=499, headers=headers)  # nobody reads it
        except engine_errors.EngineFailure as e:
            await inference_api.write(pool, record)
            return refusal(e.error, e.status, **e.headers())
        await inference_api.write(pool, record)
        if turn is not None:
            said = conversations.answer_of([result]) | {"request": request_id}
            await turn.keep(said, "complete")
        beside = about(sources)
        if names_engine:
            beside["answered_by"] = exchange.answered_by
        if beside:
            result = grounding.beside(result, beside)
        return Response(result, media_type="application/json", headers=timed())

    # The first piece comes from whichever engine gives one. If it takes
    # long, the answer's headers go out before it (Exchange.stream).
    opening = asyncio.create_task(exchange.open())

    async def keep(state: str) -> None:
        said = conversations.answer_of(exchange.said()) | {"request": request_id}
        await turn.keep(said, state)

    async def kept(answer):
        """The answer, which is stored before the person reads that it is
        complete: their next question follows it."""
        async for piece in answer:
            if exchange.is_complete and turn.kept is None:
                await keep("complete")
                yield grounding.event(about(None))
            yield piece

    async def named(answer):
        """The answer, and before its first piece who gives it. That is known
        once an engine has begun: one that fails before is not named."""
        told = False
        async for piece in answer:
            if not told and opening.done() and opening.exception() is None:
                told = True
                yield grounding.event({"answered_by": exchange.answered_by})
            yield piece

    async def cleanup():
        opening.cancel()
        await asyncio.wait({opening})
        if not opening.cancelled():
            opening.exception()  # looked at here if nobody has
        if turn is not None and turn.kept is None:
            if exchange.is_complete:
                await keep("complete")
            else:
                left = record.status == "interrupted" and not exchange.broke
                await keep("stopped" if left else "failed")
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
    answer = exchange.stream(opening)
    if names_engine:
        answer = named(answer)
    if turn is not None:
        answer = kept(answer)
    return _Stream(
        grounding.first(about(sources), answer) if about(sources) else answer,
        cleanup,
        media_type="text/event-stream",
        headers={**timed(), "X-Accel-Buffering": "no"},
    )


# The Anthropic Messages format (#619). Its routes have a router of their own,
# so that a refused key is answered in that format too.
messages_router = APIRouter(tags=["inference"], route_class=anthropic_messages.Route)


class _Question:
    """A question in Anthropic's format, read as a chat completion."""

    def __init__(self, counting: bool = False):
        self._counting = counting
        self.shows_thinking = False
        self.tokens = 0  # about how many it has

    def read(self, body) -> dict:
        chat = anthropic_messages.to_chat(body, counting=self._counting)
        self.shows_thinking = anthropic_messages.shows_thinking(body)
        self.tokens = anthropic_messages.tokens_of(chat)
        return chat


@messages_router.post("/v1/messages")
async def messages(
    request: Request,
    caller: identity_access.Caller = Depends(_inference),
):
    """A question in the Anthropic Messages format, streamed or not."""
    question = _Question()
    response = await _chat(request, caller, question.read)
    return anthropic_messages.response_of(
        response,
        getattr(request.state, "inference", None),
        question.shows_thinking,
        question.tokens,
    )


@messages_router.post("/v1/messages/count_tokens")
async def count_tokens(
    request: Request,
    caller: identity_access.Caller = Depends(_inference),
):
    """About how many tokens a question has, rather too many than too few. No
    engine is asked, because each model counts in its own way and which one answers is
    decided only when the question is asked."""
    question = _Question(counting=True)
    headers = {"X-Request-Id": inference_api.new_request_id()}
    try:
        await inference_api.read_body(
            request.stream(), request.headers.get("content-length"), question.read
        )
    except inference_api.BadRequest as e:
        return anthropic_messages.refusal(e.status, e.message, headers)
    except ClientDisconnect:
        return Response(status_code=400, headers=headers)
    return JSONResponse({"input_tokens": question.tokens}, headers=headers)


@router.post("/v1/responses")
async def responses(
    request: Request,
    caller: identity_access.Caller = Depends(_inference),
):
    """A question in the OpenAI Responses format, streamed or not (#823)."""
    asked: dict = {}

    def read(body) -> dict:
        chat = openai_responses.to_chat(body)
        asked.update(openai_responses.repeated(body))
        return chat

    response = await _chat(request, caller, read)
    record = getattr(request.state, "inference", None)
    return openai_responses.response_of(response, record, asked)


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
