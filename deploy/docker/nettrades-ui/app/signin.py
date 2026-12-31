# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/signin.py
# PURPOSE:
#   Signing in and out through the Coordinator's Keycloak (ADR-034, #272):
#   OpenID Connect's authorisation code flow with PKCE. This app never sees a
#   password.
#
#     /auth/login       to Keycloak
#     /auth/again       the same for somebody who is signed in: they confirm
#                       that it's them, before a step that needs a recent
#                       sign-in (#571). In a window of its own
#     /auth/invited     the page of a personal invitation link (#638)
#     /auth/callback    back with a code, which this app exchanges for tokens
#     /auth/logout      ends the session here and in Keycloak
#     /auth/signed-out  the page afterwards
#
#   Who the person is and what they may do comes from the Coordinator
#   (GET /identity/me), which checks the token's signature, uses an invitation
#   at the first sign-in and knows the roles. Keycloak's own roles don't count.
#
#   While the person is at Keycloak, a cookie of its own (signed, ten minutes,
#   only sent to /auth) remembers which sign-in this browser began. A code that
#   comes back to another browser is refused.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
import base64
import hashlib
import json
import logging
import secrets
import time
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, Field

from .sessions import Ended, Sessions, Unavailable, b64url, place_of

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth")
templates = Jinja2Templates(
    directory=Path(__file__).resolve().parent.parent / "templates"
)

CLIENT_ID = "nettrades-ui"
FLOW_COOKIE = "nettrades_signin"
FLOW_SECONDS = 600
ADMIN_ROLES = frozenset({"owner", "admin"})
CONSOLE_ROLES = ADMIN_ROLES | {"operator", "auditor"}
PEOPLE_ROLES = ADMIN_ROLES | {"auditor"}  # who sees the list of people


def safe_next(value: Optional[str], other: str = "/chat") -> str:
    """value if it is a path on this site, else other.

    Refuses absolute and protocol-relative addresses, and anything with a
    backslash or a control character: browsers read /\\example.com as
    //example.com and drop tabs and newlines."""
    if (
        not value
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value)
    ):
        return other
    parts = urlsplit(value)
    return other if parts.scheme or parts.netloc else value


# How the Coordinator begins its answer then (src/core/identity/access.py).
OWN_SIGN_IN = "Use the sign-in of your organisation"
WAITS = "Your request to join waits"


class OtherWay(Exception):
    """This person signs in with the organisation's own sign-in, not with a
    password here."""


class Waits(Exception):
    """They have asked to join, and an administrator decides."""


class LinkGone(Exception):
    """An invitation link that was used, withdrawn or replaced, or has ended."""


class SignIn:
    """The addresses and the secret, from the environment."""

    def __init__(self, env, secret: str, *, transport=None):
        self.web = env.get("NETTRADES_WEB_URL", "").rstrip("/")
        self.issuer = env.get("NETTRADES_OIDC_ISSUER", "").rstrip("/")
        # This app reaches Keycloak on the internal network.
        self.inside = env.get("NETTRADES_OIDC_INTERNAL_URL", "").rstrip("/")
        self.coordinator = env.get("LANGGRAPH_URL", "http://langgraph-server:8000")
        self._secret_file = env.get("NETTRADES_UI_CLIENT_SECRET_FILE", "")
        self._transport = transport
        self.flow = URLSafeTimedSerializer(secret, salt="nettrades sign-in")

    @property
    def ready(self) -> bool:
        return bool(self.web and self.issuer and self._client_secret())

    def _client_secret(self) -> str:
        """Read each time: scripts/init-keycloak.sh can write a new one."""
        try:
            return Path(self._secret_file).read_text().strip()
        except OSError:
            return ""

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=10, transport=self._transport)

    async def _tokens(self, **grant) -> dict:
        """Ask Keycloak for tokens. Ended when it refuses the grant."""
        address = f"{self.inside or self.issuer}/protocol/openid-connect/token"
        form = {**grant, "client_id": CLIENT_ID, "client_secret": self._client_secret()}
        try:
            async with self._client() as c:
                r = await c.post(address, data=form)
            if r.status_code == 200:
                return r.json()
            said = r.json().get("error", "") if r.status_code < 500 else ""
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            logger.error("Keycloak can't be asked: %s", type(e).__name__)
            raise Unavailable("sign-in is not available right now") from None
        if said == "invalid_grant":
            raise Ended
        logger.error("Keycloak answered HTTP %s %.40s", r.status_code, said)
        raise Unavailable("sign-in is not available right now")

    async def _person(self, token: str) -> dict:
        """Who this is, from the Coordinator. Ended when it knows nobody."""
        try:
            async with self._client() as c:
                r = await c.get(
                    f"{self.coordinator}/identity/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
            if r.status_code == 403 and OWN_SIGN_IN in r.text:
                raise OtherWay
            if r.status_code == 403 and WAITS in r.text:
                raise Waits
            if r.status_code in (401, 403):
                raise Ended
            r.raise_for_status()
            p = r.json()
            roles = sorted(p["roles"])
        except (httpx.HTTPError, ValueError, KeyError) as e:
            logger.error("The Coordinator can't say who this is: %s", type(e).__name__)
            raise Unavailable("sign-in is not available right now") from None
        return {
            "id": p["principal_id"],
            "name": p.get("display_name") or p["principal_id"],
            "roles": roles,
            "is_admin": bool(ADMIN_ROLES & set(roles)),
        }

    async def _join(self, token: str, link: str) -> None:
        """Use a personal invitation link for who just signed in (#638)."""
        try:
            async with self._client() as c:
                r = await c.post(
                    f"{self.coordinator}/identity/invitations/accept",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"link": link},
                )
            if r.status_code in (403, 422):
                raise LinkGone
            r.raise_for_status()
        except httpx.HTTPError as e:
            logger.error("An invitation can't be used: %s", type(e).__name__)
            raise Unavailable("sign-in is not available right now") from None

    async def session(self, tokens: dict) -> dict:
        now = time.time()
        return {
            "user": await self._person(tokens["access_token"]),
            "access_token": tokens["access_token"],
            "access_ends": now + tokens["expires_in"],
            "refresh_token": tokens["refresh_token"],
            "refresh_ends": now + tokens["refresh_expires_in"],
            "id_token": tokens.get("id_token", ""),
        }

    async def renew(self, session: dict) -> dict:
        tokens = await self._tokens(
            grant_type="refresh_token", refresh_token=session["refresh_token"]
        )
        fresh = await self.session(tokens)
        return {
            **session,
            **fresh,
            "id_token": fresh["id_token"] or session["id_token"],
        }

    # -- the browser's way ------------------------------------------------------
    def begin(
        self,
        next_page: str,
        again: Optional[dict] = None,
        invitation: str = "",
        provider: str = "",
    ) -> tuple[str, str]:
        """(the address at Keycloak, what the flow cookie keeps). again: who has
        to come back ("id"), and where their session is now ("place"). Keycloak
        then asks for the password, and the second factor if there is one, also
        where the browser is signed in. invitation: the secret of a personal
        link, which is used as soon as Keycloak has said who it is. provider: go
        straight to this kind of the organisation's own sign-in."""
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = b64url(hashlib.sha256(verifier.encode()).digest())
        question = {
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": f"{self.web}/auth/callback",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        kept = {"state": state, "nonce": nonce, "verifier": verifier, "next": next_page}
        if again:
            question["prompt"] = "login"
            kept["again"] = again
        if provider:
            # Its name in Keycloak: src/core/identity/providers.py.
            question["kc_idp_hint"] = f"own-{provider}"
        if invitation:
            kept["invitation"] = invitation
        return (
            f"{self.issuer}/protocol/openid-connect/auth?{urlencode(question)}",
            self.flow.dumps(kept),
        )

    async def finish(self, code: str, kept: dict) -> dict:
        tokens = await self._tokens(
            grant_type="authorization_code",
            code=code,
            redirect_uri=f"{self.web}/auth/callback",
            code_verifier=kept["verifier"],
        )
        # Straight from Keycloak, so the signature isn't needed (OpenID Connect
        # Core 3.1.3.7, 6); the Coordinator checks the access token's. The
        # nonce ties the answer to this browser's question.
        try:
            middle = tokens["id_token"].split(".")[1]
            claims = json.loads(
                base64.urlsafe_b64decode(middle + "=" * (-len(middle) % 4))
            )
            aud = claims["aud"]
            good = (
                claims["iss"] == self.issuer
                and CLIENT_ID in ([aud] if isinstance(aud, str) else aud)
                and secrets.compare_digest(str(claims["nonce"]), kept["nonce"])
            )
        except (KeyError, IndexError, ValueError):
            good = False
        if not good:
            raise Ended
        if kept.get("invitation"):
            await self._join(tokens["access_token"], kept["invitation"])
        return await self.session(tokens)

    def goodbye(self, session: Optional[dict]) -> str:
        question = {
            "client_id": CLIENT_ID,
            "post_logout_redirect_uri": f"{self.web}/auth/signed-out",
        }
        if session and session["id_token"]:
            question["id_token_hint"] = session["id_token"]
        return f"{self.issuer}/protocol/openid-connect/logout?{urlencode(question)}"


# -----------------------------------------------------------------------------
# The pages
# -----------------------------------------------------------------------------
class Setup:
    """What main.py sets up for the routes."""

    signin: SignIn
    sessions: Sessions
    cookie: str
    secure: bool


setup = Setup()


def configure(
    env, session_secret: str, valkey, cookie: str, secure: bool, transport=None
):
    setup.signin = SignIn(env, session_secret, transport=transport)
    setup.sessions = Sessions(valkey, setup.signin.renew)
    setup.cookie, setup.secure = cookie, secure


def _page(request: Request, status: int, title: str, text: str, **more) -> Response:
    values = {"title": title, "text": text, "action": "/auth/login", "label": "Sign in"}
    return templates.TemplateResponse(
        request, "signin.html", {**values, **more}, status_code=status
    )


def _begin_again(request: Request, status: int, text: str, kept=None) -> Response:
    if kept and kept.get("invitation"):
        # Its secret is in the link only, and not in any address of ours.
        page = _page(
            request, status, "Sign-in did not finish",
            f"{text} Open the link of your invitation again.", action="",
        )  # fmt: skip
        page.delete_cookie(FLOW_COOKIE, path="/auth")
        return page
    action = "/auth/again" if kept and kept.get("again") else "/auth/login"
    page = _page(
        request, status, "Sign-in did not finish", text, label="Try again",
        action=action,
    )  # fmt: skip
    page.delete_cookie(FLOW_COOKIE, path="/auth")
    return page


@router.get("/login")
async def login(
    request: Request,
    next: str = "/chat",
    provider: Literal["", "entra", "google", "oidc"] = Query("", alias="with"),
):
    """with: one of the organisation's own sign-ins, which an administrator tries
    before it is on the sign-in page (src/core/identity/providers.py)."""
    s, next_page = setup.signin, safe_next(next)
    if request.session.get("user"):
        return RedirectResponse(next_page, status_code=303)
    if not s.ready:
        return _page(
            request, 503, "Sign-in is not set up yet",
            "Run scripts/init-keycloak.sh on the Coordinator.", label="Try again",
        )  # fmt: skip
    if request.url.netloc != urlsplit(s.web).netloc:
        # Such as localhost:3002. Cookies and Keycloak know the one address.
        more = {"with": provider} if provider else {}
        return RedirectResponse(
            f"{s.web}/auth/login?{urlencode({'next': next_page, **more})}",
            status_code=303,
        )
    return _to_keycloak(*s.begin(next_page, provider=provider))


@router.get("/again")
async def again(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/auth/login", status_code=303)
    place = place_of(request.state.session_number)
    return _to_keycloak(
        *setup.signin.begin("/chat", {"id": user["id"], "place": place})
    )


@router.get("/invited")
async def invited(request: Request):
    """The page that a personal invitation link opens. The secret is behind the
    # of the address, so no server on the way sees it; static/invited.js gives
    it to the route below when the person presses the button."""
    if not setup.signin.ready:
        return _page(
            request, 503, "Sign-in is not set up yet",
            "Ask the administrator who invited you.", action="",
        )  # fmt: skip
    page = _page(
        request, 200, "You are invited",
        "Sign in with the account that you use at work.", action="", invited=True,
    )  # fmt: skip
    page.headers["Cache-Control"] = "no-store"
    return page


class _Invited(BaseModel):
    link: str = Field(pattern=r"^nti_[A-Za-z0-9_-]{43}$")


@router.post("/invited")
async def begin_invited(req: _Invited, request: Request):
    """Where to sign in with the link. What it opens is asked afterwards."""
    s = setup.signin
    if not s.ready:
        return JSONResponse({"detail": "sign-in is not set up yet"}, status_code=503)
    address, kept = s.begin("/chat", invitation=req.link)
    return _keep(JSONResponse({"address": address}), kept)


def _to_keycloak(address: str, kept: str) -> Response:
    return _keep(RedirectResponse(address, status_code=303), kept)


def _keep(answer: Response, kept: str) -> Response:
    # Lax: the way back from Keycloak is a link from another site.
    answer.set_cookie(
        FLOW_COOKIE, kept, max_age=FLOW_SECONDS, path="/auth",
        secure=setup.secure, httponly=True, samesite="lax",
    )  # fmt: skip
    return answer


@router.get("/callback")
async def callback(request: Request, state: str = "", code: str = "", error: str = ""):
    s = setup.signin
    try:
        kept = s.flow.loads(request.cookies.get(FLOW_COOKIE, ""), max_age=FLOW_SECONDS)
    except BadSignature:
        kept = None
    if kept is None or not secrets.compare_digest(
        state.encode(), kept["state"].encode()
    ):
        return _begin_again(
            request, 400, "It took too long, or began in another window."
        )
    if error or not code:
        return _begin_again(request, 400, "Keycloak did not sign you in.", kept)
    try:
        session = await s.finish(code, kept)
        before = kept.get("again")
        if before and before["id"] != session["user"]["id"]:
            return _begin_again(
                request, 403,
                "That is another account. Sign in with the one that you use here.",
                kept,
            )  # fmt: skip
        if before:
            number = await setup.sessions.replace(before["place"], session)
        else:
            number = await setup.sessions.begin(session)
    except LinkGone:
        page = _page(
            request, 403, "This link does not work any more",
            "It works once and for a few days, and a newer one replaces it. Ask the"
            " administrator who invited you for a new one.",
            action="/auth/logout", label="Use another account",
        )  # fmt: skip
        page.delete_cookie(FLOW_COOKIE, path="/auth")
        return page
    except OtherWay:
        page = _page(
            request, 403, "Use the sign-in of your organisation",
            "Your account is joined with the one that you have at work. Choose the"
            " button of your organisation on the sign-in page.",
            action="/auth/logout", label="Go back",
        )  # fmt: skip
        page.delete_cookie(FLOW_COOKIE, path="/auth")
        return page
    except Waits:
        page = _page(
            request, 403, "An administrator lets you in",
            "Your sign-in worked, and the administrators know that you would like to"
            " join. Come back when they have approved it.",
            action="/auth/logout", label="Use another account",
        )  # fmt: skip
        page.delete_cookie(FLOW_COOKIE, path="/auth")
        return page
    except Ended:
        page = _page(
            request, 403, "You have no access yet",
            "Your account is not invited to this Coordinator. Ask an administrator"
            " for an invitation. If you have a link, open it again.",
            action="/auth/logout", label="Use another account",
        )  # fmt: skip
        page.delete_cookie(FLOW_COOKIE, path="/auth")
        return page
    except Unavailable as e:
        return _begin_again(
            request, 503, f"{e}. Please try again in a moment.".capitalize(), kept
        )
    logger.info("signed in%s: %s", " again" if before else "", session["user"]["id"])
    # A page that goes on by itself, not a redirect: a browser holds a Strict
    # cookie back while it follows redirects that another site began.
    if before:
        page = _page(
            request, 200, "Thank you", "You can close this window. The page where you"
            " were goes on by itself.", action="", again=True,
        )  # fmt: skip
    else:
        page = _page(
            request, 200, "You are signed in", "", action=kept["next"],
            label="Continue", go_on=True,
        )  # fmt: skip
    page.set_cookie(
        setup.cookie, number, path="/", secure=setup.secure, httponly=True,
        samesite="strict",
    )  # fmt: skip
    page.delete_cookie(FLOW_COOKIE, path="/auth")
    return page


@router.get("/logout")
async def logout(request: Request):
    number, session = request.state.session_number, None
    if number:
        session = await setup.sessions.end(number)
    s = setup.signin
    gone = RedirectResponse(
        s.goodbye(session) if s.ready else "/auth/signed-out", status_code=303
    )
    gone.delete_cookie(setup.cookie, path="/", secure=setup.secure, httponly=True)
    return gone


@router.get("/signed-out")
async def signed_out(request: Request):
    return _page(request, 200, "You are signed out", "", label="Sign in again")


__all__ = [
    "ADMIN_ROLES",
    "CONSOLE_ROLES",
    "PEOPLE_ROLES",
    "configure",
    "router",
    "safe_next",
    "setup",
]
