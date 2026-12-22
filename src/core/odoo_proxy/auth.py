# =============================================================================
# FILE: src/core/odoo_proxy/auth.py
# =============================================================================
# PURPOSE:
#   Authentication endpoints for the NETTRADES Launcher.
#   Provides login/logout functionality via Odoo's authentication system.
#
# SESSION STORAGE (BUG-002 FIX):
#   Sessions are persisted in Valkey with a 24-hour TTL. This fixes
#   BUG-002, where the previous in-memory approach lost the session on
#   every container restart and made /auth/status always return
#   authenticated: False.
#
#   If Valkey is not reachable (VALKEY_HOST not set, or connection
#   failed), the module falls back to in-process storage. This keeps
#   local development working without Valkey, at the cost of sessions
#   not surviving a restart. The fallback is logged once at startup.
#
# UPDATES (2026-10-19):
#   - The `redis` package is now optional at import time. If it is not
#     installed, HAS_REDIS is False and `init_auth` logs a warning and
#     uses the in-process fallback. This keeps the module importable on
#     minimal environments while preserving full functionality when the
#     package is present.
#   - The `_valkey_client` annotation uses a string ("redis.Redis") so
#     that Python does not evaluate the annotation at import time. With
#     the bare `Optional[redis.Redis]` form, a missing `redis` package
#     raised NameError at module load, defeating the try/except.
#   - The HAS_REDIS guard in `init_auth` is placed in the function
#     body, after the `global` declaration. The earlier attempt placed
#     it inside the parameter list, which is not valid Python syntax.
# =============================================================================

import json
import logging
import os
import threading
import time
import uuid
from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests

try:
    import redis

    HAS_REDIS = True
except ImportError:
    HAS_REDIS = False

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["authentication"])

# -----------------------------------------------------------------------------
# Models
# -----------------------------------------------------------------------------


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    success: bool
    message: str
    session_id: str = None
    user_id: int = None
    username: str = None


# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------

ODOO_URL: Optional[str] = None
ODOO_DB: Optional[str] = None
ODOO_USER: Optional[int] = None
ODOO_PASSWORD: Optional[str] = None

# Valkey client. None when Valkey is not configured or unreachable.
#
# The annotation is a STRING, not a live type expression. This prevents
# Python from evaluating `redis.Redis` at module load when the `redis`
# package is missing. With the bare form `Optional[redis.Redis]`, the
# interpreter raised NameError during import and the try/except above
# had no effect.
_valkey_client: Optional["redis.Redis"] = None

# In-process fallback for development without Valkey. Keyed by session_id.
# Not intended for production; sessions do not survive a restart.
# In-process fallback used only when Valkey is unavailable.  It used to be a plain
# dict that never expired and grew without bound, silently turning every login
# into an immortal session.  Entries now carry an expiry and the store is capped.
_fallback_sessions: "OrderedDict[str, tuple]" = (
    OrderedDict()
)  # id -> (expires_at epoch s, data)
MAX_FALLBACK_SESSIONS = int(os.getenv("MAX_FALLBACK_SESSIONS", "10000"))
_fallback_lock = threading.Lock()

# Session lifetime. 24 hours is a reasonable default for a launcher
# used by an individual; enterprise deployments may want to shorten it.
SESSION_TTL = timedelta(hours=24)

# Valkey key prefix.
KEY_PREFIX = "nettrades:session:"


def init_auth(
    odoo_url: str,
    odoo_db: str,
    odoo_user: int,
    odoo_password: str,
    valkey_host: Optional[str] = None,
    valkey_port: int = 6379,
):
    """
    Initialise the authentication module.

    Args:
        odoo_url: The URL of the Odoo service (used to call common.login).
        odoo_db: The database name.
        odoo_user: The default internal user UID (used as a fallback).
        odoo_password: The default password (used as a fallback).
        valkey_host: Optional Valkey host. When provided, sessions are
            persisted in Valkey. When None, falls back to in-process
            storage (development only).
        valkey_port: Valkey port (default 6379).
    """
    global ODOO_URL, ODOO_DB, ODOO_USER, ODOO_PASSWORD, _valkey_client
    ODOO_URL = odoo_url
    ODOO_DB = odoo_db
    ODOO_USER = odoo_user
    ODOO_PASSWORD = odoo_password

    # If Valkey is configured but the redis package is not installed,
    # skip the connection attempt and fall back to in-process storage.
    # Without this guard, the code below would raise NameError on
    # `redis.Redis`, which is misleading — the real problem is a missing
    # package, not an unreachable Valkey.
    if valkey_host and not HAS_REDIS:
        _logger.warning(
            "Valkey host configured but redis package not installed; "
            "using in-process sessions. Install with: pip install redis"
        )
        _valkey_client = None
        return

    # Try to connect to Valkey if a host was provided.
    if valkey_host:
        try:
            client = redis.Redis(
                host=valkey_host,
                port=valkey_port,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            client.ping()
            _valkey_client = client
            _logger.info(
                "Authentication module initialised with Valkey at %s:%s",
                valkey_host,
                valkey_port,
            )
        except Exception as e:
            _logger.warning(
                "Valkey not available at %s:%s (%s). "
                "Sessions will not persist across restarts.",
                valkey_host,
                valkey_port,
                e,
            )
            _valkey_client = None
    else:
        _logger.info(
            "Authentication module initialised without Valkey. "
            "Sessions will not persist across restarts."
        )
        _valkey_client = None


# -----------------------------------------------------------------------------
# Session storage helpers
# -----------------------------------------------------------------------------


def _session_key(session_id: str) -> str:
    return f"{KEY_PREFIX}{session_id}"


def _store_session(session_id: str, data: dict) -> None:
    """Persist a session, using Valkey when available."""
    if _valkey_client is not None:
        try:
            _valkey_client.setex(
                _session_key(session_id),
                SESSION_TTL,
                json.dumps(data),
            )
            return
        except Exception as e:
            _logger.warning("Failed to store session in Valkey: %s", e)
            # Fall through to the in-process fallback so the login
            # does not fail outright.
    _fallback_put(session_id, data)


def _fallback_put(session_id: str, data: dict) -> None:
    now = time.time()
    with _fallback_lock:
        for sid in [k for k, (exp, _) in _fallback_sessions.items() if exp <= now]:
            _fallback_sessions.pop(sid, None)
        _fallback_sessions[session_id] = (now + SESSION_TTL.total_seconds(), data)
        _fallback_sessions.move_to_end(session_id)
        while len(_fallback_sessions) > MAX_FALLBACK_SESSIONS:
            _fallback_sessions.popitem(last=False)


def _fallback_get(session_id: str) -> Optional[dict]:
    with _fallback_lock:
        entry = _fallback_sessions.get(session_id)
        if entry is None:
            return None
        expires_at, data = entry
        if expires_at <= time.time():
            _fallback_sessions.pop(session_id, None)
            return None
        return data


def _get_session(session_id: str) -> Optional[dict]:
    """Retrieve a session, preferring Valkey."""
    if _valkey_client is not None:
        try:
            raw = _valkey_client.get(_session_key(session_id))
            if raw:
                return json.loads(raw)
        except Exception as e:
            _logger.warning("Failed to read session from Valkey: %s", e)
    return _fallback_get(session_id)


def _delete_session(session_id: str) -> None:
    """Delete a session from both stores."""
    if _valkey_client is not None:
        try:
            _valkey_client.delete(_session_key(session_id))
        except Exception as e:
            _logger.warning("Failed to delete session from Valkey: %s", e)
    with _fallback_lock:
        _fallback_sessions.pop(session_id, None)


# -----------------------------------------------------------------------------
# Login throttling (per client + username, in-process)
#
# There was no limit at all, so the proxy was an unthrottled password-guessing
# oracle for every Odoo account.  Failures are counted in a sliding window;
# once the limit is reached further attempts get 429 until the window passes.
# Per-process: with several proxy replicas the effective limit is N x higher.
# Behind Traefik every client shares the proxy's address unless
# TRUSTED_PROXY_HOPS is set, in which case the key degrades to per-username.
# -----------------------------------------------------------------------------
LOGIN_MAX_FAILURES = int(os.getenv("LOGIN_MAX_FAILURES", "5"))
LOGIN_WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "300"))
_MAX_THROTTLE_KEYS = 50000


class LoginThrottle:
    def __init__(
        self,
        max_failures=LOGIN_MAX_FAILURES,
        window=LOGIN_WINDOW_SECONDS,
        clock=time.monotonic,
    ):
        self.max_failures, self.window, self._clock = max_failures, window, clock
        self._failures: "OrderedDict[str, deque]" = OrderedDict()
        self._lock = threading.Lock()

    def _prune(self, key, now):
        q = self._failures.get(key)
        while q and now - q[0] > self.window:
            q.popleft()
        if q is not None and not q:
            self._failures.pop(key, None)
            return None
        return q

    def retry_after(self, key: str) -> int:
        """Seconds until another attempt is allowed (0 = allowed now)."""
        with self._lock:
            now = self._clock()
            q = self._prune(key, now)
            if q and len(q) >= self.max_failures:
                return max(1, int(self.window - (now - q[0])) + 1)
            return 0

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            self._prune(key, now)
            self._failures.setdefault(key, deque()).append(now)
            self._failures.move_to_end(key)
            while len(self._failures) > _MAX_THROTTLE_KEYS:
                self._failures.popitem(last=False)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


_login_throttle = LoginThrottle()


def _client_ip(http_request: Request) -> str:
    hops = int(os.getenv("TRUSTED_PROXY_HOPS", "0") or 0)
    if hops > 0:
        parts = [
            p.strip()
            for p in http_request.headers.get("x-forwarded-for", "").split(",")
            if p.strip()
        ]
        if len(parts) >= hops:
            return parts[-hops]
    return http_request.client.host if http_request.client else "unknown"


# -----------------------------------------------------------------------------
# Endpoints
# -----------------------------------------------------------------------------


@router.post("/login", response_model=LoginResponse)
async def login(request: LoginRequest, http_request: Request):
    """
    Authenticate a user against Odoo.

    Calls Odoo's common.login (JSON-RPC) and, on success, creates a
    session record persisted in Valkey.
    """
    if not ODOO_URL:
        raise HTTPException(status_code=503, detail="Odoo not configured")

    throttle_key = f"{_client_ip(http_request)}|{request.username.strip().lower()}"
    wait = _login_throttle.retry_after(throttle_key)
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts",
            headers={"Retry-After": str(wait)},
        )

    try:
        auth_payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": "common",
                "method": "login",
                "args": [ODOO_DB, request.username, request.password],
            },
            "id": 1,
        }

        # requests is blocking: run it in the threadpool, otherwise one slow Odoo
        # call (10 s timeout) freezes the whole proxy event loop.
        response = await run_in_threadpool(
            requests.post, f"{ODOO_URL}/jsonrpc", json=auth_payload, timeout=10
        )

        if response.status_code != 200:
            _logger.error(f"Odoo auth error: {response.status_code}")
            raise HTTPException(status_code=503, detail="Odoo service unavailable")

        result = response.json()
        if result.get("error"):
            _login_throttle.record_failure(throttle_key)
            _logger.warning(
                "Login failed for user %r", request.username
            )  # %r: no log forging
            raise HTTPException(status_code=401, detail="Invalid username or password")

        user_id = result.get("result")
        if not user_id:
            _login_throttle.record_failure(throttle_key)
            _logger.warning(
                "Login failed for user %r", request.username
            )  # bad credentials were never logged
            raise HTTPException(status_code=401, detail="Invalid username or password")
        _login_throttle.reset(throttle_key)

        # Create a session and persist it.
        session_id = str(uuid.uuid4())
        session_data = {
            "user_id": user_id,
            "username": request.username,
            "created_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        }
        _store_session(session_id, session_data)

        _logger.info(
            "User %r logged in successfully (ID: %s)", request.username, user_id
        )

        return LoginResponse(
            success=True,
            message="Login successful",
            session_id=session_id,
            user_id=user_id,
            username=request.username,
        )

    except requests.exceptions.ConnectionError:
        _logger.error("Connection error to Odoo")
        raise HTTPException(status_code=503, detail="Cannot connect to Odoo")
    except HTTPException:
        raise
    except Exception as e:
        _logger.error(f"Unexpected error during login: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/logout")
async def logout(request: Request):
    """
    Logout a user by deleting their session.

    The session_id is read from the X-Session-ID header. Missing or
    invalid session IDs are treated as a successful no-op.
    """
    session_id = request.headers.get("X-Session-ID")
    if session_id:
        _delete_session(session_id)
        _logger.info("Session %s deleted", session_id)
    return {"success": True, "message": "Logout successful"}


@router.get("/status")
async def status(request: Request):
    """
    Check whether the caller's session is valid.

    Reads the X-Session-ID header and looks up the session in Valkey
    (or the in-process fallback). Returns authenticated: False when the
    session is missing or expired.
    """
    session_id = request.headers.get("X-Session-ID")
    if not session_id:
        return {"authenticated": False, "message": "No session ID provided"}

    data = _get_session(session_id)
    if not data:
        return {"authenticated": False, "message": "Session expired or invalid"}

    return {
        "authenticated": True,
        "user_id": data.get("user_id"),
        "username": data.get("username"),
    }
