# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/api_docs.py
# PURPOSE:
#   The page /developer (#637): what the Coordinator's API can do, for somebody
#   who writes a program for it. Everything on it comes from this installation,
#   so it also works without the internet. The Coordinator decides who may read
#   it (src/core/routes/api_description.py).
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


@router.get("/developer", response_class=HTMLResponse)
async def api_page(request: Request):
    """The addresses of the API."""
    user = coordinator.signed_in(request)
    return templates.TemplateResponse(
        request, "api-docs.html", {"user_name": user["name"]}
    )


@router.get("/ui/api-description")
async def description(request: Request) -> Response:
    return await coordinator.pass_on(
        request, "openapi.json", [("GET", r"openapi\.json")], max_body=0
    )
