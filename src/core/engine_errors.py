# =============================================================================
# FILE: src/core/engine_errors.py
# PURPOSE:
#   When an engine does not serve a request (#435): what the caller sees,
#   whether another engine may do better, and whether the engine rests
#   (engine_stats.py). Used by the inference API (inference_api.py) and by the
#   supervisor's general route (placement.answer), so both judge alike.
#
#     what happened                          next engine?  the engine rests?
#     -------------------------------------  ------------  -----------------
#     it can't be reached, or breaks the     yes           yes, as a whole
#     connection
#     one of the organisation's computers    yes           no: the others are
#     goes while it answers (node_work.py)                 still there
#     it does not answer in time             yes           this model
#     5xx, 408, 429                          yes           this model, as long
#                                                          as its Retry-After
#     401, 403: it refuses OUR key           yes           this model
#     404: it doesn't have the model         yes           this model
#     400, 413, 422 because the              yes           no: another engine
#     conversation is too long for it                      may have more room
#     any other 4xx: the request is wrong    no            no
#
#   The caller sees the engine's own message for a 4xx (shortened), and a
#   plain 502 or 504 for everything else: never the engine's internals. When
#   the RPC cluster breaks, it is back after a moment: then it is a 503 with
#   Retry-After (comes_back()).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import math
import re
from typing import Optional

import httpx

# The code of an error that passes by itself: the RPC cluster that has the
# model is away for a moment, and the message says when to ask again. Without
# it, a 503 can mean that nobody has the model at all.
CLUSTER_RECOVERING = "cluster_recovering"


def error_body(message: str, kind: str, code: Optional[str] = None) -> dict:
    """An error in the OpenAI shape, which OpenAI clients read."""
    return {"error": {"message": message, "type": kind, "code": code}}


def error_event(error: dict) -> bytes:
    """An error once a stream has begun; OpenAI clients raise it."""
    return b"data: " + json.dumps(error).encode() + b"\n\n"


class ComputerGone(httpx.ReadError):
    """The computer that was answering has gone (node_work.py). The others
    are still there."""


class EngineFailure(Exception):
    """An engine did not serve the request.

    status, error  what the caller gets if no other engine serves it
    why            one word for the log and the metrics
    elsewhere      another engine may do better; False when the request
                   itself was refused
    rests          the engine rests; whole_engine: with all its models
    retry_after    seconds the engine asked for, or None
    """

    def __init__(
        self,
        status: int,
        error: dict,
        why: str,
        *,
        elsewhere: bool = True,
        rests: bool = True,
        whole_engine: bool = False,
        retry_after: Optional[float] = None,
    ):
        super().__init__(error["error"]["message"])
        self.status, self.error, self.why = status, error, why
        self.elsewhere, self.rests = elsewhere, rests
        self.whole_engine, self.retry_after = whole_engine, retry_after

    def headers(self) -> dict:
        """Retry-After for the caller, when the engine is overloaded or comes
        back."""
        if self.status in (429, 503) and self.retry_after:
            return {"Retry-After": str(max(1, round(self.retry_after)))}
        return {}

    def tell(self, attempt) -> None:
        """Let the engine rest, if it is to (an engine_stats.Attempt)."""
        if self.rests:
            attempt.failed(whole_engine=self.whole_engine, retry_after=self.retry_after)


def cannot_answer(why: str) -> EngineFailure:
    """A failure the caller only needs to know as "could not answer"."""
    return EngineFailure(
        502, error_body("the engine could not answer", "engine_error"), why
    )


def not_allowed(message: str, why: str) -> EngineFailure:
    """The engine may not be asked (any more); it did nothing wrong."""
    return EngineFailure(503, error_body(message, "no_placement"), why, rests=False)


def comes_back(message: str, seconds: float) -> EngineFailure:
    """The engine is away for a moment; the caller is told when to ask
    again."""
    return EngineFailure(
        503,
        error_body(message, "no_placement", CLUSTER_RECOVERING),
        "unreachable",
        rests=False,
        retry_after=seconds,
    )


def shown(status: int, raw: bytes) -> tuple[int, dict]:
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


# How engines say that a conversation is longer than they can take: OpenAI's
# code, llama.cpp's type, and the words of vLLM, SGLang and others.
_TOO_LONG = re.compile(
    rb"context_length_exceeded|exceed_context_size|maximum context length"
    rb"|context (?:size|window|length)|prompt is too long",
    re.IGNORECASE,
)


def _retry_after(headers) -> Optional[float]:
    """Retry-After in seconds. A date counts as not given."""
    try:
        seconds = float(headers.get("retry-after", ""))
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def refused(status: int, raw: bytes, headers=None) -> EngineFailure:
    """The failure for an engine's answer with another status than 200."""
    seen, error = shown(status, raw)
    if status in (401, 403, 407):
        return EngineFailure(seen, error, "key")
    if status == 404:
        return EngineFailure(seen, error, "model")
    if status in (408, 425, 429) or not 400 <= status < 500:
        why = "busy" if status in (429, 503) else "error"
        return EngineFailure(seen, error, why, retry_after=_retry_after(headers or {}))
    if _TOO_LONG.search(raw):
        return EngineFailure(seen, error, "too long", rests=False)
    return EngineFailure(seen, error, "refused", elsewhere=False, rests=False)


def broken(e: Exception) -> EngineFailure:
    """The failure for an engine that can't be reached, breaks the
    connection, or doesn't answer in time."""
    slow = isinstance(e, TimeoutError) or (
        isinstance(e, httpx.TimeoutException)
        and not isinstance(e, httpx.ConnectTimeout)
    )
    if slow:
        return EngineFailure(
            504, error_body("the engine did not answer in time", "engine_error"), "slow"
        )
    if isinstance(e, ComputerGone):
        return EngineFailure(
            502, error_body(str(e), "engine_error"), "unreachable", rests=False
        )
    return EngineFailure(
        502,
        error_body("the engine could not be reached", "engine_error"),
        "unreachable",
        whole_engine=True,
    )


def reported_in_the_answer(obj) -> Optional[tuple[int, bytes]]:
    """The status and error answer in an object an engine sent after its
    status 200, or None when the object is not an error."""
    if not isinstance(obj, dict) or obj.get("choices"):
        return None
    error = obj if obj.get("object") == "error" else obj.get("error")
    if not error:
        return None
    code = error.get("code") if isinstance(error, dict) else None
    status = code if isinstance(code, int) and 400 <= code <= 599 else 500
    return status, json.dumps({"error": error}).encode()


def of_client(e: Exception) -> Optional[EngineFailure]:
    """The failure for an exception raised while an engine was asked through
    the OpenAI client (the supervisor's chat models), or None when the
    exception isn't about the engine."""
    import openai

    if isinstance(e, EngineFailure):
        return e
    if isinstance(e, openai.APIStatusError):
        try:
            raw = e.response.content
        except httpx.ResponseNotRead:
            raw = b""
        return refused(e.status_code, raw, e.response.headers)
    if isinstance(e, openai.APITimeoutError):
        return broken(TimeoutError())
    if isinstance(e, openai.APIConnectionError):
        return broken(ConnectionError())
    if isinstance(e, httpx.HTTPError):
        return broken(e)
    return None
