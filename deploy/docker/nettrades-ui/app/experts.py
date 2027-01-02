# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/experts.py
# PURPOSE:
#   Questions to the organisation's experts (#238): the page /experts, and the
#   requests of that page and of the chat (static/experts.js, static/chat.js).
#   The Coordinator does the work (its /reviews and /review-fields) and decides
#   what each person sees. This app passes on the requests of the list below,
#   and nothing else, with the person's own access token.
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

_REVIEW = r"rev_[0-9A-Z]{26}"
_ITEM = rf"reviews/{_REVIEW}"
PASSED_ON = [
    ("GET", r"identity/me"),  # also for the chat: the person's workspaces
    ("GET", r"review-fields"),
    ("GET", r"reviews"),
    ("POST", r"reviews"),
    ("GET", r"reviews/me"),
    ("PUT", r"reviews/me"),
    ("GET", r"reviews/comparisons"),  # which of two answers is better
    ("POST", rf"reviews/comparisons/[a-z0-9][a-z0-9._-]{{0,62}}/{_REVIEW}"),
    ("GET", _ITEM),
    ("DELETE", _ITEM),
    ("POST", rf"{_ITEM}/(claim|answer|pass|withdraw)"),
    ("PUT", rf"{_ITEM}/(training|sharing)"),
    ("POST", r"knowledge/search"),  # for the chat: what experts said before
    ("PUT", r"ratings/answers/req_[0-9a-f]{32}"),
    ("PUT", rf"ratings/reviews/{_REVIEW}"),
    ("GET", r"ratings/session"),  # how a session went
    ("PUT", r"ratings/session"),
    ("POST", r"ratings/session/ask"),
    ("POST", r"ratings/sessions"),
]
MAX_BODY = 2 * 1024 * 1024  # more than the Coordinator takes for all texts


@router.get("/experts", response_class=HTMLResponse)
async def experts_page(request: Request):
    """What this person asked, and what they are asked."""
    user = coordinator.signed_in(request)
    return templates.TemplateResponse(
        request, "experts.html", {"user_name": user["name"]}
    )


@router.api_route("/ui/experts/{path:path}", methods=sorted({m for m, _ in PASSED_ON}))
async def ask_the_coordinator(path: str, request: Request) -> Response:
    return await coordinator.pass_on(request, path, PASSED_ON, max_body=MAX_BODY)
