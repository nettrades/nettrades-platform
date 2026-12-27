# =============================================================================
# FILE: src/core/backups.py
# PURPOSE:
#   The backups of this Coordinator, for its administrator (#636), on the tables
#   of migration 0050.
#
#   WHO DOES WHAT. The Coordinator has no way to the server, to Docker or to the
#   backups. scripts/backup-console.py runs on the server and comes once a
#   minute: exchange(), called by backup_console.py. It brings a report and takes
#   one order with it: try a place, use it, use none, or make a backup now.
#   Restoring is not an order. It replaces everybody's data and stops the
#   Coordinator, so a person does it on the server.
#
#   PASSWORDS. The report has the server's public key. What is entered to sign in
#   to a place is encrypted with it at once, together with the name of the place.
#   Neither this service nor its database can read it, and it is of no use for
#   another place.
#
#   100% SOVEREIGN AI. Only a place on the organisation's own computers can be
#   chosen. While the mode is on, nothing is sent to another one that was chosen
#   before; the backups on the server go on.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import re
import secrets
from typing import Any, Optional

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import notifications
import operational_mode
import tenancy

MAX_REPORT = 256 * 1024
# The server comes every minute. After a while something is wrong. It doesn't
# come while it does an order, and a large backup takes hours.
SILENT_AFTER = dt.timedelta(minutes=15)
BUSY_AT_MOST = dt.timedelta(hours=12)
FORGET_AFTER = dt.timedelta(days=1)  # an order that nobody came for
ORDERS = ("test", "use", "forget", "run")
LINK = "/admin?tab=backup"

# The same as in scripts/backup-console.py. Always encrypted on the way.
PLACE = re.compile(
    r"/[A-Za-z0-9_@:.+=%~-][A-Za-z0-9_@:./+=%~-]{0,199}"
    r"|s3:(https://)?[A-Za-z0-9.-]{1,120}(:[0-9]{1,5})?/[A-Za-z0-9_./-]{1,120}"
    r"|rest:https://[A-Za-z0-9.-]{1,120}(:[0-9]{1,5})?/[A-Za-z0-9_./-]{0,120}"
    r"|sftp:[A-Za-z0-9_.-]{1,64}@[A-Za-z0-9.-]{1,120}:/?[A-Za-z0-9_./-]{1,120}"
    r"|b2:[A-Za-z0-9-]{1,63}:[A-Za-z0-9_./-]{0,120}"
)
SIGN_IN = ("s3", "b2", "rest")  # those with a name and a secret
_ENTERED = re.compile(r"[\x21-\x26\x28-\x7e]{1,128}")  # .env is read by bash too


class Invalid(ValueError):
    """A value that can't be; the text says why (422)."""


class Conflict(RuntimeError):
    """It doesn't fit to how things are now; the text says why (409)."""


def kind_of(place: str) -> str:
    return "folder" if place.startswith("/") else place.split(":", 1)[0]


def checked_place(place: Any) -> str:
    if not isinstance(place, str) or not PLACE.fullmatch(place) or ".." in place:
        raise Invalid(
            "a place is a folder such as /mnt/backup, or an address such as"
            " s3:https://storage.example.org/backups,"
            " rest:https://backup.example.org/nettrades or"
            " sftp:nettrades@backup.example.org:/backups"
        )
    return place


def sealed(public_key: str, place: str, entered: dict) -> str:
    """What was entered, so that only the server can read it, and only for this
    place."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    said = {k: v for k, v in entered.items() if v}
    for name, value in said.items():
        if not isinstance(value, str) or not _ENTERED.fullmatch(value):
            raise Invalid(
                f"{name}: up to 128 letters, digits and signs, without spaces and '"
            )
    if bool(said.get("user")) != bool(said.get("secret")):
        raise Invalid("enter both the name and the secret, or neither")
    if said.get("user") and kind_of(place) not in SIGN_IN:
        raise Invalid("this kind of place has no name and secret")
    said["for"] = hashlib.sha256(place.encode()).hexdigest()
    text = json.dumps(said, separators=(",", ":")).encode()
    key = serialization.load_pem_public_key(public_key.encode())
    sha = hashes.SHA256()
    if len(text) > key.key_size // 8 - 2 * sha.digest_size - 2:
        raise Invalid("the name, the secret and the password are too long together")
    seal = padding.OAEP(padding.MGF1(sha), sha, None)
    return base64.b64encode(key.encrypt(text, seal)).decode()


# -----------------------------------------------------------------------------
# The screen
# -----------------------------------------------------------------------------
async def _row(cur, *, lock: bool = False) -> dict:
    await cur.execute("SELECT * FROM nettrades_backup" + " FOR UPDATE" * lock)
    return await cur.fetchone()


async def _record(cur, action: str, target: str, detail: dict, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_backup_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, target, Jsonb(detail), by),
    )


async def _sovereign(cur) -> bool:
    await cur.execute("SELECT mode FROM nettrades_operational_mode WHERE id = 1")
    row = await cur.fetchone()
    mode = operational_mode.normalise(row["mode"] if row else operational_mode.DEFAULT)
    return mode == "sovereign"


async def overview(pool) -> dict:
    """Everything the screen shows."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur)
        sovereign = await _sovereign(cur)
    now, report, asked = dt.datetime.now(dt.timezone.utc), row["report"], None
    if row["asked"]:
        names = await tenancy.names_of(pool, {row["asked_by"]})
        asked = {
            "what": row["asked"]["what"],
            "place": row["asked"].get("place"),
            "by": names.get(row["asked_by"]) or row["asked_by"],
            "at": row["asked_at"].isoformat(),
        }
    age = now - row["reported_at"] if row["reported_at"] else None
    running = (report or {}).get("running")
    return {
        "server": report is not None,
        "silent": age is not None and age > (BUSY_AT_MOST if running else SILENT_AFTER),
        "reported_at": row["reported_at"] and row["reported_at"].isoformat(),
        "report": report and {k: v for k, v in report.items() if k != "key"},
        "result": row["result"],
        "asked": asked,
        # Unknown for a place that was entered on the server.
        "own": (
            row["place_own"] if (report or {}).get("place") == row["place"] else None
        ),
        "sovereign": sovereign,
    }


async def ask(
    pool,
    what: str,
    *,
    place: Optional[str] = None,
    own: Optional[bool] = None,
    entered: Optional[dict] = None,
    changed_by: str,
) -> None:
    """The order for the server's next visit."""
    if what not in ORDERS:
        raise Invalid("what must be one of: " + ", ".join(ORDERS))
    order: dict[str, Any] = {"id": secrets.token_hex(8), "what": what}
    with_place = what in ("test", "use")
    if with_place:
        order["place"] = checked_place(place)
        if not isinstance(own, bool):
            raise Invalid("say whether the place is on your own computers")
        order["own"] = own
    elif place is not None or own is not None or entered:
        raise Invalid(f"{what} needs no place")
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur, lock=True)
        report = row["report"]
        if report is None:
            raise Conflict("the backup program of the server hasn't come yet")
        if row["asked"] or report.get("running"):
            raise Conflict("the server has an order already")
        if with_place:
            if not own and await _sovereign(cur):
                raise Conflict(
                    "in 100% Sovereign AI backups stay on your own computers"
                )
            order["sealed"] = sealed(report["key"], order["place"], entered or {})
        if what == "forget" and not report.get("place"):
            raise Conflict("backups aren't sent anywhere")
        await cur.execute(
            "UPDATE nettrades_backup SET asked = %s, asked_by = %s,"
            " asked_at = clock_timestamp()",
            (Jsonb(order), changed_by),
        )
        if what != "test":  # a test changes nothing
            target = order.get("place") or report.get("place") or "backups"
            detail = {"own": own} if with_place else {}
            await _record(cur, what, target, detail, changed_by)


async def cancel(pool, *, changed_by: str) -> None:
    """Takes back an order that the server hasn't come for."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur, lock=True)
        if not row["asked"]:
            raise Conflict("there is no order")
        if (row["report"] or {}).get("running"):
            raise Conflict("the server is doing it already")
        if row["asked"]["what"] != "test":
            await _record(cur, "cancel", row["asked"]["what"], {}, changed_by)
        await _done(cur)


async def _done(cur) -> None:
    await cur.execute(
        "UPDATE nettrades_backup SET asked = NULL, asked_by = NULL, asked_at = NULL"
    )


# -----------------------------------------------------------------------------
# The server
# -----------------------------------------------------------------------------
def read_report(raw: bytes) -> dict:
    """The report, if it has the parts that are used here."""
    if len(raw) > MAX_REPORT:
        raise Invalid("the report is too large")
    try:
        report = json.loads(raw)
        result, running = report.get("result"), report.get("running")
        good = (
            "BEGIN PUBLIC KEY" in report["key"]
            and all(isinstance(b["name"], str) for b in report["backups"])
            and (result is None or isinstance(result["ok"], bool))
            and (running is None or isinstance(running["since"], str))
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        good = False
    if not good:
        raise Invalid("this is not a report of backup-console.py")
    return report


async def _finish(cur, row: dict, result: dict) -> None:
    """The order was done, or not. Its password goes with it."""
    order = row["asked"]
    if not order or order["id"] != result.get("id"):
        return
    await cur.execute("UPDATE nettrades_backup SET result = %s", (Jsonb(result),))
    if result["ok"] and order["what"] in ("use", "forget"):
        await cur.execute(
            "UPDATE nettrades_backup SET place = %s, place_own = %s",
            (order.get("place"), order.get("own")),
        )
    if not result["ok"] and order["what"] == "run":
        await notifications.notify(
            cur,
            kind="job_failed",
            severity="warning",
            title="The backup that you asked for didn't work",
            body=str(result.get("detail") or ""),
            link=LINK,
            roles=["admin"],
        )
    await _done(cur)


async def exchange(pool, report: dict) -> dict:
    """Keeps the server's report, and returns its order."""
    result = report.pop("result", None)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur, lock=True)
        await cur.execute(
            "UPDATE nettrades_backup SET report = %s, reported_at = clock_timestamp()",
            (Jsonb(report),),
        )
        if result:
            await _finish(cur, row, result)
        row = await _row(cur)
        now = dt.datetime.now(dt.timezone.utc)
        if row["asked"] and now - row["asked_at"] > FORGET_AFTER:
            await _done(cur)
            row["asked"] = None
        abroad = row["place_own"] is False and row["place"] == report.get("place")
        return {
            "order": row["asked"],
            "uploads": not (abroad and await _sovereign(cur)),
        }
