# =============================================================================
# FILE: src/core/documents.py
# PURPOSE:
#   The text of documents (#281). The Coordinator opens no document itself: the
#   document reader does (nettrades-reader/), a service without secrets and
#   without a way to anywhere.
#
#       found = await documents.read(name, pieces)
#       found   {"media_type", "parts": [{"page", "heading", "text"}, ...],
#                "cut", "without_text"}
#
#   The type is found from the content, as for the files of a workspace
#   (file_checks.py). Text goes to the reader too, so there is one way in.
#   Nothing is stored.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import AsyncIterator, Optional

import httpx

import egress
import file_checks
from file_checks import Refused

__all__ = ["Refused", "Unavailable", "configure_from", "read"]

DEFAULT_URL = "http://document-reader:8080"
# The reader gives up on a document after two minutes; its turn can take as
# long again when it is busy.
TIMEOUT = httpx.Timeout(300.0, connect=3.0)

_client: Optional[httpx.AsyncClient] = None


class Unavailable(Exception):
    """The reader can't be reached, or has too much to do. The message is for
    the person."""


def configure_from(env, *, transport=None) -> None:
    global _client
    _client = egress.Client(
        installation=True,
        base_url=env.get("NETTRADES_READER_URL") or DEFAULT_URL,
        transport=transport,
        timeout=TIMEOUT,
        trust_env=False,
    )


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None


async def read(name: str, source: AsyncIterator[bytes], *, limit: int) -> dict:
    """The parts of a document of at most limit bytes. Raises Refused when it
    isn't a document, is too large or can't be read."""
    if _client is None:
        raise Unavailable("the document reader is not set up")
    too_large = Refused("size", f"the file is larger than {limit // 1024**2} MB")
    head = bytearray()
    async for piece in source:
        head += piece
        if len(head) >= file_checks.HEAD:
            break
    if not head:
        raise Refused("empty", "the file is empty")
    media_type = file_checks.media_type(bytes(head[: file_checks.HEAD]), name)
    if media_type not in file_checks.KINDS["document"]:
        raise Refused("type", "this type of file can't be read as a document")

    async def pieces():
        size, piece = 0, bytes(head)
        while piece:
            size += len(piece)
            if size > limit:
                raise too_large
            yield piece
            piece = await anext(source, b"")

    try:
        answer = await _client.post(
            "/v1/read", content=pieces(), headers={"Content-Type": media_type}
        )
        said = answer.json()
    except (httpx.HTTPError, ValueError):
        raise Unavailable("the document reader can't be reached") from None
    if answer.status_code == 200:
        return {"media_type": media_type} | said
    if answer.status_code == 422:
        raise Refused("unreadable", str(said.get("detail")))
    if answer.status_code == 413:
        raise Refused("size", str(said.get("detail")))
    raise Unavailable("the document reader is busy: please try again in a moment")
