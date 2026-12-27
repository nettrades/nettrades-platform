# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/reading.py
# PURPOSE:
#   The page /reading (#622): other people's conversations, for somebody whom an
#   administrator allowed to read them. The Coordinator decides what they may
#   read, and records each look. Nothing of it is kept here.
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

_ONE = r"conversation-access/acs_[0-9A-Z]{26}"
PASSED_ON = [
    ("GET", r"conversation-access/mine"),
    ("GET", rf"{_ONE}/conversations(/prn_[0-9A-Z]{{26}}/cnv_[0-9A-Z]{{26}})?"),
    ("GET", rf"{_ONE}/download"),
]


@router.get("/reading", response_class=HTMLResponse)
async def reading_page(request: Request):
    """The conversations that this person may read."""
    user = coordinator.signed_in(request)
    return templates.TemplateResponse(
        request, "reading.html", {"user_name": user["name"]}
    )


@router.get("/ui/reading/{path:path}")
async def ask_the_coordinator(path: str, request: Request) -> Response:
    return await coordinator.pass_on(request, path, PASSED_ON, max_body=0)
