"""The first administrator of a new installation (#555).

Nobody can invite the first person, so scripts/init-keycloak.sh runs this:

  KC_ADMIN_USER=... KC_ADMIN_PASSWORD=... KC_FIRST_PASSWORD=... \\
  python -m identity.first_administrator --base-url http://keycloak:8080 \\
      --email ada@example.org

While the platform has no owner, it makes an account in Keycloak for the
address and an invitation as owner. The account's password has to be changed at
the first sign-in, which uses the invitation. It can run again at any time:
an invitation that is still open stays, one that has expired is replaced, and
once there is an owner nothing happens.

The database is the one of the migrations (MIGRATIONS_DATABASE_URL). No password
is printed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from psycopg_pool import AsyncConnectionPool

import tenancy
from identity import principals
from identity.keycloak_admin import KeycloakAdmin, KeycloakError

INVITED_BY = "installation"


async def _has_owner(pool) -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT EXISTS (SELECT 1 FROM nettrades_tenant_role WHERE role = 'owner')"
        )
        return (await cur.fetchone())[0]


async def ensure(pool, keycloak: KeycloakAdmin, email: str, password: str) -> bool:
    """Returns whether there is a first administrator to sign in; False when
    the platform has an owner already."""
    await tenancy.ensure_tenant(pool)
    if await _has_owner(pool):
        return False
    email = email.strip().lower()
    # The account first: an invitation without one could not be used.
    await asyncio.to_thread(keycloak.ensure_person, email, password)
    waiting = await principals.list_invitations(pool)
    if not any(i["email"] == email and i["role"] == "owner" for i in waiting):
        await principals.create_invitation(
            pool,
            email,
            "owner",
            invited_by=INVITED_BY,
            days=principals.MAX_INVITATION_DAYS,
        )
    return True


async def _main(args) -> bool:
    keycloak = KeycloakAdmin(
        args.base_url,
        os.environ.get("KC_ADMIN_USER", ""),
        os.environ.get("KC_ADMIN_PASSWORD", ""),
    )
    try:
        async with AsyncConnectionPool(
            os.environ["MIGRATIONS_DATABASE_URL"], min_size=1, max_size=1
        ) as pool:
            return await ensure(
                pool, keycloak, args.email, os.environ["KC_FIRST_PASSWORD"]
            )
    finally:
        keycloak.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="The first administrator (#555).")
    ap.add_argument("--base-url", default="http://keycloak:8080")
    ap.add_argument("--email", required=True)
    args = ap.parse_args(argv)
    try:
        waiting = asyncio.run(_main(args))
    except (KeycloakError, tenancy.TenancyError) as e:
        print(f"[first-administrator] FAILED: {e}", file=sys.stderr)
        return 1
    if waiting:
        print("[first-administrator] ready: ./scripts/nettrades first-sign-in")
    return 0


if __name__ == "__main__":
    sys.exit(main())
