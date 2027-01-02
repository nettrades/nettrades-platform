# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/conversations.py
# PURPOSE:
#   The conversations of the person who is signed in (#643), for the chat
#   (static/conversations.js). The Coordinator keeps them and decides whose
#   they are; nothing of them is kept here. Likewise what the assistant
#   remembers about the person (#282), the assistants that people build (#288),
#   and the projects that they are in (#281).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from fastapi import APIRouter, Request
from fastapi.responses import Response

from app import coordinator

router = APIRouter()

_ONE = r"conversations/cnv_[0-9A-Z]{26}"
_MEMORY = r"memories/mem_[0-9A-Z]{26}"
_PROJECT = r"projects/prj_[0-9A-Z]{26}"
_ASSISTANT = r"studio/assistants/ast_[0-9A-Z]{26}"
PASSED_ON = [
    ("GET", r"conversations(/search|/download|/web)?"),
    ("POST", r"conversations(/upload)?"),
    ("DELETE", r"conversations"),
    ("GET", rf"{_ONE}(/download|/messages/\d{{1,9}})?"),
    ("PATCH", _ONE),
    ("DELETE", _ONE),
    ("PUT", rf"{_ONE}/messages/\d{{1,9}}/marks"),
    ("PUT", rf"{_ONE}/project"),
    ("GET", r"projects(/without-manager)?"),
    ("POST", r"projects"),
    ("GET", rf"{_PROJECT}(/members|/people)?"),
    ("PUT", rf"{_PROJECT}(/members/prn_[0-9A-Z]{{26}})?"),
    ("DELETE", rf"{_PROJECT}(/members/prn_[0-9A-Z]{{26}})?"),
    ("GET", r"memories(/download)?"),
    ("PUT", r"memories/choice"),
    ("POST", r"memories(/upload)?"),
    ("DELETE", r"memories"),
    ("PUT", _MEMORY),
    ("DELETE", _MEMORY),
    ("GET", r"studio/assistants"),
    ("POST", r"studio/assistants"),
    ("POST", r"studio/assistants/from-file(/look)?"),
    ("GET", rf"{_ASSISTANT}(/versions|/file)?"),
    ("PUT", rf"{_ASSISTANT}(/sharing|/offer)?"),
    ("DELETE", rf"{_ASSISTANT}(/offer)?"),
    ("POST", rf"{_ASSISTANT}/versions/\d{{1,9}}/(restore|checks/\d{{1,2}})"),
]
# One conversation that a browser kept; the Coordinator has the same limit.
MAX_BODY = 16 << 20


@router.api_route(
    "/ui/conversations/{path:path}", methods=sorted({m for m, _ in PASSED_ON})
)
async def ask_the_coordinator(path: str, request: Request) -> Response:
    return await coordinator.pass_on(request, path, PASSED_ON, max_body=MAX_BODY)
