# =============================================================================
# FILE: src/core/keycloak_mail.py
# PURPOSE:
#   Keycloak sends its own mails, "Forgot password?" on the sign-in page, with
#   the mail server that an administrator entered for the notifications (#624,
#   mail.py).
#
#   WHY A PROGRAM ON THE SERVER. Changing Keycloak's realm needs its
#   administrator, and reading the password of the mail server needs the vault.
#   The Coordinator may do neither. So scripts/keycloak-mail-console.py comes
#   once a minute, as the other programs of the server do (server_console.py).
#   It hears here what Keycloak should have, and hands it over when it changed.
#   The answer names the mail server, and never holds its password. The program
#   also gives Keycloak the certificate of the organisation's own authority,
#   when the mail server has one of it (#901).
#
#   WHAT KEYCLOAK SHOULD HAVE is one version of the settings, or "off": without
#   a mail server, when it is switched off, when the operational mode doesn't
#   allow its place, or when the setting KEY is off. Then the sign-in page has
#   no "Forgot password?".
#
#   AGAIN. After a failure the program tries again in RETRY; once a day it hands
#   the settings over in any case, so that a restored Keycloak gets them too.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Optional

from psycopg.rows import dict_row

import mail
import operational_mode
import server_orders
import settings

KEY = "people.forgot_password"
OFF = "off"
RETRY = dt.timedelta(minutes=10)
AGAIN = dt.timedelta(days=1)
AWAY = dt.timedelta(minutes=5)  # the program on the server doesn't come

# What the program can say went wrong, and what the screen says about it.
WHY = {
    "certificate": "The sign-in service didn't start with the certificate of"
    " your own authority, and goes on without it. Notifications do work. Check the"
    " certificate, and enter the mail server again.",
    "changing": "The mail server is being changed. It goes on by itself.",
    "vault": "The program on the server couldn't read the vault.",
    "keycloak": "The sign-in service didn't take the settings.",
}


def read_report(raw: bytes) -> dict:
    def good(report: dict) -> bool:
        said = report.get("result")
        if said is None:
            return True
        return isinstance(said["key"], str) and (said["ok"] or said["code"] in WHY)

    return server_orders.read_report(raw, "scripts/keycloak-mail-console.py", good)


async def _wanted(pool) -> tuple[str, Optional[dict]]:
    """The version that Keycloak should have, and its settings. (OFF, None)
    when it should send nothing."""
    row = await mail.server(pool)
    if row is None or not row["enabled"] or not await settings.value(pool, KEY):
        return OFF, None
    mode = operational_mode.normalise((await operational_mode.read(pool))["mode"])
    if row["place"] != "own" and mode == operational_mode.SOVEREIGN:
        return OFF, None
    names = ("host", "port", "security", "username", "sender", "sender_name")
    wanted = {name: row[name] for name in names}
    # changed_at: another password changes nothing else.
    version = json.dumps([wanted, row["changed_at"].isoformat()], sort_keys=True)
    return hashlib.sha256(version.encode()).hexdigest()[:32], wanted


async def _row(cur, *, lock: bool = False) -> dict:
    await cur.execute(
        "SELECT *, clock_timestamp() AS now FROM nettrades_keycloak_mail"
        + (" FOR UPDATE" if lock else "")
    )
    return await cur.fetchone()


def _due(row: dict, key: str) -> bool:
    if row["tried"] == key and row["now"] - row["tried_at"] < RETRY:
        return False
    if row["applied"] != key:
        # At the start Keycloak sends nothing, so there is nothing to switch off.
        return bool(row["applied"]) or key != OFF
    return row["now"] - row["applied_at"] > AGAIN


async def exchange(pool, report: dict) -> dict:
    """The program is here: keep how it went, and say what there is to do."""
    said = report.get("result")
    key, wanted = await _wanted(pool)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await _row(cur, lock=True)
        if said and said["ok"]:
            await cur.execute(
                "UPDATE nettrades_keycloak_mail SET applied = %s,"
                " applied_at = clock_timestamp(), tried = '', tried_at = NULL,"
                " why = ''",
                (said["key"],),
            )
        elif said:
            await cur.execute(
                "UPDATE nettrades_keycloak_mail SET tried = %s,"
                " tried_at = clock_timestamp(), why = %s",
                (said["key"], said["code"]),
            )
        await cur.execute(
            "UPDATE nettrades_keycloak_mail SET seen_at = clock_timestamp()"
        )
        due = _due(await _row(cur), key)
    return {"order": {"key": key, "mail": wanted} if due else None}


async def state(pool) -> dict:
    """For the screen: {"state", "why"}. state is one of
    on       people who forgot their password can get a link
    off      they can't, and that is how it is set up
    waiting  the program on the server will hand the settings over
    failed   it couldn't; why says the reason. It tries again by itself
    away     the program on the server doesn't come"""
    key, _ = await _wanted(pool)
    async with pool.connection() as conn:
        row = await _row(conn.cursor(row_factory=dict_row))
    if row["applied"] == key or (key == OFF and not row["applied"]):
        return {"state": "off" if key == OFF else "on", "why": ""}
    if row["seen_at"] is None or row["now"] - row["seen_at"] > AWAY:
        return {"state": "away", "why": ""}
    if row["tried"] == key:
        return {"state": "failed", "why": WHY.get(row["why"], "")}
    return {"state": "waiting", "why": ""}
