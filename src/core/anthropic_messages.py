# =============================================================================
# FILE: src/core/anthropic_messages.py
# PURPOSE:
#   The Anthropic Messages format on the Coordinator (#619; ADR-044 decision 5):
#   a program that was written for Claude's API works with the organisation's
#   own models once it has another base URL and a NETTRADES key. Nothing is
#   sent to Anthropic: this is only the way a question and its answer are
#   written.
#
#     POST /v1/messages                 streamed or not
#     POST /v1/messages/count_tokens    about how many tokens a question has
#
#   Where the translation is. A question is rewritten as an OpenAI chat
#   completion before anything else happens to it, and the answer is rewritten
#   on its way out. What lies between is the same as for
#   POST /v1/chat/completions (inference_api.py, routes/inference.py): the
#   rules for models, the choice of the engine, another engine when one fails,
#   quotas, records, and the stop when the caller leaves. So every engine can
#   serve this format, and an engine needs no knowledge of it.
#
#   What can't be done here is refused with a sentence that says so: tools that
#   run at Anthropic, PDF files, and pictures given as an address, because the
#   Coordinator fetches nothing from the web for a question. Fields that only
#   tune Anthropic's own service (metadata, cache_control, service_tier, ...)
#   have no effect; docs/developer/inference-api.md lists them.
#
#   to_chat()      a question as the body of a chat completion
#   message()      a complete answer as an Anthropic message
#   events()       a streamed answer as Anthropic's events
#   Route          answers in Anthropic's form when a key is refused
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import re
import time
from typing import Any, AsyncIterator, Iterator, Optional

from fastapi import HTTPException
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute

import inference_api
from inference_api import BadRequest

# Fields that ask for something which would change the answer and which isn't
# done here. Leaving them out without a word would give a wrong answer.
_NOT_HERE = {
    "container": "containers",
    "mcp_servers": "MCP servers that the model's service calls",
    "nettrades": "conversations and documents of NETTRADES",
    "thread": "message threads",
}

# Settings that mean the same in both formats, or that engines take as well.
_SAME = ("model", "max_tokens", "stream", "temperature", "top_p", "top_k")

_TOOL_CHOICE = {"auto": "auto", "any": "required", "none": "none"}

_PICTURE = re.compile(r"image/[a-z0-9.+-]{1,40}")

# Why the model stopped.
_STOPPED = {
    "stop": "end_turn",
    "length": "max_tokens",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "content_filter": "refusal",
}

# About what a model's template writes around each message, and once around the
# tools. Qwen 3.5 adds some 200 tokens when there is a tool.
_AROUND_A_MESSAGE = 8
_AROUND_THE_TOOLS = 300

_BROKEN_CALL = "the model wrote a tool call that can't be read; ask again"


# -----------------------------------------------------------------------------
# The question
# -----------------------------------------------------------------------------
def _objects(value: Any, where: str) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise BadRequest(f"{where} must be a list of objects")
    return value


def _string(block: dict, field: str, where: str) -> str:
    value = block.get(field)
    if not isinstance(value, str):
        raise BadRequest(f"{where}.{field} must be text")
    return value


def _blocks(content: Any, where: str) -> list[dict]:
    """The blocks of a content, which can also be a plain text."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return _objects(content, where)


def _only_text(content: Any, where: str) -> str:
    texts = []
    for i, block in enumerate(_blocks(content, where)):
        if block.get("type") != "text":
            raise BadRequest(f"{where}[{i}] must be a text block")
        texts.append(_string(block, "text", f"{where}[{i}]"))
    return "\n\n".join(texts)


def _picture(block: dict, where: str) -> dict:
    source = block.get("source")
    if not isinstance(source, dict) or source.get("type") != "base64":
        raise BadRequest(
            f"{where}: send the picture itself (a 'base64' source); nothing is"
            " fetched from an address or a file ID"
        )
    kind = _string(source, "media_type", f"{where}.source")
    if not _PICTURE.fullmatch(kind):
        raise BadRequest(f"{where}.source.media_type must be the type of a picture")
    data = _string(source, "data", f"{where}.source")
    return {"type": "image_url", "image_url": {"url": f"data:{kind};base64,{data}"}}


def _document(block: dict, where: str) -> list[dict]:
    source = block.get("source")
    kind = source.get("type") if isinstance(source, dict) else None
    if kind == "text":
        inside = [{"type": "text", "text": _string(source, "data", f"{where}.source")}]
    elif kind == "content":
        inside = _parts(source.get("content"), f"{where}.source.content")
    else:
        raise BadRequest(
            f"{where}: send a document as text; PDF files, addresses and file IDs"
            " can't be read here"
        )
    about = [block[f] for f in ("title", "context") if isinstance(block.get(f), str)]
    return [{"type": "text", "text": text} for text in about] + inside


def _parts(content: Any, where: str) -> list[dict]:
    """Blocks that a person or a tool gives a model to read, as the parts of an
    OpenAI message."""
    parts: list[dict] = []
    for i, block in enumerate(_blocks(content, where)):
        at, kind = f"{where}[{i}]", block.get("type")
        if kind == "text":
            parts.append({"type": "text", "text": _string(block, "text", at)})
        elif kind == "image":
            parts.append(_picture(block, at))
        elif kind == "document":
            parts += _document(block, at)
        elif kind == "search_result":
            about = [_string(block, "title", at), _string(block, "source", at)]
            text = _only_text(block.get("content"), f"{at}.content")
            parts.append({"type": "text", "text": "\n".join([*about, text])})
        else:
            raise BadRequest(f"{at}: blocks of the type {kind!r} can't be used here")
    return parts


def _content(parts: list[dict]) -> Any:
    """Parts as the content of a message: a plain text where that is enough,
    which every model's template takes."""
    if all(p["type"] == "text" for p in parts):
        return "\n\n".join(p["text"] for p in parts)
    return parts


def _of_user(content: Any, where: str) -> list[dict]:
    """The results of tools, each a message of its own, and then what the
    person says. A result can only be text in the OpenAI format, so its
    pictures come at the start of what follows."""
    results, pictures, said = [], [], []
    for i, block in enumerate(_blocks(content, where)):
        at = f"{where}[{i}]"
        if block.get("type") != "tool_result":
            said += _parts([block], at)
            continue
        parts = _parts(block.get("content", ""), f"{at}.content")
        text = _content([p for p in parts if p["type"] == "text"])
        if block.get("is_error") is True or block.get("status") == "failed":
            text = f"Error: {text}"
        call = _string(block, "tool_use_id", at)
        results.append({"role": "tool", "tool_call_id": call, "content": text})
        pictures += [p for p in parts if p["type"] != "text"]
    if pictures or said or not results:
        results.append({"role": "user", "content": _content(pictures + said)})
    return results


def _of_assistant(content: Any, where: str) -> list[dict]:
    texts, calls = [], []
    for i, block in enumerate(_blocks(content, where)):
        at, kind = f"{where}[{i}]", block.get("type")
        if kind == "text":
            texts.append(_string(block, "text", at))
        elif kind == "tool_use":
            if not isinstance(block.get("input"), dict):
                raise BadRequest(f"{at}.input must be an object")
            try:
                given = json.dumps(block["input"], ensure_ascii=False, allow_nan=False)
            except ValueError:
                raise BadRequest(
                    f"{at}.input holds a number JSON can't carry"
                ) from None
            name = _string(block, "name", at)
            calls.append(
                {
                    "id": _string(block, "id", at),
                    "type": "function",
                    "function": {"name": name, "arguments": given},
                }
            )
        elif kind not in ("thinking", "redacted_thinking"):
            raise BadRequest(f"{at}: blocks of the type {kind!r} can't be used here")
    # What a model thought before isn't given to it again: its words and its
    # tool calls are what counts.
    if not texts and not calls:
        return []
    message = {"role": "assistant", "content": "\n\n".join(texts) if texts else None}
    return [{**message, "tool_calls": calls} if calls else message]


def _messages(body: dict) -> list[dict]:
    """The messages. Everything that the operator says comes first and in one
    message, also what was added later: many models read no other place, and
    it must not become the word of a person."""
    operator = []
    if body.get("system") is not None:
        operator.append(_only_text(body["system"], "system"))
    messages: list[dict] = []
    for i, m in enumerate(_objects(body.get("messages"), "'messages'")):
        where, role = f"messages[{i}].content", m.get("role")
        if role == "user":
            messages += _of_user(m.get("content"), where)
        elif role == "assistant":
            messages += _of_assistant(m.get("content"), where)
        elif role == "system":
            operator.append(_only_text(m.get("content"), where))
        else:
            raise BadRequest(f"messages[{i}].role must be user, assistant or system")
    if not messages:
        raise BadRequest("'messages' must hold a message to answer")
    text = "\n\n".join(t for t in operator if t)
    return [{"role": "system", "content": text}, *messages] if text else messages


def _tools(tools: Any) -> list[dict]:
    out = []
    for i, tool in enumerate(_objects(tools, "'tools'")):
        where, kind = f"tools[{i}]", tool.get("type")
        if kind not in (None, "custom"):
            raise BadRequest(
                f"{where}: {kind!r} is a tool of Anthropic's own service. Give the"
                " tool a name, a description and an input_schema, and run it yourself"
            )
        if not isinstance(tool.get("input_schema"), dict):
            raise BadRequest(f"{where}.input_schema must be a JSON schema")
        function = {
            "name": _string(tool, "name", where),
            "parameters": tool["input_schema"],
        }
        if tool.get("description") is not None:
            function["description"] = _string(tool, "description", where)
        if tool.get("strict") is True:
            function["strict"] = True
        out.append({"type": "function", "function": function})
    return out


def _tool_choice(choice: Any) -> dict:
    kind = choice.get("type") if isinstance(choice, dict) else None
    if kind == "tool":
        name = _string(choice, "name", "tool_choice")
        out = {"tool_choice": {"type": "function", "function": {"name": name}}}
    elif isinstance(kind, str) and kind in _TOOL_CHOICE:
        out = {"tool_choice": _TOOL_CHOICE[kind]}
    else:
        raise BadRequest("'tool_choice.type' must be auto, any, tool or none")
    if choice.get("disable_parallel_tool_use") is True:
        out["parallel_tool_calls"] = False
    return out


def _answer_format(body: dict) -> Optional[dict]:
    """A JSON schema that the answer must follow."""
    config = body.get("output_config")
    asked = config.get("format") if isinstance(config, dict) else None
    asked = asked or body.get("output_format")  # its older place
    if asked is None:
        return None
    schema = asked.get("schema") if isinstance(asked, dict) else None
    if not isinstance(schema, dict) or asked.get("type") != "json_schema":
        raise BadRequest(
            "'output_config.format' must have the type json_schema and a schema"
        )
    named = {"name": "answer", "schema": schema, "strict": True}
    return {"type": "json_schema", "json_schema": named}


def to_chat(body: Any, *, counting: bool = False) -> dict:
    """A question in Anthropic's format as the body of a chat completion, which
    was checked like any other. ``counting``: it is only to be counted, so it
    needs no max_tokens. Raises BadRequest."""
    if not isinstance(body, dict):
        raise BadRequest("the body must be a JSON object")
    for field, what in _NOT_HERE.items():
        if body.get(field):
            raise BadRequest(f"'{field}': {what} can't be used with this format here")
    if body.get("max_tokens") is None and not counting:
        raise BadRequest("'max_tokens' is needed: the longest answer you want")
    chat = {f: body[f] for f in _SAME if body.get(f) is not None}
    chat["messages"] = _messages(body)
    if body.get("tools"):
        chat["tools"] = _tools(body["tools"])
        if body.get("tool_choice") is not None:
            chat |= _tool_choice(body["tool_choice"])
    stops = body.get("stop_sequences")
    if stops:
        if not isinstance(stops, list) or not all(isinstance(s, str) for s in stops):
            raise BadRequest("'stop_sequences' must be a list of texts")
        chat["stop"] = stops
    answer_format = _answer_format(body)
    if answer_format is not None:
        chat["response_format"] = answer_format
    return inference_api.check_body(chat)


def tokens_of(chat: dict) -> int:
    """About how many tokens a question has, rather too many than too few: a
    program that counts wants to know whether it still fits."""
    tokens = inference_api.needs_of(chat).prompt_tokens
    tokens += _AROUND_A_MESSAGE * len(chat["messages"])
    return tokens + (_AROUND_THE_TOOLS if chat.get("tools") else 0)


def shows_thinking(body: dict) -> bool:
    """Whether the caller wants to read what the model thinks. Like Anthropic's
    API, an answer has it only when it was asked for."""
    asked = body.get("thinking")
    if not isinstance(asked, dict) or asked.get("display") == "omitted":
        return False
    return asked.get("type") in ("enabled", "adaptive")


# -----------------------------------------------------------------------------
# The answer
# -----------------------------------------------------------------------------
def _message_id(request_id: str) -> str:
    return "msg_" + request_id.removeprefix("req_")


def _head(record, content: list, stop: Optional[str], used: tuple[int, int]) -> dict:
    return {
        "id": _message_id(record.request_id),
        "type": "message",
        "role": "assistant",
        "model": record.served_model or record.model or "",
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": used[0], "output_tokens": used[1]},
    }


def _used(record) -> tuple[int, int]:
    return record.prompt_tokens or 0, record.completion_tokens or 0


def _why(choice: dict, called: bool) -> tuple[str, Optional[str]]:
    """The stop reason, and the stop sequence where the engine names it. Some
    engines say "stop" also when the model calls a tool."""
    said = choice.get("finish_reason")
    reason = _STOPPED.get(said, "end_turn") if isinstance(said, str) else "end_turn"
    if reason == "end_turn" and called:
        return "tool_use", None
    word = choice.get("stop_reason")
    if reason == "end_turn" and isinstance(word, str) and word:
        return "stop_sequence", word
    return reason, None


def _thought(said: dict) -> str:
    """What the model thought: engines have two names for it."""
    thought = said.get("reasoning_content") or said.get("reasoning")
    return thought if isinstance(thought, str) else ""


def _input(arguments: Any) -> Optional[dict]:
    """What a tool is called with, or None when that can't be read. No
    arguments at all are an empty object."""
    if isinstance(arguments, dict):
        return arguments
    try:
        value = json.loads(arguments or "{}")
    except (TypeError, ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


class Unreadable(Exception):
    """The engine's answer can't be written as a message."""


def message(raw: bytes, record, thinking: bool) -> dict:
    """A complete chat completion as an Anthropic message."""
    try:
        choice = json.loads(raw)["choices"][0]
        said = choice["message"]
        calls = [c["function"] for c in said.get("tool_calls") or ()]
        named = [(c["name"], c.get("arguments")) for c in calls]
        ids = [c.get("id") for c in said.get("tool_calls") or ()]
    except (ValueError, LookupError, TypeError, AttributeError):
        raise Unreadable("the engine could not answer") from None
    content: list[dict] = []
    if thinking and _thought(said):
        thought = {"type": "thinking", "thinking": _thought(said), "signature": ""}
        content.append(thought)
    if isinstance(said.get("content"), str) and said["content"]:
        content.append({"type": "text", "text": said["content"]})
    stop, word = _why(choice, bool(named))
    for n, (name, arguments) in enumerate(named):
        given = _input(arguments)
        if given is None:
            if stop == "max_tokens":
                break  # cut off in the middle of the call: there is none to run
            raise Unreadable(_BROKEN_CALL)
        call = {"type": "tool_use", "id": _call_id(ids[n], record, n)}
        content.append({**call, "name": name, "input": given})
    return {**_head(record, content, stop, _used(record)), "stop_sequence": word}


def _call_id(given: Any, record, n: int) -> str:
    """The ID of a tool call. An engine that gives none gets one here, which
    the answer of the tool then names."""
    if isinstance(given, str) and given:
        return given
    return f"toolu_{record.request_id.removeprefix('req_')}_{n}"


def _event(name: str, **more) -> bytes:
    data = json.dumps({"type": name, **more}, ensure_ascii=False)
    return f"event: {name}\ndata: {data}\n\n".encode("utf-8", "replace")


class _Writer:
    """Turns the pieces of a streamed chat completion into events. One block is
    open at a time: what the model thinks, its text, or a tool call."""

    def __init__(self, record, thinking: bool, asked: int):
        self._record, self._thinking = record, thinking
        self._asked = asked  # about how many tokens the question has
        self._begun = self.over = False
        self._open: Any = None  # "thinking", "text", or the number of a call
        self._blocks = 0
        self._calls: dict[int, dict] = {}
        self._last: dict = {}  # the choice that says why the model stopped

    def line(self, line: bytes) -> Iterator[bytes]:
        if self.over or not line.startswith(b"data:"):
            return
        data = line[5:].strip()
        if data == b"[DONE]":
            yield from self.end()
            return
        try:
            piece = json.loads(data)
        except (ValueError, RecursionError):
            return
        if not isinstance(piece, dict):
            return
        if piece.get("error"):
            yield self._failed(piece)
            return
        if not self._begun:
            self._begun = True
            head = _head(self._record, [], None, (self._asked, 0))
            yield _event("message_start", message=head)
        choices = piece.get("choices")
        if not isinstance(choices, list) or not choices:
            return
        choice = choices[0] if isinstance(choices[0], dict) else {}
        said = choice.get("delta")
        if isinstance(said, dict):
            yield from self._said(said)
        if choice.get("finish_reason"):
            self._last = choice

    def _said(self, said: dict) -> Iterator[bytes]:
        thought = _thought(said) if self._thinking else ""
        if thought:
            block = {"type": "thinking", "thinking": "", "signature": ""}
            yield from self._in("thinking", block)
            yield self._more({"type": "thinking_delta", "thinking": thought})
        text = said.get("content")
        if isinstance(text, str) and text:
            yield from self._in("text", {"type": "text", "text": ""})
            yield self._more({"type": "text_delta", "text": text})
        for part in said.get("tool_calls") or ():
            if isinstance(part, dict):
                yield from self._call(part)

    def _call(self, part: dict) -> Iterator[bytes]:
        n = part.get("index")
        n = n if isinstance(n, int) else 0
        function = part.get("function")
        function = function if isinstance(function, dict) else {}
        call = self._calls.setdefault(n, {"name": None, "arguments": "", "sent": 0})
        call["name"] = call["name"] or function.get("name")
        call["id"] = call.get("id") or part.get("id")
        if isinstance(function.get("arguments"), str):
            call["arguments"] += function["arguments"]
        if not call["name"]:
            return  # its name is still to come
        if n != self._open:
            if call["sent"]:
                yield self._failed({"error": {"message": _BROKEN_CALL}})
                return
            block = {"type": "tool_use", "id": _call_id(call["id"], self._record, n)}
            yield from self._in(n, {**block, "name": call["name"], "input": {}})
        new = call["arguments"][call["sent"] :]
        if new:
            call["sent"] += len(new)
            yield self._more({"type": "input_json_delta", "partial_json": new})

    def _in(self, what: Any, block: dict) -> Iterator[bytes]:
        """Opens a block, unless it is the one that is open."""
        if self._open == what:
            return
        yield from self._close()
        self._open = what
        yield _event("content_block_start", index=self._blocks, content_block=block)

    def _more(self, delta: dict) -> bytes:
        return _event("content_block_delta", index=self._blocks, delta=delta)

    def _close(self) -> Iterator[bytes]:
        if self._open is not None:
            yield _event("content_block_stop", index=self._blocks)
            self._open, self._blocks = None, self._blocks + 1

    def _failed(self, piece: dict) -> bytes:
        self.over = True
        return _event("error", **error(500, piece, self._record.request_id, True))

    def end(self) -> Iterator[bytes]:
        """The end of the message, once."""
        if self.over or not self._begun:
            return
        stop, word = _why(self._last, bool(self._calls))
        whole = all(_input(c["arguments"]) is not None for c in self._calls.values())
        if not whole and stop != "max_tokens":
            yield self._failed({"error": {"message": _BROKEN_CALL}})
            return
        yield from self._close()
        self.over = True
        given, written = _used(self._record)
        yield _event(
            "message_delta",
            delta={"stop_reason": stop, "stop_sequence": word},
            usage={"input_tokens": given, "output_tokens": written},
        )
        yield _event("message_stop")


async def events(
    pieces: AsyncIterator[bytes], record, thinking: bool, asked: int
) -> AsyncIterator[bytes]:
    """A streamed chat completion as Anthropic's events. ``asked``: about how
    many tokens the question has; the end of the message has the engine's own
    count. A comment line keeps the connection open while the model thinks and
    the caller didn't ask to read that."""
    writer = _Writer(record, thinking, asked)
    told = time.monotonic()
    async for text in pieces:
        out = b"".join(e for line in text.splitlines() for e in writer.line(line))
        quiet = time.monotonic() - told > inference_api.KEEP_ALIVE_SECONDS
        if not out and (text == inference_api.WAITING or quiet):
            out = inference_api.WAITING
        if out:
            told = time.monotonic()
            yield out
    for event in writer.end():
        yield event


# -----------------------------------------------------------------------------
# Errors and responses
# -----------------------------------------------------------------------------
_KIND = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
    503: "overloaded_error",
    504: "timeout_error",
}


def error(status: int, body: Any, request_id: str = "", in_stream=False) -> dict:
    """An OpenAI error, or a sentence, as Anthropic's. In an answer that has
    begun there is no status, and what kind of error it is says its type."""
    said = body.get("error") if isinstance(body, dict) else {"message": body}
    said = said if isinstance(said, dict) else {}
    kind = _KIND.get(status)
    if in_stream and said.get("type") == "no_placement":
        kind = "overloaded_error"
    elif in_stream and said.get("type") == "invalid_request_error":
        kind = "invalid_request_error"
    if kind is None:
        kind = "invalid_request_error" if 400 <= status < 500 else "api_error"
    out = {"type": kind, "message": str(said.get("message") or "the request failed")}
    if said.get("code"):
        out["details"] = {"error_code": said["code"]}
    more = {"request_id": request_id} if request_id else {}
    if in_stream:  # the event has its own type
        return {"error": out, **more}
    return {"type": "error", "error": out, **more}


def _headers(headers) -> dict:
    """The headers of the other format's answer, and the name under which
    Anthropic's libraries look for the request's ID."""
    own = ("content-length", "content-type")
    kept = {k.lower(): v for k, v in headers.items() if k.lower() not in own}
    request_id = kept.get("x-request-id")
    return {**kept, "request-id": request_id} if request_id else kept


def refusal(status: int, body: Any, headers) -> JSONResponse:
    status = 400 if status == 422 else status  # Anthropic has no 422
    headers = _headers(headers)
    return JSONResponse(
        error(status, body, headers.get("request-id", "")),
        status_code=status,
        headers=headers,
    )


def response_of(response: Response, record, thinking: bool, asked: int) -> Response:
    """The answer of the chat-completions path in Anthropic's form. record: of
    the request, or None when it wasn't one."""
    if hasattr(response, "body_iterator"):
        response.body_iterator = events(response.body_iterator, record, thinking, asked)
        response.headers["request-id"] = record.request_id
        return response
    if not response.body:
        return response  # the caller has left: nobody reads it
    if response.status_code != 200:
        return refusal(
            response.status_code, json.loads(response.body), response.headers
        )
    try:
        answer = message(response.body, record, thinking)
    except Unreadable as e:
        return refusal(502, str(e), response.headers)
    return JSONResponse(answer, headers=_headers(response.headers))


class Route(APIRoute):
    """A refused key, or a quota that is used up, in Anthropic's form too."""

    def get_route_handler(self):
        answer = super().get_route_handler()

        async def handler(request):
            try:
                return await answer(request)
            except HTTPException as e:
                return refusal(e.status_code, e.detail, e.headers or {})

        return handler
