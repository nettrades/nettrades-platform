# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/workflows.py
# PURPOSE:
#   The page /workflows (#977): what the person who is signed in has built, and
#   what others share with them, to run. The panel is launcher/workflows-admin.js.
#   The admin console shows the same panel in a tab, and asks here too
#   (static/workflows.js), so there is one list of what is passed on.
#
#   Nothing is decided here. The Coordinator checks each request as the person,
#   in the workspace that the page names.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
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

# A workflow with long instructions, and what somebody fills in at the start.
MAX_BODY = 1_000_000
_ASSISTANT = r"ast_[0-9A-Z]{26}"
# The Launcher has the same requests in OWN (launcher/coordinator-api.js).
PASSED_ON = [
    ("GET", r"identity/me"),  # the person's workspaces
    ("GET", r"v1/models"),  # for a step that always asks the same model
    ("GET", r"studio/assistants"),  # for a step that lets one of them answer
    # A workflow is kept as an assistant is: these are the same for both.
    ("DELETE", rf"studio/assistants/{_ASSISTANT}"),
    ("PUT", rf"studio/assistants/{_ASSISTANT}/sharing"),
    ("GET", rf"studio/assistants/{_ASSISTANT}/versions"),
    ("GET", r"studio/workflows/steps"),
    ("POST", r"studio/workflows/check"),
    ("GET", r"studio/workflows"),
    ("POST", r"studio/workflows"),
    ("GET", rf"studio/workflows/{_ASSISTANT}"),
    ("PUT", rf"studio/workflows/{_ASSISTANT}"),
    ("POST", rf"studio/workflows/{_ASSISTANT}/(publish|runs)"),
    ("GET", r"studio/workflow-runs"),
    ("GET", r"studio/workflow-runs/wfr_[0-9A-Z]{26}"),
    ("POST", r"studio/workflow-runs/wfr_[0-9A-Z]{26}/stop"),
]


@router.get("/workflows", response_class=HTMLResponse)
async def workflows_page(request: Request):
    """This person's workflows."""
    user = coordinator.signed_in(request)
    return templates.TemplateResponse(
        request, "workflows.html", {"user_name": user["name"]}
    )


@router.api_route(
    "/ui/workflows/{path:path}", methods=sorted({m for m, _ in PASSED_ON})
)
async def ask_the_coordinator(path: str, request: Request) -> Response:
    return await coordinator.pass_on(request, path, PASSED_ON, max_body=MAX_BODY)
