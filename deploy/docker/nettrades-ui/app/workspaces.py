# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/workspaces.py
# PURPOSE:
#   The page /workspaces (#272): the administrator of a workspace decides who is
#   in it. The panel is the one of the admin console (launcher/
#   workspaces-admin.js). The Coordinator shows each person only the workspaces
#   that they manage, and refuses the rest.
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

_ONE = r"workspaces/wsp_[0-9A-Z]{26}"
_MEMBER = rf"{_ONE}/members/prn_[0-9A-Z]{{26}}"
PASSED_ON = [
    ("GET", r"workspaces"),
    ("GET", rf"{_ONE}/(members|candidates)"),
    ("PUT", _MEMBER),
    ("DELETE", _MEMBER),
]


@router.get("/workspaces", response_class=HTMLResponse)
async def workspaces_page(request: Request):
    """The workspaces that this person manages."""
    user = coordinator.signed_in(request)
    return templates.TemplateResponse(
        request, "workspaces.html", {"user_name": user["name"]}
    )


@router.api_route(
    "/ui/workspaces/{path:path}", methods=sorted({m for m, _ in PASSED_ON})
)
async def ask_the_coordinator(path: str, request: Request) -> Response:
    return await coordinator.pass_on(request, path, PASSED_ON, max_body=10_000)
