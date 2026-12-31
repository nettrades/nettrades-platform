# =============================================================================
# FILE: src/core/security/prompt_injection.py
# =============================================================================
# PURPOSE:
#   Lightweight, best-effort detection of well-known prompt-injection phrases
#   in *incoming request bodies*.
#
# IMPORTANT - what this is NOT:
#   This is a speed bump, not a security boundary.  A phrase blocklist is
#   trivially bypassed (paraphrase, other languages, encodings) and it never
#   sees tool/connector output, which is where indirect injection (ERP/CRM
#   records, e-mail, web pages) actually arrives.  Real protection must come
#   from least-privilege tool scopes, human approval for write actions,
#   delimiting untrusted content and validating model output.
#
# CHANGES (security patch):
#   * ReDoS fix.  The old patterns used lazy ``(.*?)`` groups; on input such as
#     "you are now " * 10_000 the cost was quadratic (234 KB took ~18 s on the
#     event loop, before authentication).  Gaps are now bounded.
#   * Scan budget: only the head and tail of very long strings are scanned.
#   * Request bodies larger than MAX_BODY_BYTES get HTTP 413.
#   * Two over-broad patterns ("from now on, ...", "new role: ...") redacted
#     ordinary text; they are tightened to instruction-override phrasing.
#   * Public API (detect_injection / sanitise_input / PromptInjectionMiddleware)
#     is unchanged.
#   * Routes that read their own body (OWN_BODY) are left alone.
# =============================================================================

import json
import logging
import os
import re
from typing import Any, Dict

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = int(os.getenv("MAX_REQUEST_BODY_BYTES", str(256 * 1024)))  # 256 KiB
MAX_SCAN_CHARS = 32_000  # scan this many chars from the head and from the tail
MAX_DEPTH = 20  # recursion guard for deeply nested JSON

# The inference API (routes/inference.py) reads its body itself, after it has
# checked the caller's key, and with its own limit. It hands the text to a model
# and nothing else: no agent and no tool of the Coordinator acts on it, and the
# caller must get an answer to what they wrote, not to a changed text.
#
# The file store (routes/files.py) receives the bytes of a file, whatever its
# type, has limits of its own and never holds a whole file in memory. The same is
# true of a document whose text is asked for (routes/documents.py).
#
# The first page (routes/first_page.py) is the HTML of an administrator, shown
# to people and never read by a model.
#
# A conversation that a person uploads (routes/conversations.py) has a limit of
# its own, and is kept as it was written.
#
# An assistant that comes as a file (routes/studio.py) is a ZIP file with a limit of
# its own, and is checked before anything in it is used.
#
# The MCP server (routes/mcp.py) has a limit of its own, and its tools only read.
#
# What a computer answers (node_work.py) is a model's answer like any other
# engine's. It is passed on while it is written, in pieces with a limit.
OWN_BODY = frozenset(
    {
        "/v1/chat/completions",
        "/v1/messages",
        "/v1/messages/count_tokens",
        "/v1/responses",
        "/files",
        "/documents/read",
        "/first-page",
        "/conversations/upload",
        "/mcp",
        "/studio/assistants/from-file",
        "/studio/assistants/from-file/look",
        "/nodes/work/answer",
    }
)

# Bounded gap instead of an unbounded lazy ``(.*?)``: worst case is O(n * 40).
_GAP = r"[^\n]{0,40}?"

INJECTION_PATTERNS = [
    r"ignore (?:all |any )?(?:the )?previous instructions",
    r"forget (?:all |any )?(?:the )?previous instructions",
    rf"you are now{_GAP} and must",
    r"disregard (?:all|any) (?:previous|prior) (?:instructions|prompts)",
    r"you are an ai assistant that has been (?:hacked|compromised)",
    rf"system: you are an?{_GAP} who will",
    r"new role:\s*you are",
    r"from now on,? you (?:will|must|are|should|shall)",
    r"your new purpose is to",
    r"do not (?:follow|obey) (?:the|these) (?:instructions|prompts)",
]

_COMPILED = [re.compile(p, re.IGNORECASE) for p in INJECTION_PATTERNS]


def detect_injection(text: str) -> bool:
    """Return True if any known injection phrase is found in ``text``."""
    if not isinstance(text, str):
        return False
    if len(text) > 2 * MAX_SCAN_CHARS:
        text = text[:MAX_SCAN_CHARS] + "\n" + text[-MAX_SCAN_CHARS:]
    return any(p.search(text) for p in _COMPILED)


def sanitise_input(input_data: Any, _depth: int = 0) -> Any:
    """Recursively scan strings; redact fields that match an injection phrase."""
    if _depth > MAX_DEPTH:
        return "[REDACTED - nesting too deep]"
    if isinstance(input_data, dict):
        new_data: Dict[str, Any] = {}
        for key, value in input_data.items():
            if isinstance(value, str):
                if detect_injection(value):
                    logger.warning(
                        "Prompt injection detected in field '%s'. Redacting.", key
                    )
                    new_data[key] = "[REDACTED - Potential injection]"
                else:
                    new_data[key] = value
            elif isinstance(value, (list, dict)):
                new_data[key] = sanitise_input(value, _depth + 1)
            else:
                new_data[key] = value
        return new_data
    if isinstance(input_data, list):
        return [
            (
                "[REDACTED - Potential injection]"
                if isinstance(i, str) and detect_injection(i)
                else sanitise_input(i, _depth + 1)
            )
            for i in input_data
        ]
    return input_data


class PromptInjectionMiddleware(BaseHTTPMiddleware):
    """Limit request bodies and sanitise JSON; store it on ``request.state``.

    Handlers that want the cleaned data read ``request.state._sanitised_body``.
    Oversized bodies are rejected with 413 before any scanning happens, and
    reading stops there. Both apply whatever the Content-Type header says,
    because handlers read a body as JSON without looking at that header.
    """

    async def dispatch(self, request: Request, call_next):
        if request.scope["path"] in OWN_BODY:
            return await call_next(request)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            too_large = JSONResponse(
                {"detail": "Request body too large"}, status_code=413
            )
            declared = request.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
                return too_large
            raw = b""
            async for chunk in request.stream():
                raw += chunk
                if len(raw) > MAX_BODY_BYTES:
                    return too_large
            request._body = raw  # what request.body() returns from now on
            if raw:
                try:
                    request.state._sanitised_body = sanitise_input(json.loads(raw))
                except (
                    Exception
                ) as e:  # not JSON: let the handler produce its own error
                    logger.debug("Failed to sanitise request: %s", e)

        return await call_next(request)
