# =============================================================================
# FILE: src/core/openai_responses.py
# PURPOSE:
#   The OpenAI Responses format on the Coordinator (#823; ADR-044 decision 5):
#   a program that uses this newer API of OpenAI works with the organisation's
#   own models. Nothing is sent to OpenAI: this is only the way a question and
#   its answer are written.
#
#     POST /v1/responses     streamed or not
#
#   The question is rewritten as a chat completion before anything else happens
#   to it, and the answer on its way out, as for Anthropic's format
#   (anthropic_messages.py). What lies between is the same for all three.
#
#   Nothing is kept: every answer says "store": false. So a question brings its
#   whole conversation with it, and one that points to an earlier answer
#   (previous_response_id, conversation) is refused. The same goes for tools
#   that run at OpenAI, for files, and for pictures given as an address,
#   because the Coordinator fetches nothing from the web for a question.
#
#   to_chat()     a question as the body of a chat completion
#   response()    a complete answer as a response object
#   events()      a streamed answer as OpenAI's events
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import time
from typing import Any, AsyncIterator, Iterator, Optional

from fastapi.responses import JSONResponse, Response

import chat_answer
import engine_errors
import inference_api
from chat_answer import event
from inference_api import BadRequest

# Fields that ask for something which would change the answer and which isn't
# done here.
_NOT_HERE = {
    "background": "answers in the background",
    "conversation": "conversations that are kept at the service",
    "moderation": "moderation",
    "nettrades": "conversations and documents of NETTRADES",
    "previous_response_id": "earlier answers, which aren't kept: send the whole"
    " conversation in 'input'; they",
    "prompt": "prompts that are kept at the service",
}

# Settings that mean the same in both formats, or have another name.
_SAME = {
    "model": "model",
    "stream": "stream",
    "temperature": "temperature",
    "top_p": "top_p",
    "max_output_tokens": "max_tokens",
}

_OPERATOR = ("system", "developer")


# -----------------------------------------------------------------------------
# The question
# -----------------------------------------------------------------------------
def _objects(value: Any, where: str) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise BadRequest(f"{where} must be a list of objects")
    return value


def _string(item: dict, field: str, where: str) -> str:
    value = item.get(field)
    if not isinstance(value, str):
        raise BadRequest(f"{where}.{field} must be text")
    return value


def _parts(content: Any, where: str) -> list[dict]:
    """A content as the parts of a chat message."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    parts = []
    for i, part in enumerate(_objects(content, where)):
        at, kind = f"{where}[{i}]", part.get("type")
        if kind in ("input_text", "output_text"):
            parts.append({"type": "text", "text": _string(part, "text", at)})
        elif kind == "refusal":
            parts.append({"type": "text", "text": _string(part, "refusal", at)})
        elif kind == "input_image":
            address = part.get("image_url")
            if not isinstance(address, str) or not address.startswith("data:image/"):
                raise BadRequest(
                    f"{at}: send the picture itself, as a data: address; nothing is"
                    " fetched from the web or by a file ID"
                )
            parts.append({"type": "image_url", "image_url": {"url": address}})
        else:
            raise BadRequest(f"{at}: parts of the type {kind!r} can't be used here")
    return parts


def _content(parts: list[dict]) -> Any:
    """A plain text where that is enough, which every model's template takes."""
    if all(p["type"] == "text" for p in parts):
        return "\n\n".join(p["text"] for p in parts)
    return parts


class _Conversation:
    """The items of a question, one after the other, as chat messages."""

    def __init__(self) -> None:
        self.operator: list[str] = []
        self.messages: list[dict] = []
        self._pictures: list[dict] = []  # of tools, for the next message

    def add(self, item: dict, where: str) -> None:
        kind = item.get("type") or ("message" if "role" in item else None)
        if kind == "message":
            self._message(item, where)
        elif kind == "function_call":
            self._call(item, where)
        elif kind == "function_call_output":
            self._result(item, where)
        elif kind != "reasoning":  # what a model thought isn't given to it again
            raise BadRequest(f"{where}: items of the type {kind!r} can't be used here")

    def _message(self, item: dict, where: str) -> None:
        role = item.get("role")
        parts = _parts(item.get("content"), f"{where}.content")
        if role in _OPERATOR:
            text = _content(parts)
            if not isinstance(text, str):
                raise BadRequest(f"{where}: only a user's message can have a picture")
            self.operator.append(text)
        elif role == "assistant":
            self.show_pictures()
            text = "\n\n".join(p["text"] for p in parts if p["type"] == "text")
            self.messages.append({"role": "assistant", "content": text})
        elif role == "user":
            pictures, self._pictures = self._pictures, []
            content = _content(pictures + parts)
            self.messages.append({"role": "user", "content": content})
        else:
            raise BadRequest(
                f"{where}.role must be user, assistant, system or developer"
            )

    def _call(self, item: dict, where: str) -> None:
        """A tool that the model called: part of the message that it was in."""
        self.show_pictures()
        function = {
            "name": _string(item, "name", where),
            "arguments": _string(item, "arguments", where),
        }
        call = {"id": _string(item, "call_id", where), "type": "function"}
        if not self.messages or self.messages[-1]["role"] != "assistant":
            self.messages.append({"role": "assistant", "content": None})
        calls = self.messages[-1].setdefault("tool_calls", [])
        calls.append({**call, "function": function})

    def _result(self, item: dict, where: str) -> None:
        parts = _parts(item.get("output"), f"{where}.output")
        self.messages.append(
            {
                "role": "tool",
                "tool_call_id": _string(item, "call_id", where),
                "content": _content([p for p in parts if p["type"] == "text"]),
            }
        )
        self._pictures += [p for p in parts if p["type"] != "text"]

    def show_pictures(self) -> None:
        """A tool's result can only be text in a chat completion, so its
        pictures follow the results in a message of their own."""
        if self._pictures:
            self.messages.append({"role": "user", "content": self._pictures})
            self._pictures = []


def _messages(body: dict) -> list[dict]:
    """What the operator says comes first and in one message: many models read
    no other place, and it must not become the word of a person."""
    talk = _Conversation()
    if body.get("instructions") is not None:
        talk.operator.append(_string(body, "instructions", "the body"))
    asked = body.get("input")
    if isinstance(asked, str):
        asked = [{"role": "user", "content": asked}]
    for i, item in enumerate(_objects(asked, "'input'")):
        talk.add(item, f"input[{i}]")
    talk.show_pictures()
    if not talk.messages:
        raise BadRequest("'input' must hold a message to answer")
    text = "\n\n".join(t for t in talk.operator if t)
    first = [{"role": "system", "content": text}] if text else []
    return first + talk.messages


def _tools(tools: Any) -> list[dict]:
    out = []
    for i, tool in enumerate(_objects(tools, "'tools'")):
        where = f"tools[{i}]"
        if tool.get("type") != "function":
            raise BadRequest(
                f"{where}: tools of the type {tool.get('type')!r} can't be used here."
                " Give the type 'function', and run the tool yourself"
            )
        function = {"name": _string(tool, "name", where)}
        if tool.get("description") is not None:
            function["description"] = _string(tool, "description", where)
        if tool.get("parameters") is not None:
            if not isinstance(tool["parameters"], dict):
                raise BadRequest(f"{where}.parameters must be a JSON schema")
            function["parameters"] = tool["parameters"]
        if tool.get("strict") is True:
            function["strict"] = True
        out.append({"type": "function", "function": function})
    return out


def _tool_choice(choice: Any) -> Any:
    if isinstance(choice, str) and choice in ("auto", "none", "required"):
        return choice
    if isinstance(choice, dict) and choice.get("type") == "function":
        name = _string(choice, "name", "tool_choice")
        return {"type": "function", "function": {"name": name}}
    raise BadRequest("'tool_choice' must be auto, none, required or a function")


def _answer_format(text: Any) -> Optional[dict]:
    asked = text.get("format") if isinstance(text, dict) else None
    kind = asked.get("type") if isinstance(asked, dict) else None
    if asked is None or kind == "text":
        return None
    if kind == "json_object":
        return {"type": kind}
    if kind != "json_schema" or not isinstance(asked.get("schema"), dict):
        raise BadRequest(
            "'text.format' must be text, json_object, or json_schema with a schema"
        )
    named = {"name": _string(asked, "name", "text.format"), "schema": asked["schema"]}
    if isinstance(asked.get("strict"), bool):
        named["strict"] = asked["strict"]
    return {"type": kind, "json_schema": named}


def to_chat(body: Any) -> dict:
    """A question in this format as the body of a chat completion, which was
    checked like any other. Raises BadRequest."""
    if not isinstance(body, dict):
        raise BadRequest("the body must be a JSON object")
    for name, what in _NOT_HERE.items():
        if body.get(name):
            raise BadRequest(f"'{name}': {what} can't be used here")
    chat = {new: body[old] for old, new in _SAME.items() if body.get(old) is not None}
    chat["messages"] = _messages(body)
    if body.get("tools"):
        chat["tools"] = _tools(body["tools"])
        if body.get("tool_choice") is not None:
            chat["tool_choice"] = _tool_choice(body["tool_choice"])
        if body.get("parallel_tool_calls") is False:
            chat["parallel_tool_calls"] = False
    answer_format = _answer_format(body.get("text"))
    if answer_format is not None:
        chat["response_format"] = answer_format
    return inference_api.check_body(chat)


# What an answer repeats of its question, and what it says when the question
# doesn't have it.
_REPEATED = {
    "instructions": None,
    "max_output_tokens": None,
    "metadata": {},
    "parallel_tool_calls": True,
    "temperature": None,
    "text": {"format": {"type": "text"}},
    "tool_choice": "auto",
    "tools": [],
    "top_p": None,
}


def repeated(body: dict) -> dict:
    """The part of a question that its answer repeats, as OpenAI's does."""
    given = {k: body[k] for k in _REPEATED if body.get(k) is not None}
    return {**_REPEATED, **given}


# -----------------------------------------------------------------------------
# The answer
# -----------------------------------------------------------------------------
_CUT_OFF = {
    chat_answer.LENGTH: "max_output_tokens",
    chat_answer.FILTER: "content_filter",
}


def _id(prefix: str, record, n: Optional[int] = None) -> str:
    own = record.request_id.removeprefix("req_")
    return f"{prefix}_{own}" if n is None else f"{prefix}_{own}_{n}"


class _Response:
    """The response object of one request."""

    def __init__(self, record, asked: dict):
        self._record, self._asked = record, asked
        self._created = int(time.time())

    def now(self, status: str, output: list, reason: Optional[str] = None) -> dict:
        done = status not in ("in_progress", "failed")
        out = {
            "id": _id("resp", self._record),
            "object": "response",
            "created_at": self._created,
            "completed_at": int(time.time()) if status == "completed" else None,
            "status": status,
            "background": False,
            "error": None,
            "incomplete_details": {"reason": reason} if reason else None,
            "model": self._record.served_model or self._record.model or "",
            "output": output,
            "previous_response_id": None,
            "store": False,
            "usage": self._usage() if done else None,
        }
        return {**self._asked, **out}

    def ended(self, answer: chat_answer.Answer, output: list) -> dict:
        reason = _CUT_OFF.get(answer.why()[0])
        return self.now("incomplete" if reason else "completed", output, reason)

    def _usage(self) -> dict:
        given, written = chat_answer.used(self._record)
        return {
            "input_tokens": given,
            "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens": written,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": given + written,
        }


def _text_part(text: str) -> dict:
    return {"type": "output_text", "text": text, "annotations": [], "logprobs": []}


def _message_item(item_id: str, text: Optional[str], status: str) -> dict:
    content = [] if text is None else [_text_part(text)]
    item = {"id": item_id, "type": "message", "role": "assistant", "status": status}
    return {**item, "content": content}


def _reasoning_item(item_id: str, text: Optional[str], status: str) -> dict:
    content = [] if text is None else [{"type": "reasoning_text", "text": text}]
    item = {"id": item_id, "type": "reasoning", "summary": [], "status": status}
    return {**item, "content": content}


def _call_item(item_id: str, call, record, arguments: str, status: str) -> dict:
    return {
        "id": item_id,
        "type": "function_call",
        "call_id": call.id_for(record, "call_"),
        "name": call.name,
        "arguments": arguments,
        "status": status,
    }


def _call_status(call) -> str:
    """A call that was cut off says so: there is nothing to run."""
    return "incomplete" if call.input() is None else "completed"


def response(raw: bytes, record, asked: dict) -> dict:
    """A complete chat completion as a response object. Raises
    chat_answer.Unreadable."""
    answer = chat_answer.read(raw)
    output: list[dict] = []
    if answer.thought:
        item = _reasoning_item(_id("rs", record, 0), answer.thought, "completed")
        output.append(item)
    if answer.text:
        cut = "incomplete" if answer.why()[0] in _CUT_OFF else "completed"
        item_id = _id("msg", record, len(output))
        output.append(_message_item(item_id, answer.text, cut))
    for call in answer.calls:
        item_id, given = _id("fc", record, len(output)), call.arguments or "{}"
        output.append(_call_item(item_id, call, record, given, _call_status(call)))
    return _Response(record, asked).ended(answer, output)


class _Writer:
    """Writes a streamed answer as events. One item is open at a time: what the
    model thinks, its message, or a tool call."""

    def __init__(self, record, asked: dict):
        self.reader = chat_answer.Reader()
        self._record, self._response = record, _Response(record, asked)
        self._output: list[dict] = []  # the items that are complete
        self._number = 0
        self._open: Optional[str] = None  # the kind of the open item
        self._call: Any = None
        self._text = ""  # of the open item

    def _event(self, kind: str, /, **more) -> bytes:
        number, self._number = self._number, self._number + 1
        return event(kind, sequence_number=number, **more)

    @property
    def _place(self) -> dict:
        prefix = {chat_answer.THOUGHT: "rs", chat_answer.TEXT: "msg"}
        n = len(self._output)
        item_id = _id(prefix.get(self._open, "fc"), self._record, n)
        return {"item_id": item_id, "output_index": n}

    def write(self, kind: str, value: Any) -> Iterator[bytes]:
        if kind == chat_answer.BEGUN:
            begun = self._response.now("in_progress", [])
            yield self._event("response.created", response=begun)
            yield self._event("response.in_progress", response=begun)
        elif kind in (chat_answer.THOUGHT, chat_answer.TEXT, chat_answer.CALL):
            if self._open != kind or kind == chat_answer.CALL:
                yield from self._begin(kind, value)
            if kind != chat_answer.CALL:
                yield self._more(value)
        elif kind == chat_answer.ARGUMENTS:
            yield self._more(value)
        elif kind == chat_answer.FAILED:
            yield self._failed(value)
        elif kind == chat_answer.END:
            cut = self.reader.answer.why()[0] in _CUT_OFF
            yield from self._close("incomplete" if cut else "completed")
            ended = self._response.ended(self.reader.answer, self._output)
            yield self._event(f"response.{ended['status']}", response=ended)

    def _begin(self, kind: str, value: Any) -> Iterator[bytes]:
        yield from self._close("completed")
        self._open, self._text = kind, ""
        self._call = value if kind == chat_answer.CALL else None
        place = self._place
        n, item = place["output_index"], self._item(None, "in_progress")
        yield self._event("response.output_item.added", output_index=n, item=item)
        part = self._part("")
        if part:
            added = "response.content_part.added"
            yield self._event(added, **place, content_index=0, part=part)

    def _item(self, text: Optional[str], status: str) -> dict:
        item_id = self._place["item_id"]
        if self._open == chat_answer.CALL:
            return _call_item(item_id, self._call, self._record, text or "", status)
        make = _reasoning_item if self._open == chat_answer.THOUGHT else _message_item
        return make(item_id, text, status)

    def _part(self, text: str) -> Optional[dict]:
        if self._open == chat_answer.CALL:
            return None
        if self._open == chat_answer.THOUGHT:
            return {"type": "reasoning_text", "text": text}
        return _text_part(text)

    def _more(self, text: str) -> bytes:
        self._text += text
        if self._open == chat_answer.CALL:
            name = "response.function_call_arguments.delta"
            return self._event(name, **self._place, delta=text)
        if self._open == chat_answer.THOUGHT:
            name, more = "response.reasoning_text.delta", {}
        else:
            name, more = "response.output_text.delta", {"logprobs": []}
        return self._event(name, **self._place, content_index=0, delta=text, **more)

    def _close(self, status: str) -> Iterator[bytes]:
        """The end of the open item, which repeats all of it."""
        if self._open is None:
            return
        place, text = self._place, self._text
        if self._open == chat_answer.CALL:
            text, status = text or "{}", _call_status(self._call)
            name = "response.function_call_arguments.done"
            called = self._call.name
            yield self._event(name, **place, name=called, arguments=text)
        else:
            if self._open == chat_answer.THOUGHT:
                name, more = "response.reasoning_text.done", {}
            else:
                name, more = "response.output_text.done", {"logprobs": []}
            yield self._event(name, **place, content_index=0, text=text, **more)
            name, part = "response.content_part.done", self._part(text)
            yield self._event(name, **place, content_index=0, part=part)
        item = self._item(text, status)
        n = place["output_index"]
        yield self._event("response.output_item.done", output_index=n, item=item)
        self._output.append(item)
        self._open = None

    def _failed(self, error: dict) -> bytes:
        message = str(error.get("message") or "the request failed")
        if not self.reader.begun:
            code = error.get("code") or error.get("type")
            return self._event("error", code=code, message=message, param=None)
        failed = self._response.now("failed", self._output)
        failed["error"] = {"code": "server_error", "message": message}
        return self._event("response.failed", response=failed)


def events(pieces: AsyncIterator[bytes], record, asked: dict) -> AsyncIterator[bytes]:
    """A streamed chat completion as OpenAI's events."""
    return chat_answer.rewrite(pieces, _Writer(record, asked))


def response_of(answer: Response, record, asked: dict) -> Response:
    """The answer of the chat-completions path in this format. Errors have the
    same form in both."""
    if hasattr(answer, "body_iterator"):
        answer.body_iterator = events(answer.body_iterator, record, asked)
        return answer
    if not answer.body or answer.status_code != 200:
        return answer
    headers = chat_answer.own_headers(answer.headers)
    try:
        return JSONResponse(response(answer.body, record, asked), headers=headers)
    except chat_answer.Unreadable as e:
        error = engine_errors.error_body(str(e), "engine_error")
        return JSONResponse(error, status_code=502, headers=headers)
