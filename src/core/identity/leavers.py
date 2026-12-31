# =============================================================================
# FILE: src/core/identity/leavers.py
# PURPOSE:
#   People who leave the organisation lose their access here too (#638, ADR-034
#   e), without anybody having to think of it. Their employer closes the account
#   at the organisation's own sign-in (providers.py). So whoever came in through
#   it has to pass it again from time to time:
#
#     signin.provider_hours  after that the Coordinator takes no request any more
#                            until they have signed in again (24 at first). In
#                            the browser a session ends earlier anyway
#                            (Keycloak); the Launcher stays signed in for weeks,
#                            and asks then
#     keys.pause_days        their own API keys pause when that was longer ago (7
#                            at first), and work again after the next sign-in. A
#                            program that has to run without a person uses a
#                            service account
#
#   Keycloak says in the access token through which provider the session came
#   (identity_provider) and when the person signed in (auth_time). Whoever has
#   come in through a provider can't use a password of this Coordinator as long
#   as that provider is on: it would be a way around it. The exception is an
#   owner, who is the way back in when the provider is away; an owner who leaves
#   is removed here by hand.
#
#   The time is written once per sign-in, so it costs a request one lookup by a
#   primary key.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import time
from typing import Iterable, Optional

import settings

HOURS, PAUSE_DAYS = "signin.provider_hours", "keys.pause_days"
CLAIM = "identity_provider"  # keycloak_admin.PROVIDER_MAPPER_SPEC
_ALIAS = "own-"  # providers.KINDS

# Whether the provider in i.provider is on (providers._record).
_IS_ON = (
    "EXISTS (SELECT 1 FROM nettrades_setting s WHERE s.key = 'sign_in.' || i.provider"
    " AND s.value->>'state' = 'on')"
)


class SignInAgain(Exception):
    """The last sign-in at the organisation's provider was too long ago."""

    def __init__(self, hours: int):
        super().__init__(f"more than {hours} hours")
        self.hours = hours


class ThroughTheProvider(Exception):
    """This person signs in with the organisation's own sign-in."""


async def check(
    pool, issuer: str, claims: dict, roles: Iterable[str], *, now=time.time
) -> None:
    """Lets a person's request through, or raises one of the two."""
    through = claims.get(CLAIM)
    through = through.removeprefix(_ALIAS)[:100] if isinstance(through, str) else ""
    at = claims.get("auth_time")
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        at = 0  # a token without the time counts as too long ago
    who = (issuer, claims["sub"])
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT i.provider, extract(epoch FROM i.confirmed_at)::float8,"
            f" {_IS_ON} FROM nettrades_principal_identity i"
            " WHERE i.issuer = %s AND i.subject = %s",
            who,
        )
        row = await cur.fetchone()
        if row is None:  # removed at this moment; the caller finds out next time
            return
        provider, confirmed, is_on = row
        if through:
            hours = await settings.value_on(conn, HOURS)
            if now() - at > hours * 3600:
                raise SignInAgain(hours)
        elif provider is None:
            return
        elif is_on and "owner" not in roles:
            raise ThroughTheProvider()
        if through in ("", provider) and confirmed is not None and at <= confirmed:
            return
        await conn.execute(
            "UPDATE nettrades_principal_identity SET provider = %s,"
            " confirmed_at = least(now(), to_timestamp(%s))"
            " WHERE issuer = %s AND subject = %s",
            (through or provider, at, *who),
        )


async def keys_paused(conn, principal_id: str) -> Optional[int]:
    """The days after which the keys of this person pause, when that is so now.
    Within the connection of the request."""
    cur = await conn.execute(
        "SELECT extract(epoch FROM now() - max(i.confirmed_at))::float8"
        " FROM nettrades_principal_identity i WHERE i.principal_id = %s"
        f" AND i.provider IS NOT NULL AND {_IS_ON}",
        (principal_id,),
    )
    (seconds,) = await cur.fetchone()
    if seconds is None:
        return None
    days = await settings.value_on(conn, PAUSE_DAYS)
    return days if seconds > days * 86400 else None
