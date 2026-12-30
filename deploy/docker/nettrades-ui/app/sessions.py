# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/sessions.py
# PURPOSE:
#   Who is signed in. The browser has a cookie with a random number and nothing
#   else; the session itself is in Valkey, so any replica of this app can
#   answer, and signing out ends it everywhere.
#
#   A session holds the person's tokens from Keycloak. It is encrypted with a
#   key made from the cookie's number, and Valkey knows only a hash of that
#   number: what is in Valkey opens nothing without the person's cookie.
#
#   The access token lasts five minutes. Shortly before its end this app gets a
#   new one and asks the Coordinator again who the person is and which roles
#   they have. So a role that was taken away, or an account that was closed,
#   counts within five minutes. A refresh token works once, so requests at the
#   same time, on any replica, agree on who does it.
#
#   SessionMiddleware puts the person into request.session["user"] and the
#   access token into request.state.token.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import time
from http.cookies import CookieError, SimpleCookie
from typing import Awaitable, Callable, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

PREFIX = "nettrades:web:session:"
RENEW_BEFORE = 45  # seconds before the access token's end
LOCK_SECONDS = 30  # longer than a renewal can take
MAX_SECONDS = 12 * 3600  # however active: then the person signs in again


class Unavailable(Exception):
    """Valkey or Keycloak doesn't answer now. The session may still be good."""


class Ended(Exception):
    """The person has to sign in again."""


def place_of(number: str) -> str:
    """Where Valkey keeps a session. It opens nothing without the number."""
    return PREFIX + hashlib.sha256(b"place " + number.encode()).hexdigest()


def _cipher(number: str) -> AESGCM:
    return AESGCM(hashlib.sha256(b"key " + number.encode()).digest())


class Sessions:
    """valkey is an asyncio client; renew(session) gives the session with new
    tokens and roles, or raises Ended or Unavailable."""

    def __init__(self, valkey, renew: Callable[[dict], Awaitable[dict]]):
        self._valkey, self._renew = valkey, renew

    async def _ask(self, command: Awaitable):
        try:
            async with asyncio.timeout(5):
                return await command
        except Exception as e:
            logger.error("Valkey: %s", type(e).__name__)
            raise Unavailable("sign-in is not available right now") from None

    async def _save(self, number: str, session: dict) -> None:
        left = int(min(session["ends"], session["refresh_ends"]) - time.time())
        if left <= 0:
            raise Ended
        nonce = os.urandom(12)
        sealed = _cipher(number).encrypt(nonce, json.dumps(session).encode(), None)
        await self._ask(self._valkey.set(place_of(number), nonce + sealed, ex=left))

    async def begin(self, session: dict) -> str:
        """Keep a new session; returns the number for the cookie."""
        number = secrets.token_urlsafe(32)
        await self._save(number, {**session, "ends": time.time() + MAX_SECONDS})
        return number

    async def _load(self, number: str) -> dict:
        raw = await self._ask(self._valkey.get(place_of(number)))
        if not raw:
            raise Ended
        try:
            return json.loads(_cipher(number).decrypt(raw[:12], raw[12:], None))
        except (InvalidTag, ValueError):
            raise Ended from None

    async def get(self, number: str, *, renew: bool = True) -> dict:
        """The session, with an access token that still lasts a while. Without
        renew, only while the token that is there lasts, else Ended: for what a
        page asks by itself, which must not keep somebody signed in."""
        session = await self._load(number)
        if not renew:
            if session["access_ends"] <= time.time() + 5:
                raise Ended
            return session
        if session["access_ends"] - time.time() > RENEW_BEFORE:
            return session
        lock = place_of(number) + ":renewing"
        mine = secrets.token_hex(8)
        for _ in range(LOCK_SECONDS * 5):
            if await self._ask(self._valkey.set(lock, mine, nx=True, ex=LOCK_SECONDS)):
                break
            await asyncio.sleep(0.2)
            session = await self._load(number)
            if session["access_ends"] - time.time() > RENEW_BEFORE:
                return session
        else:
            raise Unavailable("sign-in is not available right now")
        # Not given up when the browser goes away: the old refresh token is
        # used by then, so the new one has to be kept.
        return await asyncio.shield(self._my_turn(number, lock, mine))

    async def _my_turn(self, number: str, lock: str, mine: str) -> dict:
        try:
            # Another request may have done it just before.
            session = await self._load(number)
            if session["access_ends"] - time.time() > RENEW_BEFORE:
                return session
            return await self._renewed(number, session)
        finally:
            if await self._ask(self._valkey.get(lock)) == mine.encode():
                await self._ask(self._valkey.delete(lock))

    async def _renewed(self, number: str, session: dict) -> dict:
        try:
            fresh = await self._renew(session)
        except Ended:
            await self._ask(self._valkey.delete(place_of(number)))
            raise
        except Unavailable:
            if session["access_ends"] > time.time() + 5:
                return session
            raise
        await self._save(number, fresh)
        return fresh

    async def end(self, number: str) -> Optional[dict]:
        """End a session; returns what it was, if it still was."""
        try:
            session = await self._load(number)
        except Ended:
            return None
        await self._ask(self._valkey.delete(place_of(number)))
        return session

    async def replace(self, place: str, session: dict) -> str:
        """Keep a new session and end the one that is at place: after signing
        in again. Returns the number for the cookie."""
        number = await self.begin(session)
        await self._ask(self._valkey.delete(place))
        return number


class MemoryValkey:
    """The three commands that Sessions uses, for tests and for running the
    app without Valkey on a developer's computer."""

    def __init__(self):
        self.kept: dict[str, tuple[float, bytes]] = {}

    async def set(self, name, value, *, nx=False, ex=None):
        if nx and await self.get(name) is not None:
            return None
        value = value.encode() if isinstance(value, str) else value
        self.kept[name] = (time.time() + ex, value)
        return True

    async def get(self, name):
        until, value = self.kept.get(name, (0, None))
        return value if time.time() < until else None

    async def delete(self, name):
        return int(self.kept.pop(name, None) is not None)


# -----------------------------------------------------------------------------
# The cookie
# -----------------------------------------------------------------------------
def cookie_name(secure: bool) -> str:
    """__Host-: the browser takes it only from this very host over https."""
    return "__Host-nettrades" if secure else "nettrades_session"


def _number(scope, name: str) -> str:
    for key, value in scope["headers"]:
        if key == b"cookie":
            try:
                found = SimpleCookie(value.decode("latin-1")).get(name)
            except CookieError:
                return ""
            if found and 40 <= len(found.value) <= 60:
                return found.value
    return ""


def _from_another_site(scope) -> bool:
    """A change that a page of another website, or of another name of this
    one, started. Browsers say so in Sec-Fetch-Site."""
    if scope["method"] in ("GET", "HEAD", "OPTIONS"):
        return False
    said = dict(scope["headers"]).get(b"sec-fetch-site", b"none")
    return said not in (b"same-origin", b"none")


# What a page asks while nobody uses it (static/bell.js).
UNATTENDED = ("/ui/notifications/unread", b"idle=true")


class SessionMiddleware:
    """Finds the session of each request, except for the pages' own files."""

    def __init__(self, app, sessions: Callable[[], Sessions], cookie: str):
        self.app, self._sessions, self._cookie = app, sessions, cookie

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if _from_another_site(scope):
            refused = JSONResponse({"detail": "Not from this page"}, status_code=403)
            await refused(scope, receive, send)
            return
        scope["session"] = {}
        state = scope.setdefault("state", {})
        state["token"] = state["session_number"] = ""
        number = _number(scope, self._cookie)
        if number and not scope["path"].startswith(("/static/", "/ui/health")):
            try:
                alone = (scope["path"], scope.get("query_string")) == UNATTENDED
                session = await self._sessions().get(number, renew=not alone)
                scope["session"] = {"user": session["user"]}
                state["token"] = session["access_token"]
                state["session_number"] = number
            except Ended:
                pass
            except Unavailable as e:
                away = JSONResponse({"detail": str(e)}, status_code=503)
                await away(scope, receive, send)
                return
        await self.app(scope, receive, send)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
