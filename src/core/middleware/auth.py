# -*- coding: utf-8 -*-
# FILE: src/core/middleware/auth.py
"""
Service-key authentication for the LangGraph service (pure ASGI).

Why this replaced the old ``auth_middleware`` function
------------------------------------------------------
The previous implementation was skipped entirely when ``AUTH_ENABLED`` was
false (the default) and raised ``HTTPException(501)`` for *every* route when it
was true.  Raising inside ``@app.middleware("http")`` surfaces as HTTP 500, so
there was no working way to protect routes such as ``/rpc-clusters``,
``/threads`` or ``/nodes``.

Behaviour
---------
* Every HTTP/WebSocket request must present ``LANGGRAPH_API_KEY`` either as
  ``X-API-Key: <key>`` or ``Authorization: Bearer <key>``.  Comparison is
  constant-time.
* Public paths (no key needed): ``/health`` plus anything listed in
  ``AUTH_PUBLIC_PATHS`` (comma separated, exact match).
* ``/nodes/heartbeat`` and ``/nodes/models`` are let through because their
  handlers authenticate the NODE's own signed token (NODEs do not hold the
  service key).
* CORS preflight (``OPTIONS``) is passed through; CORSMiddleware answers it.
* If no key is configured, or it is a placeholder / shorter than 16 chars,
  the service answers 503 (fail closed).
* The only bypass is an explicit developer opt-out: ``AUTH_ENABLED=false``
  **and** ``ENVIRONMENT=development``.  It is never honoured otherwise.
* Keycloak sign-in (#261): a Bearer value shaped like a JWT is let through
  only to routes that declare ``identity.access.require_principal``. That
  dependency checks the token, the principal and its role on every request.
  On any other route a JWT is just a wrong key (401).
* Application keys (#179): a value that starts with ``ntk_c_`` is let
  through only to routes that declare ``identity.access.require_access``,
  which checks the key, its scope and its quota. Every other route,
  administration included, answers 403 to one: an application key is never
  a way into administration.
"""

import hmac
import json
import logging
import os
from typing import Iterable, Optional

from starlette.routing import Match

from identity.tokens import looks_like_jwt

logger = logging.getLogger(__name__)

# Paths whose handlers perform their own (different) authentication:
#   /nodes/heartbeat, /nodes/models, /nodes/models/file
#                     a NODE's signed token
#   /nodes/enrol      a single-use enrolment token (issue #162)
SELF_AUTHENTICATED_PATHS = frozenset(
    {
        "/nodes/heartbeat",
        "/nodes/enrol",
        "/nodes/models",
        "/nodes/models/file",
        "/nodes/work",
        "/nodes/work/answer",
    }
)


# Where people sign in (routes/sign_in.py): asked before anybody has a token.
WHERE_TO_SIGN_IN = "/.well-known/oauth-protected-resource"

# The MCP server (routes/mcp.py), and where its clients learn where to sign in.
MCP = "/mcp"
WHERE_TO_SIGN_IN_FOR_MCP = WHERE_TO_SIGN_IN + MCP


def web_url() -> str:
    """The address at which people open NETTRADES, or ""."""
    return os.getenv("NETTRADES_WEB_URL", "").strip().rstrip("/")


def challenge(path: str) -> str:
    """The WWW-Authenticate header of a 401. An MCP client finds the way to
    sign in from it (RFC 9728)."""
    if path != MCP or not web_url():
        return "Bearer"
    return f'Bearer resource_metadata="{web_url()}/api{WHERE_TO_SIGN_IN_FOR_MCP}"'


def _public_paths() -> frozenset:
    extra = os.getenv("AUTH_PUBLIC_PATHS", "")
    # liveness and readiness probes
    paths = {"/health", "/ready", WHERE_TO_SIGN_IN, WHERE_TO_SIGN_IN_FOR_MCP}
    paths.update(p.strip() for p in extra.split(",") if p.strip())
    return frozenset(paths)


def auth_bypassed() -> bool:
    """True only for an explicit local-development opt-out."""
    disabled = os.getenv("AUTH_ENABLED", "true").lower() == "false"
    dev = os.getenv("ENVIRONMENT", "production").lower() == "development"
    return disabled and dev


def extract_presented_key(headers: Iterable) -> Optional[str]:
    """Return the key from X-API-Key or an ``Authorization: Bearer`` header."""
    x_api_key = None
    bearer = None
    for raw_name, raw_value in headers:
        name = raw_name.decode("latin-1").lower()
        if name == "x-api-key":
            x_api_key = raw_value.decode("latin-1")
        elif name == "authorization":
            value = raw_value.decode("latin-1")
            if value[:7].lower() == "bearer ":
                bearer = value[7:].strip()
    return x_api_key or bearer


_PLACEHOLDER_KEYS = frozenset(
    {
        "changeit",
        "change-me",
        "changeme",
        "secret",
        "password",
        "admin",
        "test",
        "default",
        "example",
        "your-api-key",
        "your_api_key",
    }
)
MIN_KEY_LENGTH = 16


def key_is_weak(key: str) -> bool:
    """True for empty/placeholder/short keys (e.g. the .env.example default)."""
    k = (key or "").strip().lower()
    return len(k) < MIN_KEY_LENGTH or k in _PLACEHOLDER_KEYS


def key_matches(presented: Optional[str], expected: str) -> bool:
    if not presented or not expected:
        return False
    return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))


async def _deny(send, status: int, detail: str, www_authenticate: str = "") -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if www_authenticate:
        headers.append((b"www-authenticate", www_authenticate.encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _route_declares(scope, kind: str) -> bool:
    """True when the route this request goes to declares require_principal
    (kind "signin") or require_access (kind "application_key"). The routes
    of each kind are worked out once and kept on the app."""
    app = scope.get("app")
    router = getattr(app, "router", None)
    if router is None:
        return False
    attr = f"_{kind}_routes"
    cache = getattr(app.state, attr, None)
    if cache is None or cache[0] is not router.routes or cache[1] != len(router.routes):
        from identity import access

        test = (
            access.accepts_signin
            if kind == "signin"
            else access.accepts_application_key
        )
        routes = [r for r in access.every_route(router.routes) if test(r)]
        cache = (router.routes, len(router.routes), routes)
        setattr(app.state, attr, cache)
    for route in cache[2]:
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return True
    return False


def _route_accepts_signin(scope) -> bool:
    return _route_declares(scope, "signin")


def looks_like_application_key(value: Optional[str]) -> bool:
    """The form of a Coordinator application key (application_keys.PREFIX),
    kept here so the middleware needs no database module."""
    return isinstance(value, str) and value.startswith("ntk_c_")


class ServiceKeyAuthMiddleware:
    """ASGI middleware enforcing the service API key on every route."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        if auth_bypassed():
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if (
            (scope["type"] == "http" and scope.get("method") == "OPTIONS")
            or path in _public_paths()
            or path in SELF_AUTHENTICATED_PATHS
        ):
            await self.app(scope, receive, send)
            return

        expected = os.getenv("LANGGRAPH_API_KEY", "")
        if not expected or key_is_weak(expected):
            # Fail closed: an unset, placeholder ('changeit') or short key would
            # let anyone who knows the documented default straight in.
            logger.error(
                "LANGGRAPH_API_KEY is unset or weak (need >= %d chars, not a "
                "placeholder); refusing %s",
                MIN_KEY_LENGTH,
                path,
            )
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1013})
            else:
                await _deny(send, 503, "Service authentication is not configured")
            return

        presented = extract_presented_key(scope.get("headers", []))
        if looks_like_application_key(presented):
            if scope["type"] == "http" and _route_declares(scope, "application_key"):
                # The route's require_access dependency checks the key.
                await self.app(scope, receive, send)
            elif scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await _deny(
                    send, 403, "application keys are not accepted on this route"
                )
            return
        if (
            scope["type"] == "http"
            and looks_like_jwt(presented)
            and _route_accepts_signin(scope)
        ):
            # The route's require_principal dependency checks the token.
            await self.app(scope, receive, send)
            return
        if not key_matches(presented, expected):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await _deny(send, 401, "Missing or invalid API key", challenge(path))
            return

        await self.app(scope, receive, send)
