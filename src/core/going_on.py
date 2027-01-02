# =============================================================================
# FILE: src/core/going_on.py
# PURPOSE:
#   An answer goes on at another computer when the one that writes it has gone
#   (#949, ADR-024). node_work.py asks; this file knows what was written, and
#   what has to be asked so that only the rest is written.
#
#   HOW. llama.cpp goes on with an assistant's message when that is the last one
#   of a conversation ("prefill"). So the other computer gets the same question,
#   and behind it what is written so far: the thought (reasoning_content) and the
#   text (content). It sends only what is new. That was tried with b13047, cut in
#   the middle of a thought, at its end, and in the text: no gap, and no word
#   twice. The words after the cut can be others than the first computer would
#   have chosen, as with any answer.
#
#   WHAT THE CALLER SEES: one answer. Its ID and time stay those of the
#   beginning, and the number of tokens is that of both parts. Only complete
#   lines are passed on, so half an event of the computer that has gone is never
#   seen by anybody.
#
#   WHEN IT DOESN'T GO ON, and the caller is told that the computer has gone:
#     - a tool is being called: half a call can't be joined;
#     - the answer has to follow a form (a schema, a grammar, a tool that must be
#       called): the form is checked from its beginning;
#     - several answers at once, or the probability of each token, was asked for;
#     - the answer holds something that this file doesn't know.
#
#   Always the same model file, which node_work.py takes care of (ADR-007).
#
#       written = Written(request)
#       yield written.feed(chunk)            # what can be passed on
#       request = written.rest()             # the computer has gone: ask this
#       yield written.end()                  # or: nothing was missing any more
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import json
from typing import Optional

# A question with one of these has an answer that can't be joined.
_FORMS = (
    "response_format",
    "json_schema",
    "grammar",
    "logprobs",
    "top_logprobs",
    "continue_final_message",
    "add_generation_prompt",
)
_LIMITS = ("max_tokens", "max_completion_tokens")
# What the first event says and every later one repeats.
_SAME = ("id", "created", "model", "system_fingerprint")
# What a piece of an answer may hold here.
_KNOWN = {"role", "content", "reasoning_content"}


def _can_be_joined(request: dict) -> bool:
    messages = request.get("messages")
    return bool(
        request.get("stream")
        and isinstance(messages, list)
        and messages
        and isinstance(messages[-1], dict)
        and messages[-1].get("role") != "assistant"
        and request.get("n") in (None, 1)
        and request.get("tool_choice") in (None, "auto", "none")
        and not any(request.get(name) for name in _FORMS)
    )


class Written:
    """What a streamed answer says so far, whoever wrote it."""

    def __init__(self, request: dict):
        self._request = request
        self._joins = _can_be_joined(request)
        self._tail = b""  # a line that isn't complete yet
        self._thought: list[str] = []
        self._text: list[str] = []
        self._pieces = 0  # with text in them; each is about a token
        self._before = 0  # of those, by computers that have gone
        self._first: Optional[dict] = None  # _SAME of the first event
        self._again = False  # another computer writes now
        self._finished = self._closed = False
        self._skipped = False  # the line before was left out

    def feed(self, chunk: bytes) -> bytes:
        """Reads the next bytes of the answer. Returns what can be passed on."""
        if not self._joins:
            return chunk
        self._tail += chunk
        cut = self._tail.rfind(b"\n") + 1
        lines, self._tail = self._tail[:cut], self._tail[cut:]
        passed = []
        for line in lines.splitlines(keepends=True):
            # An event ends with an empty line, which goes with it.
            if not line.strip() and self._skipped:
                self._skipped = False
                continue
            new = self._line(line)
            self._skipped = new is None
            if new is not None:
                passed.append(new)
        return b"".join(passed)

    def last(self) -> bytes:
        """The answer has ended: a line that had no end."""
        tail, self._tail = self._tail, b""
        return tail

    def _line(self, line: bytes) -> Optional[bytes]:
        if not line.startswith(b"data:"):
            return line
        data = line[5:].strip()
        if data == b"[DONE]":
            self._closed = True
            return line
        try:
            event = json.loads(data)
            choices = event.get("choices") or []
            deltas = [c.get("delta") or {} for c in choices]
        except (ValueError, AttributeError):
            self._joins = False  # an error, or nothing that is known here
            return line
        for choice, delta in zip(choices, deltas):
            said = {name for name, value in delta.items() if value}
            if choice.get("index") or said - _KNOWN:
                self._joins = False  # a tool, for example
                return line
            self._thought.append(delta.get("reasoning_content") or "")
            self._text.append(delta.get("content") or "")
            self._pieces += bool(self._thought[-1] or self._text[-1])
            self._finished = self._finished or bool(choice.get("finish_reason"))
        if self._first is None:
            self._first = {name: event[name] for name in _SAME if name in event}
            return line
        if not self._again:
            return line
        # An event of the next computer. Its first one only says that the
        # assistant speaks, which the caller knows.
        if choices and not event.get("usage") and not self._finished:
            if not any(d.get("content") or d.get("reasoning_content") for d in deltas):
                return None
        event.update(self._first)
        usage = event.get("usage")
        if isinstance(usage, dict):
            self._add(usage)
        return b"data: " + json.dumps(event, ensure_ascii=False).encode() + b"\n"

    def _add(self, usage: dict) -> None:
        """The tokens of the whole answer. What the computers before this one
        wrote was part of its question."""
        answer, question = usage.get("completion_tokens"), usage.get("prompt_tokens")
        if isinstance(answer, int) and isinstance(question, int):
            usage["completion_tokens"] = answer + self._before
            usage["prompt_tokens"] = max(question - self._before, 0)
            usage["total_tokens"] = usage["completion_tokens"] + usage["prompt_tokens"]

    def end(self) -> Optional[bytes]:
        """What is missing when the computer went after the last word: the end
        mark. None when words are missing."""
        if not (self._joins and self._finished):
            return None
        return b"" if self._closed else b"data: [DONE]\n\n"

    def rest(self) -> Optional[dict]:
        """The request for the rest of the answer, or None when it can't be
        joined."""
        self._tail, self._skipped = b"", False
        if not self._joins or self._finished:
            return None
        self._before, self._again = self._pieces, True
        if not self._pieces:
            return self._request
        so_far = {"role": "assistant", "content": "".join(self._text)}
        thought = "".join(self._thought)
        if thought:
            so_far["reasoning_content"] = thought
        request = {**self._request, "messages": [*self._request["messages"], so_far]}
        for limit in _LIMITS:
            if isinstance(request.get(limit), int) and request[limit] > 0:
                request[limit] = max(request[limit] - self._pieces, 1)
        return request
