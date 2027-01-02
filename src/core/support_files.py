# =============================================================================
# FILE: src/core/support_files.py
# PURPOSE:
#   The support file (#893), made from the page Diagnosis: one file with what
#   somebody needs to help with this installation.
#
#   WHO DOES WHAT. Most of what goes in is on the server, where the Coordinator
#   has no way to. So an administrator orders the file here, the program of the
#   server hears of it within a minute (scripts/service-console.py, with the
#   answer of service_desk.py), makes it with scripts/support-file.py, which
#   holds the list of what may go in, and brings it back through
#   server_console.py. Where the Coordinator doesn't start, the same program
#   makes the file on the server: `nettrades support-file`.
#
#   ONE FILE AT A TIME, in one row of the table of migration 0082. A new order
#   takes the place of the file that is there. Nothing sends it anywhere: an
#   administrator reads it on the page and decides whether to save it.
#
#   HOW LONG. The days of the setting support.keep_days count from when it was
#   made. After that nobody can read it, and the job removes it.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import secrets
from typing import Optional

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import jobs
import server_orders
import settings
import tenancy
from server_orders import Conflict

KEEP = "support.keep_days"
# Longer than that the page doesn't wait. A file that comes later is still taken.
AT_MOST = dt.timedelta(minutes=15)
SILENT_AFTER = dt.timedelta(minutes=15)
MAX_TEXT = 510_000  # bytes; scripts/support-file.py makes at most 500,000
MAX_REPORT = 6 * MAX_TEXT + 1000  # as JSON a character can take six bytes
_READ = (
    "SELECT *, coalesce(asked_at > now() - %s, false) AS waits"
    " FROM nettrades_support_file"
)


def _is_report(report: dict) -> bool:
    text = report["text"]
    return isinstance(report["id"], str) and (
        text is None
        or (
            isinstance(text, str)
            and "\0" not in text  # the database can't keep it
            and 0 < len(text.encode()) <= MAX_TEXT
        )
    )


def read_report(raw: bytes) -> dict:
    return server_orders.read_report(
        raw, "service-console.py", _is_report, most=MAX_REPORT
    )


async def _record(cur, action: str, detail: dict, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_diagnosis_change (action, target, detail, changed_by)"
        " VALUES (%s, 'support file', %s, %s)",
        (action, Jsonb(detail), by),
    )


async def overview(pool) -> dict:
    """Everything the screen shows: waiting, whether the last order was in vain
    (failed: the server couldn't make it, late: it didn't bring it in time), and
    the file."""
    days = await settings.value(pool, KEEP)
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(_READ, (AT_MOST,))
        row = await cur.fetchone()
    until: Optional[dt.datetime] = row["made_at"] and row["made_at"] + dt.timedelta(
        days=days
    )
    file = None
    if until and until > dt.datetime.now(dt.timezone.utc):
        names = await tenancy.names_of(pool, {row["made_by"]})
        file = {
            "text": row["text"],
            "at": row["made_at"].isoformat(),
            "by": names.get(row["made_by"]) or row["made_by"],
            "until": until.isoformat(),
        }
    return {
        "waiting": row["waits"],
        "failed": row["failed"],
        "late": row["asked_id"] is not None and not row["waits"],
        "keep_days": days,
        "file": file,
    }


async def ask(pool, *, logs: bool, changed_by: str) -> None:
    """Orders one. The file that is there goes at once, so nobody takes the old
    one for the new one."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT coalesce(reported_at > now() - %s, false) AS comes"
            " FROM nettrades_service_desk",
            (SILENT_AFTER,),
        )
        if not (await cur.fetchone())["comes"]:
            raise Conflict(
                "the program of the server doesn't come. On the server, run:"
                " ./scripts/nettrades support-file"
            )
        await cur.execute(_READ + " FOR UPDATE", (AT_MOST,))
        if (await cur.fetchone())["waits"]:
            raise Conflict("the server is making one already")
        await cur.execute(
            "UPDATE nettrades_support_file SET asked_id = %s, asked_logs = %s,"
            " asked_by = %s, asked_at = now(), failed = false,"
            " text = NULL, made_by = NULL, made_at = NULL",
            (secrets.token_hex(8), logs, changed_by),
        )
        await _record(cur, "make", {"logs": logs}, changed_by)


async def delete(pool, *, changed_by: str) -> None:
    """Deletes the file. Without one there is nothing to do or to record."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "UPDATE nettrades_support_file SET text = NULL, made_by = NULL,"
            " made_at = NULL WHERE text IS NOT NULL"
        )
        if cur.rowcount:
            await _record(cur, "delete", {}, changed_by)


async def wanted(cur) -> Optional[dict]:
    """The order for the program of the server, or None."""
    await cur.execute(_READ, (AT_MOST,))
    row = await cur.fetchone()
    return {"id": row["asked_id"], "logs": row["asked_logs"]} if row["waits"] else None


async def exchange(pool, report: dict) -> dict:
    """Keeps the file that the server brings, if it is the one that was ordered
    last. text None: it couldn't be made."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "UPDATE nettrades_support_file SET failed = %(text)s::text IS NULL,"
            " text = %(text)s, made_by = CASE WHEN %(text)s::text IS NOT NULL"
            " THEN asked_by END, made_at = CASE WHEN %(text)s::text IS NOT NULL"
            " THEN now() END, asked_id = NULL, asked_by = NULL, asked_at = NULL"
            " WHERE asked_id = %(id)s",
            {"id": report["id"], "text": report["text"]},
        )
        return {"kept": cur.rowcount == 1}


@jobs.job(
    "support.delete", "Deletes the support file when its time is over", every=3600
)
async def _delete_old(work: jobs.Work) -> None:
    days = await settings.value(work.pool, KEEP)
    async with work.pool.connection() as conn:
        await conn.execute(
            "UPDATE nettrades_support_file SET text = NULL, made_by = NULL,"
            " made_at = NULL WHERE made_at <= now() - make_interval(days => %s)",
            (days,),
        )
