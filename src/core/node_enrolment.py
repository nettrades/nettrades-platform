# =============================================================================
# FILE: src/core/node_enrolment.py
# PURPOSE:
#   NODE enrolment with per-node credentials (issue #162, ADR-034 decision 9).
#
#   How a NODE joins the Coordinator:
#
#     1. An administrator creates an enrolment token
#        (POST /nodes/enrolment-tokens, service key). The token is shown
#        once; only its SHA-256 hash is stored. It expires, and it can be
#        used once.
#     2. The NODE makes its own Ed25519 key pair. The private key never
#        leaves the NODE. It calls POST /nodes/enrol with the token, its
#        public key and its hostname.
#     3. The Coordinator checks the token, marks it used, assigns a node_key
#        ("nd-" + 16 hex characters) and records the public key and the
#        NODE's worker address. The worker address is the address the
#        enrolment request came from: the Coordinator decides it, the NODE
#        does not.
#     4. Every heartbeat carries a short-lived token signed with the NODE's
#        private key (a compact JWS, "EdDSA", see sign_heartbeat()). The
#        Coordinator identifies the NODE from the verified token, never from
#        the request body, and keeps only rpc_backends on the recorded
#        worker address (filter_backends()).
#     5. POST /nodes/{node_key}/revoke stops one NODE; others are unaffected.
#
#   Tokens that have not been used can be listed (GET /nodes/enrolment-
#   tokens: never the token, which is not stored) and revoked (POST
#   /nodes/enrolment-tokens/{id}/revoke, #337). A revoked token is refused
#   at enrolment in the same UPDATE that checks it is unused and unexpired.
#
#   Heartbeat token claims:
#     iss  node_key of the sending NODE
#     aud  AUDIENCE ("nettrades-coordinator"), so a token made for another
#          service is not accepted here
#     iat  issued at (Unix seconds); exp  expiry, at most
#          HEARTBEAT_TOKEN_SECONDS after iat
#     jti  random id; each is accepted once (ReplayCache)
#     bh   base64url SHA-256 of the exact request body, so the token cannot
#          be moved onto a different body (for example draining=true)
#
#   The JWS is built and checked here with the `cryptography` package
#   (installed through PyJWT[crypto], requirements.txt). Only "EdDSA" is
#   accepted; the algorithm named in the token header is never trusted to
#   choose anything else.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import json
import secrets
import time
from datetime import datetime
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

# The audience every heartbeat token must name.
AUDIENCE = "nettrades-coordinator"
# Longest a heartbeat token may live (exp - iat). NODEs send one per
# heartbeat (every ~10 s), so a stolen token is useful for one minute at most.
HEARTBEAT_TOKEN_SECONDS = 60
# Allowed difference between the NODE's clock and the Coordinator's.
CLOCK_SKEW_SECONDS = 30
# Enrolment token lifetime: one hour unless the administrator asks for
# another, never more than seven days.
TOKEN_TTL_DEFAULT_SECONDS = 3600
TOKEN_TTL_MAX_SECONDS = 7 * 24 * 3600
# Roles a NODE can be enrolled with (nettrades_rpc_node.role).
ROLES = ("rpc_worker", "inference_server")


class EnrolmentError(Exception):
    """The enrolment request is refused; the message is safe to return.

    `status` is the HTTP status the route answers with: 401 when the token
    is not accepted, 422 when the request itself is malformed.
    """

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class HeartbeatAuthError(Exception):
    """A signed heartbeat is refused; the message is safe to log and return."""


# -----------------------------------------------------------------------------
# Encoding helpers
# -----------------------------------------------------------------------------
def _b64e(raw: bytes) -> str:
    """base64url without padding, as JWS uses it."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    """Decode base64url with or without padding; ValueError if malformed."""
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as e:
        raise ValueError("bad base64url") from e


def hash_token(token: str) -> str:
    """What is stored for an enrolment token: its SHA-256, hex."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def body_hash(body: bytes) -> str:
    """The `bh` claim: base64url SHA-256 of the exact request body."""
    return _b64e(hashlib.sha256(body).digest())


def public_key_text(key: Ed25519PublicKey) -> str:
    """A public key as it is sent and stored: 32 raw bytes, base64url."""
    return _b64e(
        key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )


def load_public_key(text: str) -> Ed25519PublicKey:
    """Parse a public key sent by a NODE; EnrolmentError if it is not one."""
    try:
        raw = _b64d(text or "")
        if len(raw) != 32:
            raise ValueError("wrong length")
        return Ed25519PublicKey.from_public_bytes(raw)
    except ValueError:
        raise EnrolmentError(
            "public key must be an Ed25519 key: 32 bytes, base64url"
        ) from None


# -----------------------------------------------------------------------------
# Heartbeat tokens
# -----------------------------------------------------------------------------
def sign_heartbeat(
    private_key: Ed25519PrivateKey,
    node_key: str,
    body: bytes,
    *,
    now: Optional[float] = None,
    lifetime: int = HEARTBEAT_TOKEN_SECONDS,
    audience: str = AUDIENCE,
) -> str:
    """Make the token a NODE sends as `Authorization: Bearer <token>`.

    The NODE side (the Go NODE daemon, nettrades-node/internal/coordlink)
    does the same in its own code; this one is the reference and is used by
    the tests.
    """
    iat = int(time.time() if now is None else now)
    header = {"alg": "EdDSA", "typ": "JWT"}
    claims = {
        "iss": node_key,
        "aud": audience,
        "iat": iat,
        "exp": iat + lifetime,
        "jti": secrets.token_urlsafe(16),
        "bh": body_hash(body),
    }
    signing_input = (
        _b64e(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + _b64e(json.dumps(claims, separators=(",", ":")).encode())
    )
    sig = private_key.sign(signing_input.encode("ascii"))
    return signing_input + "." + _b64e(sig)


def _split(token: str) -> tuple[dict, dict, bytes, bytes]:
    """(header, claims, signing input, signature); HeartbeatAuthError if malformed."""
    parts = (token or "").split(".")
    if len(parts) != 3 or not all(parts):
        raise HeartbeatAuthError("malformed token")
    try:
        header = json.loads(_b64d(parts[0]))
        claims = json.loads(_b64d(parts[1]))
        sig = _b64d(parts[2])
    except ValueError:
        raise HeartbeatAuthError("malformed token") from None
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise HeartbeatAuthError("malformed token")
    return header, claims, (parts[0] + "." + parts[1]).encode("ascii"), sig


def looks_signed(token: str) -> bool:
    """True for a three-part JWS; the legacy shared secret has no dots."""
    return token.count(".") == 2


def unverified_issuer(token: str) -> Optional[str]:
    """The `iss` claim, read WITHOUT checking the signature.

    Used only to find which NODE's public key to check the token with.
    Nothing is trusted until verify_heartbeat() has passed.
    """
    try:
        iss = _split(token)[1].get("iss")
    except HeartbeatAuthError:
        return None
    return iss if isinstance(iss, str) and iss else None


class ReplayCache:
    """Token ids (jti) already accepted, kept until their token expires.

    In memory, per Coordinator process. A token lives at most
    HEARTBEAT_TOKEN_SECONDS, so the cache holds about one entry per NODE
    per heartbeat interval in that window.
    """

    def __init__(self) -> None:
        self._seen: dict[str, float] = {}

    def first_use(self, jti: str, exp: float, now: float) -> bool:
        """Record jti; False if it was already used."""
        # Forget tokens that have expired (with the clock allowance): they
        # are refused as expired anyway, so they no longer need remembering.
        cutoff = now - CLOCK_SKEW_SECONDS
        for old in [k for k, e in self._seen.items() if e < cutoff]:
            del self._seen[old]
        if jti in self._seen:
            return False
        self._seen[jti] = exp
        return True


def verify_heartbeat(
    token: str,
    body: bytes,
    public_key: str,
    node_key: str,
    replay: ReplayCache,
    *,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Check a heartbeat token for `node_key`; return its claims.

    Raises HeartbeatAuthError naming the first check that failed. The
    signature is checked before any claim is believed.
    """
    now = time.time() if now is None else now
    header, claims, signing_input, sig = _split(token)
    if header.get("alg") != "EdDSA":
        raise HeartbeatAuthError("algorithm must be EdDSA")
    try:
        load_public_key(public_key).verify(sig, signing_input)
    except (InvalidSignature, EnrolmentError):
        raise HeartbeatAuthError("bad signature") from None

    if claims.get("aud") != AUDIENCE:
        raise HeartbeatAuthError("wrong audience")
    if claims.get("iss") != node_key:
        raise HeartbeatAuthError("wrong issuer")
    iat, exp, jti = claims.get("iat"), claims.get("exp"), claims.get("jti")
    if not isinstance(iat, int) or not isinstance(exp, int):
        raise HeartbeatAuthError("iat and exp must be integers")
    if not isinstance(jti, str) or not jti:
        raise HeartbeatAuthError("missing jti")
    if exp - iat > HEARTBEAT_TOKEN_SECONDS or exp <= iat:
        raise HeartbeatAuthError("token lifetime too long")
    if iat > now + CLOCK_SKEW_SECONDS:
        raise HeartbeatAuthError("token issued in the future")
    if now > exp + CLOCK_SKEW_SECONDS:
        raise HeartbeatAuthError("token expired")
    if claims.get("bh") != body_hash(body):
        raise HeartbeatAuthError("body does not match the token")
    # Last: a token that failed any check above must not use up its jti.
    if not replay.first_use(jti, exp, now):
        raise HeartbeatAuthError("token replayed")
    return claims


# -----------------------------------------------------------------------------
# Worker addresses
# -----------------------------------------------------------------------------
def filter_backends(
    rpc_backends: Optional[list], endpoint: str
) -> tuple[list[str], list[str]]:
    """Split rpc_backends into (kept, dropped).

    Kept: "host:port" entries whose host is the NODE's recorded worker
    address and whose port is 1-65535. IPv6 hosts are written "[addr]:port".
    Everything else is dropped, so a NODE cannot point the Coordinator at
    any other machine.
    """
    kept, dropped = [], []
    try:
        want = ipaddress.ip_address(endpoint)
    except ValueError:
        want = None
    for entry in rpc_backends or []:
        host, sep, port = str(entry).rpartition(":")
        if host.startswith("[") and host.endswith("]"):
            host = host[1:-1]
        elif ":" in host:
            host = ""  # bare IPv6 without brackets: ambiguous, refuse
        try:
            ok = (
                bool(sep)
                and want is not None
                and ipaddress.ip_address(host) == want
                and 1 <= int(port) <= 65535
            )
        except ValueError:
            ok = False
        (kept if ok else dropped).append(entry)
    return kept, dropped


# -----------------------------------------------------------------------------
# Database
# -----------------------------------------------------------------------------
async def create_token(
    pool,
    *,
    created_by: str,
    ttl_seconds: int = TOKEN_TTL_DEFAULT_SECONDS,
    role: str = "rpc_worker",
) -> tuple[str, datetime]:
    """Create an enrolment token; return (token, expires_at).

    The token is 32 random bytes (43 base64url characters). Only its hash
    is stored, so it cannot be read back: the caller shows it once.
    """
    issued = await issue_token(
        pool, created_by=created_by, ttl_seconds=ttl_seconds, role=role
    )
    return issued["token"], issued["expires_at"]


async def _record(conn, action: str, target: str, detail: dict, by: str) -> None:
    """One row per change, in the transaction of the change (#275)."""
    await conn.execute(
        "INSERT INTO nettrades_node_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, target, Jsonb(detail), (by or "")[:200]),
    )


async def issue_token(
    pool,
    *,
    created_by: str,
    ttl_seconds: int = TOKEN_TTL_DEFAULT_SECONDS,
    role: str = "rpc_worker",
) -> dict[str, Any]:
    """Create an enrolment token; return {id, role, token, expires_at}.

    As create_token, with the token's id (the one GET /nodes/enrolment-
    tokens lists and POST /nodes/enrolment-tokens/{id}/revoke takes).
    """
    if not 0 < int(ttl_seconds) <= TOKEN_TTL_MAX_SECONDS:
        raise ValueError(f"ttl_seconds must be 1 to {TOKEN_TTL_MAX_SECONDS}")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    token = secrets.token_urlsafe(32)
    async with pool.connection() as conn:
        cur = await conn.execute(
            """
            INSERT INTO nettrades_node_enrolment_token
                (token_hash, role, created_by, expires_at)
            VALUES (%s, %s, %s, now() + make_interval(secs => %s))
            RETURNING id, expires_at
            """,
            (hash_token(token), role, created_by, int(ttl_seconds)),
        )
        token_id, expires_at = await cur.fetchone()
        detail = {"role": role, "expires_at": expires_at.isoformat()}
        await _record(conn, "create_token", str(token_id), detail, created_by)
    return {"id": token_id, "role": role, "token": token, "expires_at": expires_at}


# The state of a token, as listed: one of these, in this order of precedence.
TOKEN_STATES = ("revoked", "used", "expired", "open")

_TOKEN_STATE_SQL = """
    CASE WHEN revoked_at IS NOT NULL THEN 'revoked'
         WHEN used_at IS NOT NULL THEN 'used'
         WHEN expires_at <= now() THEN 'expired'
         ELSE 'open' END
"""


async def list_tokens(
    pool, *, include_closed: bool = False, limit: int = 200
) -> list[dict[str, Any]]:
    """The enrolment tokens, newest first: open ones only, or all.

    Never the token or its hash: only what an administrator needs to tell
    them apart (role, who made it, when) and what became of each.
    """
    where = "" if include_closed else f"WHERE {_TOKEN_STATE_SQL} = 'open'"
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"""
            SELECT id, role, created_by, created_at, expires_at, used_at,
                   used_by_node_key, revoked_at, revoked_by,
                   {_TOKEN_STATE_SQL} AS state
              FROM nettrades_node_enrolment_token
             {where}
             ORDER BY created_at DESC, id DESC
             LIMIT %s
            """,
            (max(1, min(int(limit), 1000)),),
        )
        return await cur.fetchall()


async def revoke_token(pool, token_id: int, *, revoked_by: str) -> bool:
    """Revoke an open enrolment token; False if it isn't open (or doesn't
    exist). A used token is not revoked: revoke its NODE instead."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            """
            UPDATE nettrades_node_enrolment_token
               SET revoked_at = now(), revoked_by = %s
             WHERE id = %s AND used_at IS NULL AND revoked_at IS NULL
               AND expires_at > now()
            """,
            ((revoked_by or "")[:200], int(token_id)),
        )
        if cur.rowcount == 0:
            return False
        await _record(conn, "revoke_token", str(int(token_id)), {}, revoked_by)
        return True


async def enrol(
    pool, *, token: str, public_key: str, hostname: str, endpoint: str
) -> str:
    """Enrol a NODE; return its new node_key.

    One transaction: the token is marked used, and the node and its
    credential are written, together or not at all. The token is checked
    and marked in one UPDATE, so two NODEs racing with the same token
    cannot both succeed. The key and address are checked first, so a bad
    request does not use up the token.
    """
    load_public_key(public_key)
    try:
        address = ipaddress.ip_address(endpoint)
    except ValueError:
        raise EnrolmentError(f"cannot use {endpoint!r} as a worker address") from None
    if address.is_unspecified:
        raise EnrolmentError("worker address must not be 0.0.0.0 or ::")
    node_key = "nd-" + secrets.token_hex(8)
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                """
                UPDATE nettrades_node_enrolment_token
                   SET used_at = now(), used_by_node_key = %s
                 WHERE token_hash = %s AND used_at IS NULL AND expires_at > now()
                   AND revoked_at IS NULL
                RETURNING id, role, created_by
                """,
                (node_key, hash_token(token or "")),
            )
            row = await cur.fetchone()
            if row is None:
                # One message for all three cases, so a caller cannot probe
                # which tokens exist.
                raise EnrolmentError(
                    "enrolment token is invalid, used or expired", status=401
                )
            token_id, role, let_in_by = row
            await conn.execute(
                """
                INSERT INTO nettrades_rpc_node
                    (node_key, hostname, role, endpoint, state, source, updated_at)
                VALUES (%s, %s, %s, %s, 'active', 'enrolled', now())
                """,
                (node_key, (hostname or "")[:253], role, str(address)),
            )
            await conn.execute(
                """
                INSERT INTO nettrades_node_credential
                    (node_key, public_key, endpoint, token_id)
                VALUES (%s, %s, %s, %s)
                """,
                (node_key, public_key, str(address), token_id),
            )
            # Whoever made the token let the NODE in.
            detail = {"role": role, "token": token_id}
            await _record(conn, "enrol", node_key, detail, let_in_by)
    return node_key


async def active_credential(pool, node_key: str) -> Optional[dict[str, Any]]:
    """{node_key, public_key, endpoint, answers, keeps_model} of an enrolled,
    unrevoked NODE, or None."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            """
            SELECT node_key, public_key, endpoint, answers, keeps_model
              FROM nettrades_node_credential
             WHERE node_key = %s AND revoked_at IS NULL
            """,
            (node_key,),
        )
        return await cur.fetchone()


# How it stands with the model that a NODE keeps ready (#939): the words of its
# heartbeat (nettrades-node/internal/standby).
STANDBY = frozenset("ready other waiting downloading loading no_room failed".split())
AS_IT_IS = object()


async def set_answers(
    pool, node_key: str, on: bool, *, model=AS_IT_IS, changed_by: str
) -> bool:
    """Whether this NODE answers questions of other people (node_work.py), and
    the SHA-256 of the model that it keeps ready for them, None for none.
    False if there is no such NODE. Setting what is set already changes and
    records nothing."""
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "SELECT answers, keeps_model FROM nettrades_node_credential"
                " WHERE node_key = %s AND revoked_at IS NULL FOR UPDATE",
                (node_key,),
            )
            row = await cur.fetchone()
            if row is None:
                return False
            keeps = row[1] if model is AS_IT_IS else model
            if row != (on, keeps):
                await conn.execute(
                    "UPDATE nettrades_node_credential"
                    " SET answers = %s, keeps_model = %s WHERE node_key = %s",
                    (on, keeps, node_key),
                )
                detail = {"on": on}
                if keeps != row[1]:
                    detail["model"] = keeps
                await _record(conn, "answers", node_key, detail, changed_by)
    return True


async def answering(pool) -> dict[str, dict]:
    """The NODEs that an administrator lets answer for other people, each with
    the model that it keeps ready and how it stands with that."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT c.node_key, c.keeps_model, n.last_metrics->>'standby'"
            " FROM nettrades_node_credential c"
            " LEFT JOIN nettrades_rpc_node n USING (node_key)"
            " WHERE c.answers AND c.revoked_at IS NULL"
        )
        return {
            key: {"keeps_model": model, "standby": state if model else None}
            for key, model, state in await cur.fetchall()
        }


async def revoke(pool, node_key: str, *, revoked_by: str) -> bool:
    """Revoke a NODE's credential; False if it had none or was already revoked.

    The node row is kept (state 'revoked') for its history.
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                """
                UPDATE nettrades_node_credential SET revoked_at = now()
                 WHERE node_key = %s AND revoked_at IS NULL
                """,
                (node_key,),
            )
            if cur.rowcount == 0:
                return False
            await conn.execute(
                """
                UPDATE nettrades_rpc_node SET state = 'revoked', updated_at = now()
                 WHERE node_key = %s
                """,
                (node_key,),
            )
            await _record(conn, "revoke", node_key, {}, revoked_by)
    return True
