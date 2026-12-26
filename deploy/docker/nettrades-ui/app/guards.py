"""Access and input guards for the UI's public endpoints (pure helpers).

Why this exists
---------------
/api/chat, /api/attachments/extract and /api/voice/transcribe had no
authentication at all, while the UI forwards agent requests to LangGraph using
its own LANGGRAPH_API_KEY.  With AUTH_ENABLED=false (the default) anyone who
could reach the UI therefore had the agents and free GPU time.  Uploads were
read without a size limit, PDF parsing blocked the event loop and leaked a temp
file on error, SESSION_SECRET defaulted to the public string "changeit", and
the session cookie's Secure flag was keyed on DOMAIN starting with "https",
which a bare hostname never does.
"""

import io
import ipaddress
import os
import secrets
from typing import Optional

from fastapi import HTTPException, Request

_PLACEHOLDER_SECRETS = frozenset(
    {
        "changeit",
        "change-me",
        "changeme",
        "secret",
        "password",
        "admin",
        "test",
        "default",
    }
)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 200


def resolve_session_secret(value: Optional[str], log) -> str:
    """Use the configured secret if strong, else a random per-process one.

    A known default would let anyone forge a session cookie (including an admin
    one).  A random fallback is safe by default; the only cost is that sessions
    reset when the container restarts, which the warning explains.
    """
    v = value or ""
    if len(v) < 32 or v.strip().lower() in _PLACEHOLDER_SECRETS:
        log.warning(
            "SESSION_SECRET is unset or weak; using a random per-process secret "
            "(logins reset on restart). Set SESSION_SECRET to 32+ random characters."
        )
        return secrets.token_urlsafe(48)
    return v


def cookie_secure(domain: str, override: Optional[str] = None) -> bool:
    """Whether the session cookie gets the Secure flag.

    Explicit COOKIE_SECURE wins.  Otherwise Secure for a real DNS name (TLS via
    Traefik is expected there) and not for localhost, bare IPs or .local/.lan
    names, where a Secure cookie would simply never be stored over plain http.
    """
    if override not in (None, ""):
        return str(override).lower() in ("1", "true", "yes", "on")
    host = domain.split("://")[-1].split("/")[0].rsplit(":", 1)[0].strip("[]").lower()
    if not host or host in LOOPBACK_HOSTS:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return (
        not host.endswith((".local", ".lan", ".internal", ".home.arpa")) and "." in host
    )


def max_upload_bytes() -> int:
    try:
        return max(1, int(os.getenv("MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES)))
    except ValueError:
        return DEFAULT_MAX_UPLOAD_BYTES


def anonymous_allowed(request: Request) -> bool:
    """May an UNauthenticated caller use chat/upload/voice?

    Only when auth is off AND the request comes from this machine, or the
    operator explicitly opted in with ALLOW_ANONYMOUS_UI=true.
    """
    if os.getenv("AUTH_ENABLED", "false").lower() == "true":
        return False
    if os.getenv("ALLOW_ANONYMOUS_UI", "false").lower() in ("1", "true", "yes", "on"):
        return True
    host = request.client.host if request.client else ""
    return host in LOOPBACK_HOSTS


async def require_chat_access(request: Request) -> None:
    """Dependency for chat, attachment extraction and voice transcription."""
    session = request.scope.get("session") or {}
    if session.get("user") or anonymous_allowed(request):
        return
    raise HTTPException(status_code=401, detail="Authentication required")


def declared_length_too_large(request: Request, limit: Optional[int] = None) -> bool:
    limit = limit or max_upload_bytes()
    declared = request.headers.get("content-length", "")
    # allow multipart framing overhead
    return declared.isdigit() and int(declared) > limit + 64 * 1024


async def read_limited(upload, limit: Optional[int] = None) -> bytes:
    """Read an UploadFile, refusing anything larger than the limit (HTTP 413)."""
    limit = limit or max_upload_bytes()
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status_code=413, detail=f"File too large (max {limit // (1024 * 1024)} MB)"
        )
    return data


def extract_pdf_text(data: bytes, max_pages: int = MAX_PDF_PAGES) -> str:
    """Synchronous (call via run_in_threadpool). In-memory: no temp file to leak."""
    import pdfplumber

    parts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages[:max_pages]:
            parts.append(page.extract_text() or "")
    return "\n\n".join(parts)
