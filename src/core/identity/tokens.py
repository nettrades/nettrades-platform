"""Offline checks of Keycloak access tokens (#261, ADR-034 decision 5).

The API never asks Keycloak about each request. It fetches the realm's
signing keys (the JWKS document) once, keeps them in memory, and checks
every token against them:

  - the signature, with RS256 or ES256 only; alg=none, HMAC and any other
    algorithm are refused, so a public key can never be used as a secret;
  - iss must equal the configured issuer, aud must contain the audience;
  - exp and nbf, with a small leeway for clock drift; exp and sub are
    required;
  - typ must be "Bearer", so an ID token or refresh token is refused.

When a token names a key ID that is not cached (Keycloak rotated its
keys), the keys are fetched again, at most once per `min_refresh`
seconds, so a flood of tokens with made-up key IDs cannot turn into a
flood of requests to Keycloak. If the keys cannot be fetched the token is
refused: the check fails closed.

Configuration, read by TokenVerifier.from_env():
  NETTRADES_OIDC_ISSUER    realm URL, e.g. https://id.example/realms/nettrades
                           (https, or http only for localhost)
  NETTRADES_OIDC_AUDIENCE  the audience the API accepts, e.g. nettrades-api
  NETTRADES_OIDC_JWKS_URL  optional; where to fetch the keys if not the
                           realm's public URL (e.g. http://keycloak:8080/...
                           on the compose network)
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import httpx
import jwt

import egress

# Algorithms accepted, and the key type each one needs.
_ALGORITHMS = {"RS256": ("RSA", None), "ES256": ("EC", "P-256")}

# Tokens longer than this are refused before any parsing.
MAX_TOKEN_BYTES = 16 * 1024

# Claims every accepted token must carry.
_REQUIRED = ["exp", "iss", "aud", "sub"]


class TokenError(Exception):
    """The token is not accepted. The message is safe to log: it never
    contains the token or its claims."""


def looks_like_jwt(value: Optional[str]) -> bool:
    """True when value has the shape header.payload.signature of a JWT, so
    the auth middleware can tell a sign-in token from a service key."""
    if not value or len(value) > MAX_TOKEN_BYTES:
        return False
    parts = value.split(".")
    return len(parts) == 3 and all(parts[:2]) and value.startswith("eyJ")


def _check_url(url: str, name: str) -> None:
    u = urlparse(url)
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    if u.scheme != "https" and not (u.scheme == "http" and local):
        raise ValueError(f"{name} must be an https URL")


class TokenVerifier:
    """Checks access tokens for one issuer and audience."""

    def __init__(
        self,
        issuer: str,
        audience: str,
        jwks_url: Optional[str] = None,
        *,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        leeway: int = 60,
        min_refresh: float = 60.0,
        timeout: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not issuer or not audience:
            raise ValueError("issuer and audience are required")
        self.issuer = issuer.rstrip("/")
        self.audience = audience
        self.jwks_url = jwks_url or self.issuer + "/protocol/openid-connect/certs"
        self.leeway = leeway
        self.min_refresh = min_refresh
        self._transport = transport
        self._timeout = timeout
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._loaded = False
        # Time of the last fetch caused by an unknown key ID; None until one.
        self._last_refresh: Optional[float] = None
        self._lock = asyncio.Lock()

    @classmethod
    def from_env(cls, audience: str = "") -> Optional["TokenVerifier"]:
        """The verifier configured by NETTRADES_OIDC_*, or None when sign-in
        is not configured (service keys only). audience: another one than
        NETTRADES_OIDC_AUDIENCE."""
        issuer = os.environ.get("NETTRADES_OIDC_ISSUER", "").strip()
        if not issuer:
            return None
        audience = audience or os.environ.get("NETTRADES_OIDC_AUDIENCE", "").strip()
        if not audience:
            raise ValueError(
                "NETTRADES_OIDC_AUDIENCE is required with NETTRADES_OIDC_ISSUER"
            )
        _check_url(issuer, "NETTRADES_OIDC_ISSUER")
        jwks_url = os.environ.get("NETTRADES_OIDC_JWKS_URL", "").strip() or None
        return cls(issuer=issuer, audience=audience, jwks_url=jwks_url)

    async def _fetch(self) -> None:
        """Replace the cached keys with the current JWKS document. Keys that
        are not usable signing keys for an accepted algorithm are dropped."""
        try:
            async with egress.Client(
                installation=True,
                transport=self._transport,
                timeout=self._timeout,
            ) as client:
                resp = await client.get(self.jwks_url)
                resp.raise_for_status()
                doc = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TokenError(
                f"signing keys unavailable ({type(exc).__name__})"
            ) from None
        keys: dict[str, jwt.PyJWK] = {}
        for jwk in doc.get("keys", []) if isinstance(doc, dict) else []:
            if not isinstance(jwk, dict):
                continue
            kid, alg = jwk.get("kid"), jwk.get("alg")
            if not kid or jwk.get("use", "sig") != "sig" or alg not in _ALGORITHMS:
                continue
            kty, crv = _ALGORITHMS[alg]
            if jwk.get("kty") != kty or (crv and jwk.get("crv") != crv):
                continue
            try:
                keys[kid] = jwt.PyJWK(jwk, algorithm=alg)
            except jwt.PyJWTError:
                continue
        self._keys = keys
        self._loaded = True

    async def _key(self, kid: str) -> jwt.PyJWK:
        async with self._lock:
            if not self._loaded:
                await self._fetch()
            if kid in self._keys:
                return self._keys[kid]
            now = self._clock()
            if (
                self._last_refresh is None
                or now - self._last_refresh >= self.min_refresh
            ):
                self._last_refresh = now
                await self._fetch()
                if kid in self._keys:
                    return self._keys[kid]
        raise TokenError("unknown signing key")

    async def verify(self, token: str) -> dict[str, Any]:
        """Return the token's claims, or raise TokenError."""
        if not isinstance(token, str) or not looks_like_jwt(token):
            raise TokenError("not a JWT")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise TokenError("malformed token") from None
        alg, kid = header.get("alg"), header.get("kid")
        if alg not in _ALGORITHMS:
            raise TokenError("algorithm not accepted")
        if not isinstance(kid, str) or not kid:
            raise TokenError("no key ID")
        key = await self._key(kid)
        if key.algorithm_name != alg:
            raise TokenError("algorithm does not match the key")
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[alg],
                audience=self.audience,
                issuer=self.issuer,
                leeway=self.leeway,
                options={"require": _REQUIRED},
            )
        except jwt.PyJWTError as exc:
            raise TokenError(f"token refused ({type(exc).__name__})") from None
        if claims.get("typ") != "Bearer":
            raise TokenError("not an access token")
        if not isinstance(claims.get("sub"), str) or not claims["sub"]:
            raise TokenError("no subject")
        return claims
