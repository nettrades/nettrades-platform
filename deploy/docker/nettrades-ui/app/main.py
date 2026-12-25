# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/main.py
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
# PURPOSE:
#   NETTRADES-UI – FastAPI chat interface.
#
# FEATURES:
#   - Streaming chat with the organisation's models, through the Coordinator
#     (coordinator.py), which decides which one answers
#   - The agents, through the Coordinator's /runs
#   - Pictures as part of a message, for models that can see (base64 data URLs)
#   - Client-side PDF text extraction + server-side fallback
#   - Voice-to-text via a local ASR microservice (FunASR SenseVoice)
#   - Light / dark theme (client-side, persisted)
#   - Admin console mounted at /admin (login-gated)
# =============================================================================

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

import httpx
import uvicorn
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app import coordinator
from app.guards import (
    cookie_secure,
    declared_length_too_large,
    extract_pdf_text,
    max_upload_bytes,
    read_limited,
    require_chat_access,
    resolve_session_secret,
)
from app.headers import BrowserRules

# -----------------------------------------------------------------------------
# Configuration (must be defined BEFORE app / middleware / routers)
#
# ORDER MATTERS: these variables must be defined BEFORE app = FastAPI(...),
# because the SessionMiddleware below reads SESSION_SECRET, and the admin
# router needs the app object.
# -----------------------------------------------------------------------------
APP_NAME = "NETTRADES-UI"
VERSION = "1.1.0"

DOMAIN = os.getenv("DOMAIN", "localhost")
ODOO_URL = os.getenv("ODOO_URL", "http://odoo:8069")
ODOO_PROXY_URL = os.getenv("ODOO_PROXY_URL", "http://odoo-proxy:8080")
ODOO_API_KEY = os.getenv("ODOO_API_KEY", "")
AUTH_ENABLED = os.getenv("AUTH_ENABLED", "false").lower() == "true"
SESSION_SECRET = resolve_session_secret(
    os.getenv("SESSION_SECRET"), logging.getLogger("nettrades-ui")
)
UI_API_KEY = os.getenv("UI_API_KEY", "")

ASR_SERVICE_URL = os.getenv("ASR_SERVICE_URL", "http://asr:9000")
ASR_MODEL = os.getenv("ASR_MODEL", "sensevoice-q8")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# -----------------------------------------------------------------------------
# FastAPI app
# -----------------------------------------------------------------------------
# No pages about this app's own API: they would load their scripts from
# another site, and only the pages here use it.
app = FastAPI(
    title=APP_NAME,
    version=VERSION,
    description="NETTRADES Sovereign AI Chat Interface",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# The pages (templates/) and their scripts and styles (static/). The image
# also has launcher/markdown.js in static/ (see the Dockerfile).
HERE = Path(__file__).resolve().parent.parent
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


# -----------------------------------------------------------------------------
# Exception handler: redirect browser 401s to the login page
# -----------------------------------------------------------------------------
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """
    A browser navigating to a page that raises 401 should be redirected to
    the login form. A fetch() or curl call should still get JSON.
    """
    accept = request.headers.get("accept", "")
    wants_html = "text/html" in accept
    if exc.status_code == 401 and wants_html:
        next_url = request.url.path
        if request.url.query:
            next_url += "?" + request.url.query
        return RedirectResponse(url=f"/admin/login?next={next_url}", status_code=303)
    from fastapi.exception_handlers import http_exception_handler as default_handler

    return await default_handler(request, exc)


# -----------------------------------------------------------------------------
# Middleware (AFTER app is created)
# -----------------------------------------------------------------------------
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="nettrades_admin_session",
    max_age=60 * 60 * 8,
    same_site="strict",
    https_only=cookie_secure(DOMAIN, os.getenv("COOKIE_SECURE")),
)


@app.middleware("http")
async def reject_oversized_uploads(request: Request, call_next):
    if (
        request.method == "POST"
        and request.url.path in ("/api/attachments/extract", "/api/voice/transcribe")
        and declared_length_too_large(request)
    ):
        return JSONResponse(
            {
                "detail": f"File too large (max {max_upload_bytes() // (1024 * 1024)} MB)"
            },
            status_code=413,
        )
    return await call_next(request)


# Added last, so it is the outermost: every answer gets the headers.
app.add_middleware(BrowserRules, studio_url=os.getenv("LANGGRAPH_STUDIO_URL", ""))


# -----------------------------------------------------------------------------
# Routers
# -----------------------------------------------------------------------------
from app.admin import router as admin_router

app.include_router(admin_router)


# -----------------------------------------------------------------------------
# Pydantic models
# -----------------------------------------------------------------------------
class ChatContentPart(BaseModel):
    type: str  # "text" | "image_url"
    text: Optional[str] = None
    image_url: Optional[Dict[str, str]] = None


class ChatMessage(BaseModel):
    role: str
    # Text, or a list of OpenAI-style parts: texts and pictures.
    content: Union[str, List[ChatContentPart]]


class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    # A name from /api/models. None leaves it to the administrator's rule.
    model: Optional[str] = None
    # The agents answer, not a model.
    agents: bool = False
    system_prompt: Optional[str] = None


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def _get_user(request: Request) -> Optional[dict]:
    return request.session.get("user")


def _auth_headers_for_asr() -> Dict[str, str]:
    headers = {"Accept": "application/json"}
    if UI_API_KEY:
        headers["X-API-Key"] = UI_API_KEY
    return headers


def _content_to_openai(content: Union[str, List[ChatContentPart]]) -> Any:
    """Normalise the incoming content to the OpenAI wire format."""
    if isinstance(content, str):
        return content
    out = []
    for part in content:
        if part.type == "text" and part.text is not None:
            out.append({"type": "text", "text": part.text})
        elif part.type == "image_url" and part.image_url:
            out.append({"type": "image_url", "image_url": part.image_url})
    return out


def _text_of(content: Union[str, List[ChatContentPart]]) -> str:
    """What a message says, without its pictures: the agents take text."""
    if isinstance(content, str):
        return content
    return "\n\n".join(p.text for p in content if p.type == "text" and p.text)


def _messages(request: ChatRequest, content_of: Callable) -> List[dict]:
    """The conversation, with the person's own instructions first."""
    said = [
        {"role": m.role, "content": content_of(m.content)} for m in request.messages
    ]
    if request.system_prompt:
        said.insert(0, {"role": "system", "content": request.system_prompt})
    return said


def _event(data: dict) -> str:
    """One piece of a streamed answer (server-sent events)."""
    return f"data: {json.dumps(data)}\n\n"


# -----------------------------------------------------------------------------
# Page routes
# -----------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Serve the chat, with who is signed in."""
    try:
        user = _get_user(request) or {}
        template = templates.get_template("index.html")
        content = template.render(
            version=VERSION,
            user_name=user.get("name") or user.get("username") or "",
            is_admin="yes" if user.get("is_admin") else "",
        )
        return HTMLResponse(content=content)
    except Exception:
        # The exception text stays in the log: it can name internal hosts and
        # paths, and putting it into the page unescaped would also be HTML
        # injection.
        logger.exception("Template rendering error")
        return HTMLResponse(
            content="<html><body><h1>UI Error</h1><p>The page could not be rendered. "
            "Details are in the nettrades-ui log.</p></body></html>",
            status_code=500,
        )


# -----------------------------------------------------------------------------
# Auth identity
# -----------------------------------------------------------------------------
@app.get("/api/auth/me")
async def whoami(request: Request):
    user = _get_user(request)
    if not user:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": {
            "uid": user.get("uid"),
            "username": user.get("username"),
            "name": user.get("name"),
            "is_admin": bool(user.get("is_admin")),
        },
    }


# -----------------------------------------------------------------------------
# Health & models
# -----------------------------------------------------------------------------
@app.get("/api/health")
async def health():
    return {"status": "ok", "service": APP_NAME, "version": VERSION}


@app.get("/api/models", dependencies=[Depends(require_chat_access)])
async def list_models():
    """The models a person may choose here, and the one that answers when they
    choose none: the Coordinator's list, which follows the administrator's
    rule."""
    return await coordinator.relay("GET", "/v1/models", timeout=10)


# -----------------------------------------------------------------------------
# Chat
# -----------------------------------------------------------------------------
@app.post("/api/chat", dependencies=[Depends(require_chat_access)])
async def chat(request: ChatRequest):
    if request.agents:
        return await chat_with_agents(request)
    return await chat_with_model(request)


async def chat_with_model(request: ChatRequest):
    """An answer written by a model. The Coordinator decides which one, and
    the answer names it."""
    body: Dict[str, Any] = {
        "messages": _messages(request, _content_to_openai),
        "stream": True,
        "stream_options": {"include_usage": True},  # the size, at the end
    }
    if request.model:
        body["model"] = request.model
    return await coordinator.relay("POST", "/v1/chat/completions", json=body)


async def chat_with_agents(request: ChatRequest):
    """An answer from the agents. They give it as a whole; the page gets it
    in the form of a model's answer, so it reads both the same way."""

    async def written():
        try:
            r = await coordinator.client.post(
                f"{coordinator.URL}/runs",
                headers={"X-API-Key": coordinator.KEY},
                json={"messages": _messages(request, _text_of)},
                timeout=600,
            )
            if r.status_code == 503 and "retry-after" in r.headers:
                # The model they work with is away for a moment. The
                # Coordinator says which one, why, and when to ask again.
                yield _event({"error": {"message": r.json()["detail"]}})
                return
            r.raise_for_status()
            text = r.json()["messages"][0]["content"]
        except Exception as e:
            # What went wrong can name internal hosts: it stays in the log.
            logger.error("The agents gave no answer: %s: %s", type(e).__name__, e)
            text = "the agents could not finish it. You can choose a model instead"
            yield _event({"error": {"message": text}})
            return
        yield _event({"choices": [{"delta": {"content": text}}]})
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        written(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )


# -----------------------------------------------------------------------------
# Attachments
# -----------------------------------------------------------------------------
@app.post("/api/attachments/extract", dependencies=[Depends(require_chat_access)])
async def extract_attachment(file: UploadFile = File(...)):
    """
    Extract plain text from a PDF or text file.

    Images are handled client-side (read as DataURL and sent inline).
    PDFs are sent here so the browser does not need pdf.js.
    """
    suffix = os.path.splitext(file.filename or "")[1].lower()
    data = await read_limited(file)

    if suffix in (
        ".txt",
        ".md",
        ".csv",
        ".json",
        ".log",
        ".py",
        ".js",
        ".ts",
        ".html",
        ".css",
        ".yaml",
        ".yml",
        ".xml",
    ):
        try:
            return {"text": data.decode("utf-8", "replace"), "filename": file.filename}
        except Exception:
            logger.exception("Text attachment decoding failed")
            return {
                "text": "",
                "filename": file.filename,
                "error": "Could not read the file",
            }

    if suffix == ".pdf":
        try:
            # CPU-bound: keep it off the event loop; in-memory, so no temp file to leak
            text = await run_in_threadpool(extract_pdf_text, data)
            return {"text": text, "filename": file.filename}
        except Exception:
            logger.exception("PDF extraction failed")
            return {
                "text": "",
                "filename": file.filename,
                "error": "Could not extract text from this PDF",
            }

    return {
        "text": "",
        "filename": file.filename,
        "error": f"Unsupported file type: {suffix}",
    }


# -----------------------------------------------------------------------------
# Voice transcription
# -----------------------------------------------------------------------------
@app.post("/api/voice/transcribe", dependencies=[Depends(require_chat_access)])
async def transcribe_audio(file: UploadFile = File(...)):
    """
    Proxy an audio blob to the local ASR microservice.

    The ASR service (FunASR SenseVoice by default) accepts a multipart
    upload and returns {"text": "..."}.
    """
    if not ASR_SERVICE_URL:
        raise HTTPException(status_code=503, detail="ASR service not configured")
    data = await read_limited(file)
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(
                f"{ASR_SERVICE_URL}/transcribe",
                files={
                    "file": (
                        file.filename or "audio.webm",
                        data,
                        file.content_type or "audio/webm",
                    )
                },
                headers=_auth_headers_for_asr(),
            )
        if r.status_code != 200:
            raise HTTPException(
                status_code=502, detail=f"ASR service error: {r.text[:200]}"
            )
        body = r.json()
        return {"text": body.get("text", "")}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ASR request failed: {e}")


# -----------------------------------------------------------------------------
# GPU / discovery (unchanged behaviour)
# -----------------------------------------------------------------------------
@app.get("/api/gpu/status")
async def get_gpu_status():
    """
    Get GPU status from the GPU admin module.
    This queries Odoo for GPU node status.
    """
    try:
        async with httpx.AsyncClient() as client:
            # Query Odoo via the proxy
            response = await client.get(
                f"{ODOO_PROXY_URL}/api/gpu/nodes",
                headers={"X-API-Key": ODOO_API_KEY},
                timeout=10.0,
            )
            if response.status_code == 200:
                return response.json()
            return {"error": "Failed to fetch GPU status"}
    except Exception:
        # Public endpoint: the exception text (proxy host, port, library
        # error) stays in the log.
        logger.exception("Error fetching GPU status")
        return {"error": "Failed to fetch GPU status"}


@app.get("/api/discovery/peers")
async def get_discovered_peers():
    """
    Get discovered peers from the bridge discovery service.
    """
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{ODOO_PROXY_URL}/api/bridge/discovery/peers",
                headers={"X-API-Key": ODOO_API_KEY},
                timeout=10.0,
            )
            if response.status_code == 200:
                return response.json()
            return {"peers": []}
    except Exception as e:
        logger.error(f"Error fetching peers: {e}")
        return {"peers": []}


# =============================================================================
# Entry point
# =============================================================================
if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="info",
    )
