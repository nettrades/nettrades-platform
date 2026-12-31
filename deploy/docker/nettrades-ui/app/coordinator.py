# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/coordinator.py
# PURPOSE:
#   The chat's requests to the Coordinator's inference API. This app asks no
#   engine itself: the Coordinator decides which model answers (the
#   administrator's rule), checks the operational mode, picks an engine and
#   keeps the record. Its answer goes to the browser as it arrives, with its
#   status and in its own words, also when it refuses.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import logging
import os
import re
from typing import Optional

import anyio
import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

logger = logging.getLogger(__name__)

URL = os.getenv("LANGGRAPH_URL", "http://langgraph-server:8000")
KEY = os.getenv("LANGGRAPH_API_KEY", "")

# One client for all chats: its connections stay open for the next request, and
# making a client takes 15 ms. The Coordinator closes an idle connection after
# five seconds, so this side does it sooner. How many answers are written at
# once is the Coordinator's decision, so there is no limit here.
client = httpx.AsyncClient(
    limits=httpx.Limits(
        max_connections=None, max_keepalive_connections=50, keepalive_expiry=4.0
    ),
    # The Coordinator itself gives up on a model that writes nothing for two
    # minutes, and says so.
    timeout=httpx.Timeout(150, connect=5),
)

# What the browser gets of the headers. The policy for our pages comes from
# headers.py.
PASSED_ON = (
    "content-disposition",  # a file is a download, with its name
    "content-type",
    "retry-after",
    "server-timing",
    "www-authenticate",  # a step that needs a recent sign-in (RFC 9470)
    "x-nettrades-key",  # which key signed a saved assistant
    "x-request-id",
)


def problem(text: str) -> JSONResponse:
    """An error between this app and the Coordinator, in the form of the
    Coordinator's own ones. The page writes "No answer: " before it."""
    return JSONResponse({"error": {"message": text}}, status_code=502)


def asking(person: Optional[str] = None, headers=None) -> dict:
    """Who asks: a person with their access token, or else this app itself."""
    who = {"Authorization": f"Bearer {person}"} if person else {"X-API-Key": KEY}
    return {**(headers or {}), **who}


def said(answer: httpx.Response) -> str:
    """The Coordinator's own words, or ""."""
    try:
        detail = answer.json()["detail"]
    except (ValueError, KeyError, TypeError):
        return ""
    return detail if isinstance(detail, str) else ""


def reason(answer: httpx.Response) -> str:
    """Why the Coordinator refused a person."""
    if answer.status_code == 401:
        return "you are not signed in any more"
    return said(answer) or f"HTTP {answer.status_code}"


async def relay(
    method: str, path: str, *, person: Optional[str] = None, headers=None, **request
) -> Response:
    """The Coordinator's answer to a request with this app's service key, or,
    with a person's access token, as that person."""
    asked = client.build_request(
        method, URL + path, headers=asking(person, headers), **request
    )
    try:
        answer = await client.send(asked, stream=True)
    except httpx.HTTPError as e:
        logger.error("the Coordinator can't be reached: %s", type(e).__name__)
        return problem("the Coordinator can't be reached")
    if answer.status_code == 401 and not person:
        # About the service key. To the browser it would say that the person
        # has to log in.
        await answer.aclose()
        logger.error("the Coordinator refuses this app's LANGGRAPH_API_KEY")
        return problem(
            "the Coordinator doesn't accept this website's key. Your administrator"
            " can correct it"
        )
    return _Answer(answer)


def _pages(numbers: list) -> str:
    shown = ", ".join(str(n) for n in numbers[:10])
    return shown + (" and others" if len(numbers) > 10 else "")


async def text_of(name: str, data: bytes, *, person: Optional[str] = None, **_) -> dict:
    """The text of a document, with the pages and headings in it, so that an
    answer can say where something is. note: what isn't in it; error: why
    there is none."""
    try:
        r = await client.post(
            f"{URL}/documents/read",
            params={"name": name},
            content=data,
            headers=asking(person, {"Content-Type": "application/octet-stream"}),
            timeout=httpx.Timeout(310, connect=5),
        )
        if r.status_code != 200:
            logger.warning("a document was not read: HTTP %s", r.status_code)
            if r.status_code == 401 and not person:  # about this app's own key
                return {"error": "it can't be read now"}
            return {"error": reason(r)}
        found = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.error("a document was not read: %s", type(e).__name__)
        return {"error": "it can't be read now"}
    where = {"application/pdf": "Page"}.get(found["media_type"])
    if "presentation" in found["media_type"]:
        where = "Slide"
    texts = []
    for part in found["parts"]:
        place = f"{where} {part['page']}" if where and part["page"] else ""
        above = ": ".join(filter(None, (place, part["heading"])))
        texts.append(f"[{above}]\n{part['text']}" if above else part["text"])
    if not texts:
        return {"error": "there is no text in it. Is it a scan?"}
    notes = []
    if found["without_text"]:
        notes.append(f"no text on page {_pages(found['without_text'])}")
    if found["cut"]:
        notes.append("it is too long: the end is missing")
    return {"text": "\n\n".join(texts), "note": "; ".join(notes)}


def signed_in(request: Request) -> dict:
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user


async def pass_on(
    request: Request, path: str, allowed: list, *, max_body: int
) -> Response:
    """The Coordinator's answer to a request of a page, as the person who is
    signed in. allowed: the requests that this page makes, as (method, pattern
    of the path). Nothing else is passed on."""
    signed_in(request)
    if not any(m == request.method and re.fullmatch(p, path) for m, p in allowed):
        raise HTTPException(status_code=404, detail="Not found")
    declared = request.headers.get("content-length", "0")
    if not declared.isdigit() or int(declared) > max_body:
        raise HTTPException(status_code=413, detail="This is too long")
    headers = {"Content-Type": "application/json"}
    workspace = request.headers.get("x-nettrades-workspace")
    if workspace:
        headers["X-NETTRADES-Workspace"] = workspace
    return await relay(
        request.method,
        f"/{path}",
        person=request.state.token,
        params=request.query_params,
        headers=headers,
        content=await request.body(),
    )


class _Answer(StreamingResponse):
    """The Coordinator's answer, passed on piece by piece. However it ends,
    also when the browser goes away before the first word, the connection to
    the Coordinator is closed, so the model stops writing."""

    def __init__(self, answer: httpx.Response):
        self._answer = answer
        headers = {n: answer.headers[n] for n in PASSED_ON if n in answer.headers}
        super().__init__(
            self._pieces(),
            status_code=answer.status_code,
            headers={**headers, "X-Accel-Buffering": "no"},
        )

    async def _pieces(self):
        try:
            async for piece in self._answer.aiter_bytes():
                yield piece
        except httpx.HTTPError as e:
            # The page notices that the end of the answer is missing.
            logger.warning("the Coordinator's answer broke off: %s", type(e).__name__)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self._answer.aclose()
