# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/headers.py
# =============================================================================
# PURPOSE:
#   What every answer of this app tells the browser it may do with it:
#
#   - Run only the scripts and use only the styles this app serves itself. The
#     pages in templates/ have none inside them, and load nothing from another
#     site: they work without the internet, and nobody else learns who uses
#     them or when.
#   - Never turn a text into HTML (Trusted Types). What a model, a NODE or a
#     person wrote is put into a page as text, and the browser refuses a
#     script that tries otherwise.
#   - Install the pages like an app, from the manifest that this app serves
#     (static/manifest.json). There is no service worker: a phone keeps
#     nothing of what was asked or answered, and without a connection the
#     browser says so itself.
#   - Never show a page of ours inside a page of another site, nor another
#     page inside one of ours.
#   - Keep no copy of a page or an answer on disk. Scripts and styles may be
#     kept, but the browser asks each time whether they changed, so after an
#     update nobody runs the old ones.
#
#   src/core/tests/test_ui_pages.py checks the pages against these rules, and
#   launcher/test-e2e/web-pages.js and web-chat.js open them in a browser
#   that applies them.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from starlette.datastructures import MutableHeaders

PAGE_POLICY = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "manifest-src 'self'; "
    "connect-src 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "require-trusted-types-for 'script'; "
    "trusted-types 'none'"
)


class BrowserRules:
    """ASGI middleware that adds the headers. It never holds an answer back,
    so one that is written piece by piece still arrives that way."""

    def __init__(self, app):
        self.app = app
        self.headers = {
            "Content-Security-Policy": PAGE_POLICY,
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "same-origin",
            "Cross-Origin-Opener-Policy": "same-origin",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
        }

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        kept = "no-cache" if scope["path"].startswith("/static/") else "no-store"

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # A page that somebody else wrote brings a stricter policy of
                # its own (first.py).
                own = headers.get("Content-Security-Policy")
                headers.update(self.headers)
                if own:
                    headers["Content-Security-Policy"] = own
                headers.setdefault("Cache-Control", kept)
            await send(message)

        await self.app(scope, receive, send_with_headers)
