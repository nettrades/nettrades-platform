# =============================================================================
# FILE: src/core/chat_answer.py
# PURPOSE:
#   Reads the answer of an engine, an OpenAI chat completion, for the formats
#   that the Coordinator writes itself: Anthropic Messages
#   (anthropic_messages.py) and OpenAI Responses (openai_responses.py). Each of
#   them says how its events and objects look; what an engine can send, and
#   where engines differ, is known only here.
#
#   read()      a complete answer: what the model thought and said, and its
#               tool calls
#   Reader      a streamed answer, line by line, as steps
#   rewrite()   a streamed answer in another format
#
#   A tool call that can't be read is never given to a caller as a complete one.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Iterator, Optional, Protocol

import inference_api

BROKEN_CALL = "the model wrote a tool call that can't be read; ask again"

# Why a model stops, and older or other names for it.
STOP, LENGTH, CALLS, FILTER = "stop", "length", "tool_calls", "content_filter"
_REASONS = {LENGTH: LENGTH, CALLS: CALLS, "function_call": CALLS, FILTER: FILTER}


class Unreadable(Exception):
    """The engine's answer can't be written in the caller's format."""


@dataclass
class Call:
    """A tool that the model wants to be run."""

    n: int
    id: Optional[str] = None  # None: the engine gave none
    name: Optional[str] = None
    arguments: str = ""

    def input(self) -> Optional[dict]:
        """What the tool is called with, or None when that can't be read. No
        arguments at all are an empty object."""
        try:
            value = json.loads(self.arguments or "{}")
        except (ValueError, RecursionError):
            return None
        return value if isinstance(value, dict) else None

    def id_for(self, record, prefix: str) -> str:
        """Its ID, which the tool's result names. An engine that gives none
        gets one here."""
        return self.id or f"{prefix}{record.request_id.removeprefix('req_')}_{self.n}"


@dataclass
class Answer:
    thought: str = ""
    text: str = ""
    calls: list[Call] = field(default_factory=list)
    choice: dict = field(default_factory=dict)  # it says why the model stopped

    def why(self) -> tuple[str, Optional[str]]:
        """Why the model stopped, and the stop sequence where the engine names
        it. Some engines say "stop" also when the model calls a tool."""
        said = self.choice.get("finish_reason")
        reason = _REASONS.get(said, STOP) if isinstance(said, str) else STOP
        if reason == STOP and self.calls:
            reason = CALLS
        word = self.choice.get("stop_reason")
        named = reason == STOP and isinstance(word, str) and word
        return reason, word if named else None

    def check(self) -> None:
        """Raises Unreadable for a tool call that nobody can run. One that was
        cut off at the longest answer is known by its reason."""
        if self.why()[0] != LENGTH and any(c.input() is None for c in self.calls):
            raise Unreadable(BROKEN_CALL)


def _thought(said: dict) -> str:
    """What the model thought: engines have two names for it."""
    thought = said.get("reasoning_content") or said.get("reasoning")
    return thought if isinstance(thought, str) else ""


def _text(said: dict) -> str:
    text = said.get("content")
    return text if isinstance(text, str) else ""


def _written(arguments: Any) -> str:
    """The arguments of a call as text. Some engines give the object."""
    if isinstance(arguments, dict):
        return json.dumps(arguments, ensure_ascii=False)
    return arguments if isinstance(arguments, str) else ""


def read(raw: bytes) -> Answer:
    """A complete chat completion. Raises Unreadable."""
    try:
        choice = json.loads(raw)["choices"][0]
        said = choice["message"]
        calls = [
            Call(
                n,
                c.get("id") if isinstance(c.get("id"), str) else None,
                c["function"]["name"],
                _written(c["function"].get("arguments")),
            )
            for n, c in enumerate(said.get("tool_calls") or ())
        ]
        answer = Answer(_thought(said), _text(said), calls, choice)
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        raise Unreadable("the engine could not answer") from None
    answer.check()
    return answer


# What a line of a stream means, as (kind, value):
#   BEGUN      the first piece has arrived
#   THOUGHT, TEXT      more of what the model thinks or says
#   CALL       a tool call begins: the Call, which has its name
#   ARGUMENTS  more of the arguments of the call that began last
#   FAILED     an error in the place of the rest: {"message", "type", "code"}
#   END        the engine has ended its answer
BEGUN, THOUGHT, TEXT, CALL = "begun", "thought", "text", "call"
ARGUMENTS, FAILED, END = "arguments", "failed", "end"
Step = tuple[str, Any]


class Reader:
    """Reads a streamed chat completion. ``answer`` is what has arrived."""

    def __init__(self) -> None:
        self.answer = Answer()
        self.begun = self.over = False
        self._calls: dict[int, Call] = {}
        self._now: Optional[int] = None  # the call whose arguments arrive

    def line(self, line: bytes) -> Iterator[Step]:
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
            error = piece["error"]
            yield self._failed(error if isinstance(error, dict) else {})
            return
        if not self.begun:
            self.begun = True
            yield BEGUN, None
        choices = piece.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, dict):
            return
        if isinstance(choice.get("delta"), dict):
            yield from self._said(choice["delta"])
        if choice.get("finish_reason"):
            self.answer.choice = choice

    def _said(self, said: dict) -> Iterator[Step]:
        thought, text = _thought(said), _text(said)
        if thought:
            self.answer.thought += thought
            yield THOUGHT, thought
        if text:
            self.answer.text += text
            yield TEXT, text
        for part in said.get("tool_calls") or ():
            if isinstance(part, dict) and not self.over:
                yield from self._call(part)

    def _call(self, part: dict) -> Iterator[Step]:
        n = part.get("index")
        n = n if isinstance(n, int) else 0
        function = part.get("function")
        function = function if isinstance(function, dict) else {}
        call = self._calls.setdefault(n, Call(n))
        call.name = call.name or function.get("name")
        call.id = call.id or part.get("id")
        new = _written(function.get("arguments"))
        call.arguments += new
        if not call.name:
            return  # its name is still to come
        if n != self._now:
            if call in self.answer.calls:  # another one began in between
                yield self._failed({"message": BROKEN_CALL})
                return
            self._now, new = n, call.arguments
            self.answer.calls.append(call)
            yield CALL, call
        if new:
            yield ARGUMENTS, new

    def _failed(self, error: dict) -> Step:
        self.over = True
        return FAILED, error

    def end(self) -> Iterator[Step]:
        """The end of the answer, once."""
        if self.over or not self.begun:
            return
        self.over = True
        try:
            self.answer.check()
        except Unreadable as e:
            yield self._failed({"message": str(e)})
            return
        yield END, None


class Writer(Protocol):
    """Writes the steps of a streamed answer in one format."""

    reader: Reader

    def write(self, kind: str, value: Any) -> Iterator[bytes]: ...


async def rewrite(pieces: AsyncIterator[bytes], writer: Writer) -> AsyncIterator[bytes]:
    """A streamed chat completion as the writer's events. A comment line keeps
    the connection open while the model does something that the caller isn't
    told."""
    told, reader = time.monotonic(), writer.reader

    def written(steps: Iterator[Step]) -> bytes:
        return b"".join(e for step in steps for e in writer.write(*step))

    async for text in pieces:
        out = b"".join(written(reader.line(line)) for line in text.splitlines())
        quiet = time.monotonic() - told > inference_api.KEEP_ALIVE_SECONDS
        if not out and (text == inference_api.WAITING or quiet):
            out = inference_api.WAITING
        if out:
            told = time.monotonic()
            yield out
    out = written(reader.end())
    if out:
        yield out


def event(kind: str, /, **more) -> bytes:
    """A server-sent event whose data repeats its name, as both formats do."""
    data = json.dumps({"type": kind, **more}, ensure_ascii=False)
    return f"event: {kind}\ndata: {data}\n\n".encode("utf-8", "replace")


def used(record) -> tuple[int, int]:
    """The tokens of the question and of the answer."""
    return record.prompt_tokens or 0, record.completion_tokens or 0


def own_headers(headers) -> dict:
    """The headers of an answer that is written anew."""
    drop = ("content-length", "content-type")
    return {k.lower(): v for k, v in headers.items() if k.lower() not in drop}
