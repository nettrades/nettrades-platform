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

ServiceKeyAuthMiddleware lets a JWT through only to routes that declare this
dependency (accepts_signin), so a token never reaches any other route.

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
from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, Request

import tenancy
from identity import principals
from identity.tokens import TokenError, looks_like_jwt
from middleware.auth import (
    auth_bypassed,
    extract_presented_key,
    key_is_weak,
    key_matches,
)

_logger = logging.getLogger(__name__)

REFUSALS_PER_MINUTE = 60
_SESSIONS_REMEMBERED = 10_000


@dataclass(frozen=True)
class Caller:
    """kind is "principal", "service" (the service key) or "development"
    (the explicit local-development opt-out)."""

    kind: str
    principal_id: Optional[str] = None
    roles: tuple = ()

    @property
    def changed_by(self) -> str:
        """The value change records name as who made the change."""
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


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


def require_principal(*roles: str):
    """A dependency that returns the Caller, or answers 401/403."""
    unknown = set(roles) - set(tenancy.TENANT_ROLES)
    if unknown:
        raise ValueError(f"unknown tenant roles: {sorted(unknown)}")

    async def dependency(request: Request) -> Caller:
        if auth_bypassed():
            return Caller("development")
        presented = extract_presented_key(request.scope.get("headers", []))
        if not presented:
            raise _unauthorized("Unauthorized")
        if not looks_like_jwt(presented):
            expected = os.environ.get("LANGGRAPH_API_KEY", "")
            if key_is_weak(expected) or not key_matches(presented, expected):
                raise _unauthorized("Unauthorized")
            return Caller("service")

        verifier = getattr(request.app.state, "token_verifier", None)
        if verifier is None:
            raise _unauthorized("sign-in is not configured")
        pools = getattr(request.app.state, "db", None)
        pool = pools.infra if pools is not None else None
        if pool is None:
            raise HTTPException(
                status_code=503, detail="nettrades_infra is not available yet"
            )

        try:
            claims = await verifier.verify(presented)
        except TokenError as e:
            _logger.info("access token refused: %s", e)
            if _recorder.may_record_refusal():
                await _record(pool, request, "refused", reason="invalid_token")
            raise _unauthorized("Unauthorized") from None

        try:
            p, first = await principals.principal_for_claims(
                pool, verifier.issuer, claims
            )
        except principals.Refused as r:
            # The subject is Keycloak's ID; it goes to the log, not the table.
            _logger.warning(
                "sign-in refused (%s) for subject %s", r.reason, claims.get("sub")
            )
            if _recorder.may_record_refusal():
                await _record(pool, request, "refused", reason=r.reason)
            if r.status == 401:
                raise _unauthorized("Unauthorized") from None
            raise HTTPException(status_code=403, detail="not invited") from None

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
        caller = Caller("principal", p["principal_id"], tuple(p["roles"]))
        request.state.caller = caller
        return caller

    dependency.accepts_signin = True
    dependency.roles = roles
    return dependency


def accepts_signin(route) -> bool:
    """True when the route declares a require_principal dependency."""
    for d in getattr(route, "dependencies", None) or ():
        if getattr(d.dependency, "accepts_signin", False):
            return True
    dependant = getattr(route, "dependant", None)
    stack = list(dependant.dependencies) if dependant is not None else []
    while stack:
        dep = stack.pop()
        if getattr(dep.call, "accepts_signin", False):
            return True
        stack.extend(dep.dependencies)
    return False
