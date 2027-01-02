# =============================================================================
# FILE: src/core/new_password.py
# PURPOSE:
#   A new first password for somebody who can't ask anybody else (#905): the
#   only owner of a Coordinator, without a mail server. "nettrades new-password"
#   on the server starts this in the Coordinator's container.
#
#   It does exactly what "New password" under People does, with the same code
#   (identity/accounts.py): the password is shown once, has to be changed at the
#   next sign-in, and every session of the person ends.
#
#   WHO MAY. Somebody who can speak to Docker on the server, and so can do
#   everything there already. There is no way to this over the network.
#
#   WHAT IS KEPT. That somebody got a new password, in the record of changes as
#   done by "server", and a notification for the owners and administrators.
#   The password is only on the screen.
#
#   AGAIN. Each step can be done again, so after a failure it is enough to run
#   the command once more.
#
# USAGE:   python new_password.py [E-MAIL] [--second-factor] [--yes]
#            E-MAIL           whose; without it the only owner
#            --second-factor  also takes the second factor away, such as the
#                             codes of a phone that is lost
#            --yes            don't ask
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Optional

from psycopg_pool import AsyncConnectionPool

import db
import notifications
import tenancy
from identity import accounts, people

BY = "server"  # who did it, in the record of changes
WAIT_SECONDS = 20  # for the database
MANY = 50  # owners that are listed at most

AGAIN = "Run the command again."
WHY = {
    "elsewhere": "This person signs in through your organisation's own provider."
    " The password is changed there.",
    "unavailable": "The sign-in service doesn't answer. Is it running?"
    " ./scripts/nettrades status says so. Then run the command again.",
    "not_set_up": "The sign-in service isn't set up yet. ./scripts/init-keycloak.sh"
    " does that.",
}


class Stop(Exception):
    """Nothing was changed, or not everything. The text says what to do."""


async def whose(pool, email: Optional[str]) -> dict:
    """The person: the one with this address, or else the only owner."""
    if email:
        wanted = email.strip().lower()
        for closed in (False, True):
            for person in await people.find(pool, wanted, MANY, closed=closed):
                if (person["email"] or "").lower() != wanted:
                    continue
                if closed:
                    raise Stop(
                        "This account is closed. An administrator opens it again"
                        " under People, and can give a new password there."
                    )
                return person
        raise Stop(f"Nobody here has the address {wanted}. Is it written correctly?")
    owners = await people.find(pool, "", MANY, role="owner")
    if len(owners) == 1:
        return owners[0]
    if not owners:
        raise Stop(
            "Nobody has signed in as the owner yet. ./scripts/nettrades first-sign-in"
            " shows the first password."
        )
    known = "\n".join(f"  {p['email'] or p['name']}" for p in owners)
    raise Stop(f"There are several owners. Name one of them:\n{known}")


async def give(pool, issuer: str, person: dict, *, second_factor: bool) -> str:
    """Makes the new password and returns it."""
    who = person["principal_id"]
    # Recorded before it is done: there is no new password without a record.
    detail = {"second_factor": "removed"} if second_factor else None
    await people.record_first_password(pool, who, changed_by=BY, detail=detail)
    if second_factor:
        state = await accounts.remove_second_factor(pool, issuer, who)
        if state != "done":
            raise Stop(WHY[state])
    made = await accounts.person_password(pool, issuer, who)
    if made.password is None:
        raise Stop(WHY[made.state])
    await notifications.notify(
        pool,
        kind="security",
        severity="warning",
        title=f"{person['name'] or person['email']} has a new password",
        body="Somebody gave it on the server, with nettrades new-password. If nobody"
        " of you did, find out who can use the server.",
        link="/admin?tab=changes",
        roles=["admin"],
    )
    return made.password


async def run(args) -> None:
    url = db.with_password(os.environ["INFRA_DATABASE_URL"])
    issuer = os.environ.get("NETTRADES_OIDC_ISSUER", "").strip()
    async with AsyncConnectionPool(
        url, min_size=1, max_size=2, open=False, timeout=WAIT_SECONDS
    ) as pool:
        person = await whose(pool, args.email)
        named = person["email"] or person["name"]
        if not args.yes:
            print(f"{named} gets a new password. The old one stops working, and every")
            print("device of this person is signed out.")
            if args.second_factor:
                print("The second factor goes too, and can be set up again.")
            if input("Go on? [y/N] ").strip().lower() not in ("y", "yes"):
                raise Stop("Nothing was changed.")
        password = await give(pool, issuer, person, second_factor=args.second_factor)
    print(f"E-mail:    {named}")
    print(f"Password:  {password}")
    print("You choose your own password at the next sign-in. This one ends then.")
    if not args.second_factor:
        print("A second factor stays as it is. Is it lost? Add --second-factor.")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nettrades new-password",
        description="A new password for somebody who can't sign in any more.",
    )
    parser.add_argument("email", nargs="?", help="whose; without it the only owner")
    parser.add_argument(
        "--second-factor", action="store_true", help="also take the second factor away"
    )
    parser.add_argument("--yes", action="store_true", help="don't ask")
    args = parser.parse_args(argv)
    try:
        asyncio.run(run(args))
    except (Stop, tenancy.TenancyError) as e:
        print(e, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nNothing was changed.", file=sys.stderr)
        return 1
    except Exception as e:  # the kind only: a message can hold an address
        print(f"It didn't work ({type(e).__name__}). {AGAIN}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
