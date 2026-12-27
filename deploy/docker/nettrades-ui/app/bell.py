# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/bell.py
# PURPOSE:
#   The notifications of the person who is signed in, for the bell on every page
#   (static/bell.js, #272). This passes its requests on to the Coordinator.
#
#   An open page asks again and again how many are new. As long as nobody uses
#   the page it says so (idle=true), and the session isn't renewed for it
#   (sessions.py): a page that is left open doesn't keep anybody signed in.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from fastapi import APIRouter, Request
from fastapi.responses import Response

from app import coordinator

router = APIRouter()

PASSED_ON = [
    ("GET", r"notifications"),
    ("GET", r"notifications/unread"),
    ("POST", r"notifications/ntf_[0-9A-Z]{26}/read"),
    ("POST", r"notifications/read-all"),
    ("GET", r"notifications/mail"),
    ("PUT", r"notifications/mail"),
]


@router.api_route("/ui/notifications", methods=["GET"])
@router.api_route("/ui/notifications/{path:path}", methods=["GET", "POST", "PUT"])
async def ask_the_coordinator(request: Request, path: str = "") -> Response:
    asked = f"notifications/{path}" if path else "notifications"
    return await coordinator.pass_on(request, asked, PASSED_ON, max_body=5000)
