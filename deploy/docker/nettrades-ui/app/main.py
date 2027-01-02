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
#   - Voice-to-text via a local ASR microservice
#   - Light / dark theme (client-side, persisted)
#   - Signing in through the Coordinator's Keycloak (signin.py)
#   - Admin console at /admin, for administrators, operators and auditors
# =============================================================================

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union
from urllib.parse import urlencode

import httpx
import uvicorn
import valkey.asyncio
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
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

from app import coordinator, signin
from app.guards import (
    cookie_secure,
    declared_length_too_large,
    max_upload_bytes,
    read_limited,
    require_chat_access,
    resolve_session_secret,
)
from app.headers import BrowserRules
from app.sessions import MemoryValkey, SessionMiddleware, cookie_name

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
AUTH_ENABLED = os.getenv("AUTH_ENABLED", "false").lower() == "true"
SESSION_SECRET = resolve_session_secret(
    os.getenv("SESSION_SECRET"), logging.getLogger("nettrades-ui")
)
UI_API_KEY = os.getenv("UI_API_KEY", "")

ASR_SERVICE_URL = os.getenv("ASR_SERVICE_URL", "http://asr:9000")
# Which modules are on (deploy/docker/catalogue.json); without a word, all
_MODULES = os.getenv("NETTRADES_MODULES")
SPEECH = _MODULES is None or "speech" in _MODULES.split(",")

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
    the sign-in. A fetch() or curl call should still get JSON.
    """
    accept = request.headers.get("accept", "")
    wants_html = "text/html" in accept
    if exc.status_code == 401 and wants_html:
        next_url = request.url.path
        if request.url.query:
            next_url += "?" + request.url.query
        return RedirectResponse(
            url=f"/auth/login?{urlencode({'next': next_url})}", status_code=303
        )
    if exc.status_code == 404 and wants_html:
        return templates.TemplateResponse(
            request,
            "signin.html",
            {
                "title": "There is no such page",
                "text": "",
                "action": "/",
                "label": "Go to the first page",
            },
            status_code=404,
        )
    from fastapi.exception_handlers import http_exception_handler as default_handler

    return await default_handler(request, exc)


# -----------------------------------------------------------------------------
# Middleware (AFTER app is created)
# -----------------------------------------------------------------------------
# People sign in at NETTRADES_WEB_URL, whatever kind of address that is.
SECURE = cookie_secure(
    DOMAIN,
    os.getenv("COOKIE_SECURE")
    or ("true" if os.getenv("NETTRADES_WEB_URL", "").startswith("https://") else ""),
)
COOKIE = cookie_name(SECURE)


def _valkey():
    """Where the sessions are: any replica of this app finds them there."""
    address = os.getenv("NETTRADES_SESSIONS_URL", "")
    if not address:
        logger.warning(
            "NETTRADES_SESSIONS_URL is not set: sessions end with this process"
        )
        return MemoryValkey()
    # Requests wait for a free connection rather than opening ever more.
    pool = valkey.asyncio.BlockingConnectionPool.from_url(
        address,
        max_connections=50,
        timeout=5,
        socket_timeout=5,
        socket_connect_timeout=5,
        health_check_interval=30,
    )
    return valkey.asyncio.Valkey(connection_pool=pool)


signin.configure(os.environ, SESSION_SECRET, _valkey(), COOKIE, SECURE)
app.add_middleware(
    SessionMiddleware, sessions=lambda: signin.setup.sessions, cookie=COOKIE
)


@app.middleware("http")
async def reject_oversized_uploads(request: Request, call_next):
    if (
        request.method == "POST"
        and request.url.path in ("/ui/attachments/extract", "/ui/voice/transcribe")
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
app.add_middleware(BrowserRules)


# -----------------------------------------------------------------------------
# Routers
# -----------------------------------------------------------------------------
from app.admin import router as admin_router
from app.api_docs import router as api_docs_router
from app.bell import router as bell_router
from app.conversations import router as conversations_router
from app.documents import router as documents_router
from app.experts import router as experts_router
from app.first import router as first_router
from app.keys import router as keys_router
from app.reading import router as reading_router
from app.workflows import router as workflows_router
from app.workspaces import router as workspaces_router

app.include_router(admin_router)
app.include_router(experts_router)
app.include_router(first_router)
app.include_router(workflows_router)
app.include_router(workspaces_router)
app.include_router(keys_router)
app.include_router(reading_router)
app.include_router(api_docs_router)
app.include_router(bell_router)
app.include_router(documents_router)
app.include_router(conversations_router)
app.include_router(signin.router)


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
    # A name from /ui/models. None leaves it to the administrator's rule.
    model: Optional[str] = None
    # The agents answer, not a model.
    agents: bool = False
    # The answer comes from the documents of the workspace, with its sources.
    documents: bool = False
    # The web is searched for the question, in a chat that was begun for it.
    web: bool = False
    # The model gets what the person wanted to be remembered.
    memory: bool = False
    # The ID of the assistant that is asked.
    assistant: Optional[str] = None
    system_prompt: Optional[str] = None
    # The conversation on the Coordinator that the question belongs to: its
    # "id", "parent" and "files". messages then holds the new question only.
    conversation: Optional[Dict[str, Any]] = None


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


def _of_the_conversation(request: ChatRequest) -> Dict[str, Any]:
    return {"conversation": request.conversation} if request.conversation else {}


def _event(data: dict) -> str:
    """One piece of a streamed answer (server-sent events)."""
    return f"data: {json.dumps(data)}\n\n"


def _as(request: Request) -> Dict[str, Any]:
    """For whom the Coordinator is asked: the person who is signed in, in the
    workspace they chose, so their rights and their workspace's rules count.
    Without one (guards.anonymous_allowed) this app asks for itself."""
    if not _get_user(request):
        return {}
    workspace = request.headers.get("x-nettrades-workspace")
    return {
        "person": request.state.token,
        "headers": {"X-NETTRADES-Workspace": workspace} if workspace else None,
    }


# -----------------------------------------------------------------------------
# Page routes
# -----------------------------------------------------------------------------
@app.get("/chat", response_class=HTMLResponse)
async def index(request: Request):
    """Serve the chat, with who is signed in."""
    try:
        user = _get_user(request) or {}
        template = templates.get_template("index.html")
        content = template.render(
            version=VERSION,
            user_name=user.get("name") or "",
            is_admin="yes" if user.get("is_admin") else "",
            speech=SPEECH,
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
@app.get("/ui/auth/me")
async def whoami(request: Request):
    user = _get_user(request)
    if not user:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": {
            "id": user["id"],
            "name": user["name"],
            "roles": user["roles"],
            "is_admin": user["is_admin"],
        },
    }


# -----------------------------------------------------------------------------
# Health & models
# -----------------------------------------------------------------------------
@app.get("/ui/health")
async def health():
    return {"status": "ok", "service": APP_NAME, "version": VERSION}


@app.get("/ui/models", dependencies=[Depends(require_chat_access)])
async def list_models(request: Request):
    """The models a person may choose here, and the one that answers when they
    choose none: the Coordinator's list, which follows the administrator's
    rule."""
    return await coordinator.relay("GET", "/v1/models", timeout=10, **_as(request))


# -----------------------------------------------------------------------------
# Chat
# -----------------------------------------------------------------------------
@app.post("/ui/chat", dependencies=[Depends(require_chat_access)])
async def chat(request: ChatRequest, http: Request):
    if request.agents:
        return await chat_with_agents(request, _as(http))
    return await chat_with_model(request, _as(http))


async def chat_with_model(request: ChatRequest, who: Dict[str, Any]):
    """An answer written by a model. The Coordinator decides which one, and
    the answer names it."""
    body: Dict[str, Any] = {
        "messages": _messages(request, _content_to_openai),
        "stream": True,
        "stream_options": {"include_usage": True},  # the size, at the end
    }
    if request.model:
        body["model"] = request.model
    more = _of_the_conversation(request)
    if request.documents:
        more["documents"] = {}
    if request.web:
        more["web"] = {}
    if request.memory:
        more["memory"] = True
    if request.assistant:
        more["assistant"] = request.assistant
    if more:
        body["nettrades"] = more
    return await coordinator.relay("POST", "/v1/chat/completions", json=body, **who)


async def chat_with_agents(request: ChatRequest, who: Dict[str, Any]):
    """An answer from the agents. They give it as a whole; the page gets it
    in the form of a model's answer, so it reads both the same way."""

    asked: Dict[str, Any] = {"messages": _messages(request, _text_of)}
    if request.conversation:
        # The Coordinator keeps the question as it is, also its pictures.
        asked = {
            "messages": _messages(request, _content_to_openai),
            "nettrades": _of_the_conversation(request),
        }

    async def written():
        try:
            r = await coordinator.client.post(
                f"{coordinator.URL}/runs",
                headers=coordinator.asking(**who),
                json=asked,
                timeout=600,
            )
            if r.status_code == 503 and "retry-after" in r.headers:
                # The model they work with is away for a moment. The
                # Coordinator says which one, why, and when to ask again.
                yield _event({"error": {"message": r.json()["detail"]}})
                return
            if r.status_code in (400, 401, 403, 404, 409, 422) and who:
                # About the person or their workspace: they can do something.
                yield _event({"error": {"message": coordinator.reason(r)}})
                return
            r.raise_for_status()
            said = r.json()
            text = said["messages"][0]["content"]
        except Exception as e:
            # What went wrong can name internal hosts: it stays in the log.
            logger.error("The agents gave no answer: %s: %s", type(e).__name__, e)
            text = "the agents could not finish it. You can choose a model instead"
            yield _event({"error": {"message": text}})
            return
        if "nettrades" in said:
            yield _event({"choices": [], "nettrades": said["nettrades"]})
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
DOCUMENTS = (".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp")


@app.post("/ui/attachments/extract", dependencies=[Depends(require_chat_access)])
async def extract_attachment(http: Request, file: UploadFile = File(...)):
    """The text of a document, for the question it goes with.

    Pictures don't come here: the browser puts them in the question. Text is
    text. Anything else is opened by the document reader, not in this app: the
    Coordinator asks it."""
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

    answer = {"text": "", "filename": file.filename}
    if suffix not in DOCUMENTS:
        return answer | {"error": f"Unsupported file type: {suffix}"}
    found = await coordinator.text_of(file.filename, data, **_as(http))
    return answer | found


# -----------------------------------------------------------------------------
# Voice transcription
# -----------------------------------------------------------------------------
@app.post("/ui/voice/transcribe", dependencies=[Depends(require_chat_access)])
async def transcribe_audio(file: UploadFile = File(...)):
    """
    Proxy an audio blob to the local ASR microservice.

    The ASR service accepts a multipart
    upload and returns {"text": "..."}.
    """
    if not SPEECH or not ASR_SERVICE_URL:
        raise HTTPException(status_code=503, detail="Speech to text is off here")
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
