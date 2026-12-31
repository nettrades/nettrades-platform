# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/keys.py
# PURPOSE:
#   The page /keys (#272): the API keys of the person who is signed in, for
#   programs that use the organisation's AI in their name. The panel is
#   launcher/keys-admin.js. A new key is in one answer of the Coordinator,
#   which goes to the browser as it is and is kept nowhere here.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates

from app import coordinator

router = APIRouter()
templates = Jinja2Templates(
    directory=Path(__file__).resolve().parent.parent / "templates"
)

PASSED_ON = [
    ("GET", r"identity/me"),  # the workspaces that a key can be for
    ("GET", r"application-keys"),
    ("POST", r"application-keys"),
    ("POST", r"application-keys/key_[0-9A-Z]{26}/revoke"),
    # Their own access to business systems (#844)
    ("GET", r"my-connections"),
    ("PUT", r"my-connections/[a-z0-9][a-z0-9-]{0,62}"),
    ("DELETE", r"my-connections/[a-z0-9][a-z0-9-]{0,62}"),
    # What was proposed to them there, and what became of it (#293)
    ("GET", r"connected-changes"),
]


@router.get("/keys", response_class=HTMLResponse)
async def keys_page(request: Request):
    """This person's API keys."""
    user = coordinator.signed_in(request)
    return templates.TemplateResponse(request, "keys.html", {"user_name": user["name"]})


@router.api_route("/ui/keys/{path:path}", methods=sorted({m for m, _ in PASSED_ON}))
async def ask_the_coordinator(path: str, request: Request) -> Response:
    return await coordinator.pass_on(request, path, PASSED_ON, max_body=10_000)
