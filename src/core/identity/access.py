"""Who is calling, and may they? FastAPI dependency for routes (#261).

    caller: Caller = Depends(require_principal("admin"))

A route that declares require_principal accepts either:

  - the service key (X-API-Key, or a Bearer value that is not a JWT), for
    service-to-service calls until ADR-044's service identities replace it;
  - a Keycloak access token (Bearer JWT). It is checked offline
    (identity.tokens), mapped to a principal (identity.principals), and the
    principal must hold one of the route's tenant roles. owner holds every
    role. No roles listed means any signed-in principal.

Answers: 401 for a missing or bad credential, an unknown identity that may
not sign in yet, or a disabled principal; 403 for a principal without the
role, or an identity that was never invited; 503 while the database is not
open.

The most sensitive steps (accounts, secrets, keys, NODE enrolment) also need
a person who signed in a short time ago (#571, ADR-034 decision 8):

    caller: Caller = Depends(require_principal("admin", recent=True))

Keycloak says in the token when that was (auth_time). It is compared with the
setting signin.recent_minutes, without a call to Keycloak. When it is too long
ago the answer is the 401 of RFC 9470, "insufficient_user_authentication", so
a screen can tell it from a sign-in that has ended: it asks the person to
confirm who they are, and sends the same request again. The service key has
no such time. It keeps working, for recovery and for programs.

ServiceKeyAuthMiddleware lets a JWT through only to routes that declare this
dependency (accepts_signin), so a token never reaches any other route.

A screen that uses the service key, such as the admin console, says for
whom it works: X-NETTRADES-On-Behalf-Of holds the person's name (UTF-8,
percent-encoded). Change records then say "service:<name>". Only the service
key may name somebody; a person who is signed in is named by their token (403).

Application keys (#179): public routes declare require_access(scope)
instead. It accepts an application key ("ntk_c_...", application_keys)
that holds the scope, or the service key. An application key never works
on an administration route: require_principal answers 403 to one, and the
middleware lets one through only to routes that declare require_access
(accepts_application_key).

  401  missing, unknown, revoked or expired key; its owner disabled or no
       longer a member of its workspace
  403  the key lacks the route's scope, or the request names another
       workspace (X-NETTRADES-Workspace) than the key's
  429  over the key's quota per minute or per day, with Retry-After

A few public routes also take the access token of a person who is signed in:
require_access(scope, people=True), for the chat of the web interface. The
request then runs in one workspace of that person: the one it names in
X-NETTRADES-Workspace, else their only one, else the organisation's default
one. 403 when they are no member of it, 400 when it has to be named.

The MCP server (routes/mcp.py) takes tokens with an audience of its own
(verifier_of). A program that a person signed in to for MCP can't use its token
anywhere else, and the token of the web interface or the Launcher isn't taken
there.

Sign-in events: the first request of each Keycloak session (sid) is
recorded as signed_in, or first_signin when an invitation was used.
Refusals are recorded too, at most REFUSALS_PER_MINUTE per minute so bad
tokens cannot fill the table; the rest are counted in the service log.
"""

from __future__ import annotations

import logging
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from typing import Optional
from urllib.parse import unquote_to_bytes

import fastapi.routing
from fastapi import HTTPException, Request

import application_keys
import settings
import tenancy
from identity import joining, leavers, principals
from identity.tokens import TokenError, looks_like_jwt
from middleware.auth import (
    auth_bypassed,
    challenge,
    extract_presented_key,
    key_is_weak,
    key_matches,
)

_logger = logging.getLogger(__name__)

REFUSALS_PER_MINUTE = 60
_SESSIONS_REMEMBERED = 10_000


@dataclass(frozen=True)
class Caller:
    """kind is "principal", "application_key", "service" (the service key)
    or "development" (the explicit local-development opt-out).

    For an application key, principal_id is the key's owner, workspace_id
    the one workspace it works in, and scopes what it may do. on_behalf_of
    is the name of the person a service works for, if it gave one."""

    kind: str
    principal_id: Optional[str] = None
    roles: tuple = ()
    workspace_id: Optional[str] = None
    key_id: Optional[str] = None
    scopes: tuple = ()
    administers: tuple = ()  # the workspaces a person is the administrator of
    on_behalf_of: str = ""

    @property
    def changed_by(self) -> str:
        """The value change records name as who made the change
        (tenancy.names_of turns it into a name for a screen)."""
        if self.on_behalf_of:
            return f"{self.kind}:{self.on_behalf_of}"
        return self.principal_id or self.kind


class _Recorder:
    """Remembers which sessions were recorded, and limits refusal rows."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._sessions: OrderedDict = OrderedDict()
        self._window = 0.0
        self._refusals = 0
        self._dropped = 0

    def new_session(self, key) -> bool:
        if key in self._sessions:
            self._sessions.move_to_end(key)
            return False
        self._sessions[key] = True
        if len(self._sessions) > _SESSIONS_REMEMBERED:
            self._sessions.popitem(last=False)
        return True

    def may_record_refusal(self) -> bool:
        now = self._clock()
        if now - self._window >= 60:
            if self._dropped:
                _logger.warning(
                    "%d sign-in refusals not recorded in the last minute", self._dropped
                )
            self._window, self._refusals, self._dropped = now, 0, 0
        if self._refusals >= REFUSALS_PER_MINUTE:
            self._dropped += 1
            return False
        self._refusals += 1
        return True


_recorder = _Recorder()


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


async def _record(pool, request: Request, outcome: str, **kw) -> None:
    """Write a sign-in event. A failure is logged and does not fail the
    request: Keycloak keeps its own record of sign-ins."""
    try:
        await principals.record_signin(
            pool, outcome, client_ip=_client_ip(request), **kw
        )
    except Exception as e:
        _logger.error("sign-in event not recorded: %s", type(e).__name__)


def has_role(held, needed) -> bool:
    if not needed:
        return True
    return "owner" in held or bool(set(held) & set(needed))


def _unauthorized(request: Request, detail: str) -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": challenge(request.scope.get("path", ""))},
    )


def _header(request: Request, name: str) -> Optional[str]:
    for raw_name, raw_value in request.scope.get("headers", []):
        if raw_name.decode("latin-1").lower() == name:
            return raw_value.decode("latin-1").strip()
    return None


RECENT = "signin.recent_minutes"


async def require_recent_sign_in(request: Request, pool) -> None:
    """Refuses a person who signed in too long ago. For a route that needs it
    only sometimes; others declare recent=True. A token without the time counts
    as too long ago."""
    caller = getattr(request.state, "caller", None)
    if caller is None or caller.kind != "principal":
        return
    try:
        minutes = await settings.value(pool, RECENT)
    except Exception as e:
        _logger.error("the setting %s can't be read: %s", RECENT, type(e).__name__)
        raise HTTPException(
            status_code=503, detail="the settings can't be read"
        ) from None
    at = getattr(request.state, "signed_in_at", None)
    known = isinstance(at, (int, float)) and not isinstance(at, bool)
    if known and time.time() - at <= minutes * 60:
        return
    raise _sign_in_again(
        "Confirm that it's you: this step needs a sign-in of the last"
        f" {minutes} minutes",
        minutes,
    )


def _sign_in_again(detail: str, minutes: int) -> HTTPException:
    """The 401 of RFC 9470, which the web pages and the Launcher understand."""
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={
            "WWW-Authenticate": 'Bearer error="insufficient_user_authentication",'
            ' error_description="A more recent sign-in is needed",'
            f' max_age="{minutes * 60}"'
        },
    )


ON_BEHALF_OF_HEADER = "x-nettrades-on-behalf-of"
_NAME_MAX = 120


def _on_behalf_of(request: Request) -> str:
    """The name of the person a service works for, or ""."""
    value = _header(request, ON_BEHALF_OF_HEADER)
    if value is None:
        return ""
    try:
        name = unquote_to_bytes(value).decode("utf-8").strip()
    except UnicodeDecodeError:
        name = ""
    if not name or len(name) > _NAME_MAX or not name.isprintable():
        raise HTTPException(
            status_code=400,
            detail="X-NETTRADES-On-Behalf-Of must be a name of at most"
            f" {_NAME_MAX} characters, as percent-encoded UTF-8",
        )
    return name


async def _token_of(request: Request, presented: str, verifier_of: str):
    """(pool, issuer, claims) of an access token that is good, or 401; 503 when
    the database isn't open."""
    verifier = getattr(request.app.state, verifier_of, None)
    if verifier is None:
        raise _unauthorized(request, "sign-in is not configured")
    pools = getattr(request.app.state, "db", None)
    pool = pools.infra if pools is not None else None
    if pool is None:
        raise HTTPException(
            status_code=503, detail="nettrades_infra is not available yet"
        )
    try:
        return pool, verifier.issuer, await verifier.verify(presented)
    except TokenError as e:
        _logger.info("access token refused: %s", e)
        if _recorder.may_record_refusal():
            await _record(pool, request, "refused", reason="invalid_token")
        raise _unauthorized(request, "Unauthorized") from None


async def join(request: Request, link: str) -> bool:
    """Use a personal invitation link for the person whose token this request
    has (principals.join). 403 when the link doesn't work."""
    presented = extract_presented_key(request.scope.get("headers", []))
    if not presented or not looks_like_jwt(presented):
        raise _unauthorized(request, "Unauthorized")
    pool, issuer, claims = await _token_of(request, presented, "token_verifier")
    try:
        return await principals.join(pool, issuer, claims, link)
    except principals.Refused as r:
        _logger.warning("a link was refused for subject %s", claims.get("sub"))
        if _recorder.may_record_refusal():
            await _record(pool, request, "refused", reason=r.reason)
        if r.status == 401:
            raise _unauthorized(request, "Unauthorized") from None
        raise HTTPException(
            status_code=403, detail="this link does not work any more"
        ) from None


async def signed_in_somewhere(request: Request) -> None:
    """Dependency of the one route for people who aren't known here yet: lets an
    access token through to it. The route checks the token itself, with join()."""


signed_in_somewhere.accepts_signin = True


def require_principal(
    *roles: str, recent: bool = False, verifier_of: str = "token_verifier"
):
    """A dependency that returns the Caller, or answers 401/403. recent: a
    person must have signed in a short time ago. verifier_of: which of the
    app's verifiers checks the token, for a route with an audience of its own."""
    unknown = set(roles) - set(tenancy.TENANT_ROLES)
    if unknown:
        raise ValueError(f"unknown tenant roles: {sorted(unknown)}")

    async def dependency(request: Request) -> Caller:
        if auth_bypassed():
            return Caller("development", on_behalf_of=_on_behalf_of(request))
        presented = extract_presented_key(request.scope.get("headers", []))
        if not presented:
            raise _unauthorized(request, "Unauthorized")
        if application_keys.looks_like_key(presented):
            # Administration is never done with an application key, valid
            # or not (ADR-044): sign in, or use a service identity.
            raise HTTPException(
                status_code=403,
                detail="application keys cannot be used for administration",
            )
        if not looks_like_jwt(presented):
            expected = os.environ.get("LANGGRAPH_API_KEY", "")
            if key_is_weak(expected) or not key_matches(presented, expected):
                raise _unauthorized(request, "Unauthorized")
            return Caller("service", on_behalf_of=_on_behalf_of(request))

        if _header(request, ON_BEHALF_OF_HEADER) is not None:
            raise HTTPException(
                status_code=403,
                detail="X-NETTRADES-On-Behalf-Of is for services with the service key",
            )
        pool, issuer, claims = await _token_of(request, presented, verifier_of)

        try:
            p, first = await joining.principal_for_claims(pool, issuer, claims)
        except principals.Refused as r:
            # The subject is Keycloak's ID; it goes to the log, not the table.
            _logger.warning(
                "sign-in refused (%s) for subject %s", r.reason, claims.get("sub")
            )
            if _recorder.may_record_refusal():
                await _record(pool, request, "refused", reason=r.reason)
            if r.status == 401:
                raise _unauthorized(request, "Unauthorized") from None
            detail = (
                "Your request to join waits for an administrator"
                if isinstance(r, joining.Waits)
                else "not invited"
            )
            raise HTTPException(status_code=403, detail=detail) from None

        try:
            await leavers.check(pool, issuer, claims, p["roles"])
        except leavers.SignInAgain as e:
            raise _sign_in_again(
                f"Sign in again: your organisation asks for it every {e.hours} hours",
                e.hours * 60,
            ) from None
        except leavers.ThroughTheProvider:
            if _recorder.may_record_refusal():
                await _record(
                    pool,
                    request,
                    "refused",
                    reason="own_sign_in",
                    principal_id=p["principal_id"],
                )
            raise HTTPException(
                status_code=403, detail="Use the sign-in of your organisation"
            ) from None

        session = (
            p["principal_id"],
            claims.get("sid") or claims.get("jti") or claims.get("iat"),
        )
        new_session = _recorder.new_session(session)
        if first or new_session:
            await _record(
                pool,
                request,
                "first_signin" if first else "signed_in",
                principal_id=p["principal_id"],
            )
        if not has_role(p["roles"], roles):
            raise HTTPException(status_code=403, detail="this needs another role")
        caller = Caller(
            "principal",
            p["principal_id"],
            tuple(p["roles"]),
            administers=tuple(w for w, r in p["workspaces"].items() if r == "admin"),
        )
        request.state.caller = caller
        request.state.workspaces = tuple(p["workspaces"])
        request.state.signed_in_at = claims.get("auth_time")
        if recent:
            await require_recent_sign_in(request, pool)
        return caller

    dependency.accepts_signin = True
    dependency.needs_recent_signin = recent
    dependency.roles = roles
    return dependency


WORKSPACE_HEADER = "x-nettrades-workspace"
# A website's own ID of the visitor who asks (application_keys.py).
VISITOR_HEADER = "x-nettrades-visitor"


async def persons_workspace(request: Request) -> str:
    """The workspace that a person's request runs in."""
    mine = request.state.workspaces
    named = _header(request, WORKSPACE_HEADER)
    if named or not mine:
        if named not in mine:
            raise HTTPException(status_code=403, detail="not a member of the workspace")
        return named
    if len(mine) == 1:
        return mine[0]
    tenant = await tenancy.get_tenant(request.app.state.db.infra)
    if tenant and tenant["default_workspace_id"] in mine:
        return tenant["default_workspace_id"]
    raise HTTPException(
        status_code=400,
        detail="name one of your workspaces in the header X-NETTRADES-Workspace",
    )


def require_access(
    scope: str, *, people: bool = False, verifier_of: str = "token_verifier"
):
    """A dependency for public routes: an application key with ``scope``,
    or the service key; with ``people`` also somebody who is signed in.
    Returns the Caller, also kept on request.state."""
    if scope not in application_keys.SCOPES:
        raise ValueError(f"unknown scope {scope!r}")
    signed_in = require_principal(verifier_of=verifier_of)

    async def dependency(request: Request) -> Caller:
        if auth_bypassed():
            caller = Caller("development")
            request.state.caller = caller
            return caller
        presented = extract_presented_key(request.scope.get("headers", []))
        if not presented:
            raise _unauthorized(request, "Unauthorized")
        if people and looks_like_jwt(presented):
            caller = replace(
                await signed_in(request), workspace_id=await persons_workspace(request)
            )
            request.state.caller = caller
            return caller
        if not application_keys.looks_like_key(presented):
            expected = os.environ.get("LANGGRAPH_API_KEY", "")
            if key_is_weak(expected) or not key_matches(presented, expected):
                raise _unauthorized(request, "Unauthorized")
            caller = Caller("service")
            request.state.caller = caller
            return caller

        pools = getattr(request.app.state, "db", None)
        pool = pools.infra if pools is not None else None
        if pool is None:
            raise HTTPException(
                status_code=503, detail="nettrades_infra is not available yet"
            )
        try:
            k = await application_keys.authenticate(
                pool, presented, scope, _header(request, VISITOR_HEADER)
            )
        except application_keys.Invalid as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        except application_keys.Refused as r:
            if r.status == 401:
                raise _unauthorized(request, "Unauthorized") from None
            raise HTTPException(status_code=r.status, detail=str(r)) from None
        except application_keys.OverQuota as q:
            raise HTTPException(
                status_code=429,
                detail=str(q),
                headers={"Retry-After": str(q.retry_after)},
            ) from None
        named = _header(request, WORKSPACE_HEADER)
        if named and named != k.workspace_id:
            raise HTTPException(
                status_code=403, detail="this key belongs to another workspace"
            )
        caller = Caller(
            "application_key",
            k.principal_id,
            (),
            workspace_id=k.workspace_id,
            key_id=k.key_id,
            scopes=k.scopes,
        )
        request.state.caller = caller
        return caller

    dependency.accepts_application_key = True
    dependency.accepts_signin = people
    dependency.scope = scope
    return dependency


def every_route(routes) -> list:
    """All routes of an app with their full paths, also those of routers that
    were added with include_router. Newer FastAPI versions keep such a router
    as one entry of `app.routes`; iter_route_contexts opens it."""
    opened = getattr(fastapi.routing, "iter_route_contexts", None)
    return list(opened(routes)) if opened else list(routes)


def _declares(route, attribute: str) -> bool:
    for d in getattr(route, "dependencies", None) or ():
        if getattr(d.dependency, attribute, False):
            return True
    dependant = getattr(route, "dependant", None)
    stack = list(dependant.dependencies) if dependant is not None else []
    while stack:
        dep = stack.pop()
        if getattr(dep.call, attribute, False):
            return True
        stack.extend(dep.dependencies)
    return False


def accepts_signin(route) -> bool:
    """True when the route declares a require_principal dependency."""
    return _declares(route, "accepts_signin")


def needs_recent_signin(route) -> bool:
    """True when the route declares require_principal(..., recent=True)."""
    return _declares(route, "needs_recent_signin")


def accepts_application_key(route) -> bool:
    """True when the route declares a require_access dependency."""
    return _declares(route, "accepts_application_key")
