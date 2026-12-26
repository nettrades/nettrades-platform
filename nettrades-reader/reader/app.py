# =============================================================================
# FILE: nettrades-reader/reader/app.py
# PURPOSE:
#   The document reader (#281): makes text of the documents that people
#   upload. Only the Coordinator asks it.
#
#     GET  /health
#     POST /v1/read    the document as the body, its type as Content-Type
#            200  {"parts": [{"page", "heading", "text"}, ...],
#                  "cut": false, "without_text": [2, 3]}
#            415  this type isn't read here      413  the document is too large
#            422  {"detail": "this PDF needs a password"}
#            503  too many documents at once: ask again
#
#   WHY A SERVICE OF ITS OWN. A document can be made to attack the program that
#   opens it. This container has no secrets, no database, no way to the
#   internet, no files that it could change, and one neighbour: the
#   Coordinator. Each document is read by a process of its own with limits of
#   its own (child.py), which ends with it.
#
#   It keeps nothing: a document is in memory while it is read. It logs types,
#   sizes and times, never a name or a word of the text.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import logging
import os
import sys
import tempfile
import time

from starlette.applications import Starlette
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .formats import READERS

_logger = logging.getLogger("document-reader")

MAX_BYTES = 200 * 1024**2  # the Coordinator's own limits are lower
AT_ONCE = int(os.environ.get("READER_AT_ONCE", "2"))
WAITING = 20  # more than these are asked to come back
SECONDS = 120  # for one document, whatever it does
PR_SET_DUMPABLE = 4


class Refused(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


async def _text_of(document, media_type: str) -> dict:
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "reader.child", media_type,
        stdin=document,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"PYTHONDONTWRITEBYTECODE": "1"},
    )  # fmt: skip
    try:
        async with asyncio.timeout(SECONDS):
            out, _ = await process.communicate()
    except TimeoutError:
        raise Refused(422, "it takes too long to read this document") from None
    finally:
        if process.returncode is None:  # also when whoever asked has gone
            process.kill()
            await process.wait()
    # Not splitlines(): a text can have other characters that end a line.
    lines = out.decode("utf-8", "replace").strip("\n").split("\n")
    try:
        end = json.loads(lines[-1])
        ended = end["end"]
    except (IndexError, KeyError, ValueError, TypeError):
        # It was stopped by one of its limits, or a library failed.
        raise Refused(422, "this document can't be read") from None
    if ended == "unreadable":
        raise Refused(422, end["why"])
    parts = [json.loads(line) for line in lines[:-1]]
    return {
        "parts": [p for p in parts if p["text"] or p["heading"]],
        "cut": ended == "cut",
        "without_text": [
            p["page"] for p in parts if p["page"] and not p["text"] and not p["heading"]
        ],
    }


async def _receive(request: Request, document) -> int:
    size = 0
    async for piece in request.stream():
        size += len(piece)
        if size > MAX_BYTES:
            raise Refused(413, "this document is too large")
        document.write(piece)
    document.seek(0)
    return size


async def read(request: Request) -> JSONResponse:
    state = request.app.state
    media_type = request.headers.get("content-type", "").partition(";")[0].strip()
    began, size, result = time.monotonic(), 0, "failed"
    try:
        if media_type not in READERS:
            raise Refused(415, "this type of document isn't read here")
        if state.waiting >= WAITING:
            raise Refused(503, "too many documents at once")
        state.waiting += 1
        try:
            async with state.places:
                # In /tmp, which is memory, and without a name.
                with tempfile.TemporaryFile() as document:
                    size = await _receive(request, document)
                    answer = await _text_of(document, media_type)
        finally:
            state.waiting -= 1
        result = "ok"
        return JSONResponse(answer)
    except ClientDisconnect:
        result = "whoever asked has gone"
        return JSONResponse({"detail": result}, 400)
    except Refused as e:
        result = e.detail
        headers = {"Retry-After": "5"} if e.status == 503 else None
        return JSONResponse({"detail": e.detail}, e.status, headers)
    finally:
        took = round((time.monotonic() - began) * 1000)
        kind = media_type if media_type in READERS else "another type"
        _logger.info("%s, %d bytes: %s in %d ms", kind, size, result, took)


async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def _close_to_others() -> None:
    """The processes that read run as the same user. They can't look into this
    one, which has the documents of others."""
    ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


@contextlib.asynccontextmanager
async def life(app: Starlette):
    _close_to_others()
    app.state.places = asyncio.Semaphore(AT_ONCE)
    app.state.waiting = 0
    yield


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
app = Starlette(
    routes=[Route("/health", health), Route("/v1/read", read, methods=["POST"])],
    lifespan=life,
)
