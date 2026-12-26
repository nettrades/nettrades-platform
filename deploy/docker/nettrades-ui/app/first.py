# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/first.py
# PURPOSE:
#   The Coordinator's address without a path (#507). It shows what an
#   administrator chose under "First page":
#
#     nettrades   the organisation's name, logo and welcome text with a button
#                 to sign in. Who is signed in already goes on to the chat
#     page        the organisation's own page
#     address     another address: the browser goes on to it
#
#   /chat and /admin don't depend on the choice, so a wrong one locks nobody
#   out.
#
#   The choice is kept here for a few seconds, so many visitors at once are
#   one question to the Coordinator, and a change is seen without a restart.
#   While the Coordinator doesn't answer, the last known choice is shown.
#
#   The own page is shown in a sandbox: the browser runs no script in it,
#   sends no form from it, loads nothing from elsewhere for it and keeps it
#   apart from the cookies of this site. Links work.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import asyncio
import base64
import logging
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from . import coordinator, signin

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(
    directory=Path(__file__).resolve().parent.parent / "templates"
)

SECONDS = 5
NETTRADES = {
    "version": -1,  # never the version of the Coordinator, so it is asked for all
    "choice": "nettrades",
    "name": "",
    "welcome": "",
    "address": "",
    "page": None,
    "logo": None,
    "logo_type": None,
}
OWN_PAGE_POLICY = (
    "sandbox allow-popups allow-popups-to-escape-sandbox; "
    "default-src 'none'; "
    "img-src data:; "
    "font-src data:; "
    "media-src data:; "
    "style-src 'unsafe-inline'; "
    "form-action 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


class Chosen:
    """What the administrator chose, asked for again after SECONDS."""

    def __init__(self):
        self.now = dict(NETTRADES)
        self._until = 0.0
        self._asking = asyncio.Lock()

    async def get(self) -> dict:
        if time.monotonic() >= self._until:
            if self._asking.locked() and self.now["version"] >= 0:
                return self.now  # somebody asks already
            async with self._asking:
                if time.monotonic() >= self._until:
                    await self._ask()
                    self._until = time.monotonic() + SECONDS
        return self.now

    async def _ask(self) -> None:
        try:
            r = await coordinator.client.get(
                f"{coordinator.URL}/first-page",
                params={"have": self.now["version"]},
                headers=coordinator.asking(),
                timeout=3,
            )
            r.raise_for_status()
            said = r.json()
            if said["version"] != self.now["version"]:
                self.now = {k: said[k] for k in NETTRADES}
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            logger.warning("the first page can't be asked for: %s", type(e).__name__)


chosen = Chosen()


def _is_this_page(address: str, request: Request) -> bool:
    """An address that leads back here would send the browser round for ever."""
    parts = urlsplit(address)
    here = {request.headers.get("host", ""), urlsplit(signin.setup.signin.web).netloc}
    return parts.path in ("", "/") and (not parts.netloc or parts.netloc in here)


@router.get("/", response_class=HTMLResponse)
async def first(request: Request):
    page = await chosen.get()
    if page["choice"] == "address" and not _is_this_page(page["address"], request):
        return RedirectResponse(page["address"], status_code=302)
    if page["choice"] == "page" and page["page"]:
        return HTMLResponse(
            page["page"], headers={"Content-Security-Policy": OWN_PAGE_POLICY}
        )
    if request.session.get("user"):
        return RedirectResponse("/chat", status_code=303)
    s = signin.setup.signin
    return templates.TemplateResponse(
        request,
        "first.html",
        {
            "name": page["name"] or "NETTRADES",
            "welcome": page["welcome"] or "Your organisation's own AI.",
            # People sign in at the one address that Keycloak sends them back to.
            "sign_in": f"{s.web}/auth/login?next=/chat" if s.ready else "/chat",
            "logo": f"/ui/logo?v={page['version']}" if page["logo"] else "",
        },
    )


@router.get("/ui/logo")
async def logo():
    """The organisation's logo. Its address has the version, so a browser can
    keep it."""
    page = await chosen.get()
    if not page["logo"]:
        return Response(status_code=404)
    return Response(
        base64.b64decode(page["logo"]),
        media_type=page["logo_type"],
        headers={"Cache-Control": "public, max-age=86400"},
    )
