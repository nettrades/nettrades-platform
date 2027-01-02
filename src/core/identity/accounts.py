# =============================================================================
# FILE: src/core/identity/accounts.py
# PURPOSE:
#   The sign-in accounts of the people, in the Coordinator's Keycloak (#272,
#   ADR-034): who is invited gets one with a first password, and who is closed
#   can't sign in any more.
#
#       made = await accounts.first_password(pool, issuer, email)
#       made.state, made.password
#
#   state says what became of it:
#     ready        there is a new first password. The person has to choose their
#                  own at the first sign-in
#     elsewhere    the person signs in with the organisation's own provider or
#                  directory, so there is no password here
#     unavailable  Keycloak did not answer; ask again later
#     not_set_up   this Coordinator has no Keycloak, or scripts/init-keycloak.sh
#                  has not run yet
#
#   INVITED BY E-MAIL (#624). mail_invitation() lets Keycloak send the person a
#   link where they choose their password, with the mail server that it has
#   (keycloak_mail.py). Nobody else ever has a password for them then. The
#   account has one that nobody knows until they have chosen.
#
#   What a person may do is never decided here, but in NETTRADES' own tables: an
#   account without an invitation opens nothing.
#
#   The Coordinator signs in to Keycloak as the client nettrades-people, which
#   may manage the people of the realm and nothing else. Its secret is a file
#   (NETTRADES_PEOPLE_SECRET_FILE), read at every use, so a new one counts at
#   once. All of Keycloak's Admin API is in keycloak_admin.py.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import jobs
import tenancy
from identity import people
from identity.keycloak_admin import PEOPLE_CLIENT, KeycloakAdmin, KeycloakError

_logger = logging.getLogger(__name__)

# Keycloak answers in well under a second; the screens wait 10.
ANSWER_SECONDS = 4.0

# With a mail, Keycloak answers when the mail server has taken it.
MAIL_SECONDS = 6.0
MOST_LINK_SECONDS = 3 * 86400  # how long the link of an invitation works

# Without the characters that are easily taken for others: 0 o, 1 l i.
_LETTERS = "23456789abcdefghjkmnpqrstuvwxyz"


class HasAccess(tenancy.TenancyError):
    """The address belongs to somebody who is in the organisation already."""


@dataclass(frozen=True)
class Made:
    state: str
    # Not in the text form of the object, which could end up in a log.
    password: Optional[str] = field(default=None, repr=False)


def new_password() -> str:
    """Easy to read out and to type: k7mfp-2wxyz-... (about 99 random bits)."""
    return "-".join(
        "".join(secrets.choice(_LETTERS) for _ in range(5)) for _ in range(4)
    )


def client(client_id: str, secret_file: str, timeout: float) -> Optional[KeycloakAdmin]:
    """Keycloak, asked as one of the Coordinator's own clients. secret_file: the
    setting that names the file with its secret."""
    url = os.environ.get("NETTRADES_KEYCLOAK_URL", "").strip()
    file = os.environ.get(secret_file, "").strip()
    try:
        secret = Path(file).read_text().strip() if file else ""
    except OSError:
        secret = ""
    if not url or not secret:
        return None
    return KeycloakAdmin(
        url,
        "",
        secret,
        client_id=client_id,
        log=_logger.info,
        timeout=timeout,
        start_wait=0,
    )


def _keycloak(seconds: float = 0) -> Optional[KeycloakAdmin]:
    """seconds: how long it may take, when that is more than usual."""
    seconds = max(seconds, ANSWER_SECONDS)
    return client(PEOPLE_CLIENT, "NETTRADES_PEOPLE_SECRET_FILE", seconds)


async def _ask(work: Callable[[KeycloakAdmin], object], seconds: float = 0):
    """What work gives, or the state "unavailable" or "not_set_up"."""
    keycloak = _keycloak(seconds)
    if keycloak is None:
        return "not_set_up"
    try:
        return await asyncio.to_thread(work, keycloak)
    except KeycloakError as e:
        # Its messages hold no credential and no address of a person.
        _logger.error("accounts: %s", e)
        return "unavailable"
    finally:
        keycloak.close()


async def first_password(pool, issuer: str, email: str) -> Made:
    """An account for an invited address, with a new first password. HasAccess
    when it belongs to somebody of the organisation: their password is changed
    for the person (person_password), never for an address."""
    email = email.strip().lower()
    user = await _ask(lambda k: k.person_by_email(email))
    if isinstance(user, str):
        return Made(user)
    if user is None:
        password = new_password()
        made = await _ask(lambda k: k.ensure_person(email, password))
        if made is True:
            return Made("ready", password)
        # Somebody invited the same address at the same moment.
        return Made(made if isinstance(made, str) else "unavailable")
    who = await people.by_subject(pool, issuer, user["id"])
    if who:
        closed = (await people.get(pool, who))["disabled_at"]
        raise HasAccess(
            "this person is in the organisation already, and their account is"
            " closed: open it again instead"
            if closed
            else "this person is in the organisation already"
        )
    return await _new_password(user)


async def mail_invitation(email: str, expires_at: dt.datetime) -> bool:
    """Mails an invited person the link to choose their password. It works until
    the invitation ends, and for three days at most. Whether the mail server
    took it: False also when nobody knows."""
    left = int((expires_at - dt.datetime.now(dt.timezone.utc)).total_seconds())
    # Whole hours, so that the mail says "3 days" and not so many minutes.
    seconds = min(left - left % 3600 or left, MOST_LINK_SECONDS)
    email = email.strip().lower()

    def work(k: KeycloakAdmin) -> bool:
        user = k.person_by_email(email)
        if user is None or seconds <= 0:
            return False
        k.mail_invitation(user["id"], seconds)
        return True

    return await _ask(work, MAIL_SECONDS) is True


async def person_password(pool, issuer: str, principal_id: str) -> Made:
    """A new first password for somebody of the organisation. Their sessions
    end."""
    subject = await people.subject_of(pool, issuer, principal_id)
    user = await _ask(lambda k: k.person(subject)) if subject else None
    if isinstance(user, str):
        return Made(user)
    return await _new_password(user) if user else Made("elsewhere")


async def _new_password(user: dict) -> Made:
    password = new_password()

    def work(k: KeycloakAdmin) -> str:
        if not k.person_has_password(user):
            return "elsewhere"
        k.set_first_password(user["id"], password)
        return "ready"

    state = await _ask(work)
    return Made(state, password if state == "ready" else None)


async def remove_second_factor(pool, issuer: str, principal_id: str) -> str:
    """Takes away what the person needs beside the password. "done", also when
    there was none, or why it isn't. Their password stays."""
    subject = await people.subject_of(pool, issuer, principal_id)
    if subject is None:
        return "elsewhere"

    def work(k: KeycloakAdmin) -> str:
        k.remove_second_factors(subject)
        return "done"

    return await _ask(work)


async def set_open(pool, issuer: str, principal_id: str, is_open: bool) -> str:
    """Let the person sign in or not. "done", or why it isn't. The Coordinator
    refuses a closed account in any case."""
    subject = await people.subject_of(pool, issuer, principal_id)
    if subject is None:
        return "done"  # there is no sign-in of this person here

    def work(k: KeycloakAdmin) -> str:
        if k.person(subject) is not None:
            k.set_enabled(subject, is_open)
        return "done"

    return await _ask(work)


async def remove(pool, principal_id: str) -> str:
    """Delete the person's account at the sign-in service, and the link to it.
    "done", or why it isn't. Doing it again is fine."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT subject FROM nettrades_principal_identity WHERE principal_id = %s",
            (principal_id,),
        )
        subjects = [s for (s,) in await cur.fetchall()]
    if subjects and os.environ.get("NETTRADES_KEYCLOAK_URL", "").strip():

        def work(k: KeycloakAdmin) -> str:
            for subject in subjects:
                k.remove_person(subject)
            return "done"

        state = await _ask(work)
        if state != "done":
            return state
    async with pool.connection() as conn:
        await conn.execute(
            "DELETE FROM nettrades_principal_identity"
            " WHERE principal_id = %s AND subject = ANY(%s)",
            (principal_id, subjects),
        )
    return "done"


@jobs.job(
    people.END_SIGNIN,
    "Ends the sign-in of people whose account was closed",
    timeout=60,
    attempts=24,  # over most of a day
)
async def _end_signin(work: jobs.Work) -> None:
    issuer, who = work.payload["issuer"], work.payload["principal_id"]

    async def is_closed() -> bool:
        return (await people.get(work.pool, who))["disabled_at"] is not None

    if not await is_closed():
        return  # it was opened again
    if await set_open(work.pool, issuer, who, False) == "unavailable":
        raise jobs.JobFailed("the sign-in service does not answer")
    if not await is_closed():
        # Opened at the same moment: that decision is the newer one.
        await set_open(work.pool, issuer, who, True)
