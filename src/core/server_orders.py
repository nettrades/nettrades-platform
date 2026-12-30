# =============================================================================
# FILE: src/core/server_orders.py
# PURPOSE:
#   Orders for a program on the server (#636, #617, #778). The Coordinator runs in a
#   container and has no way to the server. A program there comes once a minute
#   (server_console.py), brings a report, and takes one order with it. This is
#   the part that backups.py, model_store.py and service_desk.py share: a table with one row
#   (report, reported_at, result, asked, asked_by, asked_at) and the record of
#   who asked for what (<table>_change).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import json
from typing import Any, Callable, Optional

from psycopg import sql
from psycopg.types.json import Jsonb

import tenancy

MAX_REPORT = 256 * 1024
FORGET_AFTER = dt.timedelta(days=1)  # an order that nobody came for


class Invalid(ValueError):
    """A value that can't be; the text says why (422)."""


class Conflict(RuntimeError):
    """It doesn't fit to how things are now; the text says why (409)."""


def read_report(
    raw: bytes, program: str, good: Callable[[dict], bool], *, most: int = MAX_REPORT
) -> dict:
    """The report, if it has the parts that are used here."""
    if len(raw) > most:
        raise Invalid("the report is too large")
    try:
        report = json.loads(raw)
        result = report.get("result")
        fits = good(report) and (result is None or isinstance(result["ok"], bool))
    except (AttributeError, KeyError, TypeError, ValueError):
        fits = False
    if not fits:
        raise Invalid(f"this is not a report of {program}")
    return report


class Desk:
    """The row of one program. Every cursor returns rows as dicts."""

    def __init__(self, table: str):
        self._read = sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
        self._table = sql.Identifier(table)
        self._changes = sql.Identifier(f"{table}_change")

    async def row(self, cur, *, lock: bool = False) -> dict:
        await cur.execute(self._read + sql.SQL(" FOR UPDATE" if lock else ""))
        return await cur.fetchone()

    async def _set(self, cur, what: str, values: tuple = ()) -> None:
        await cur.execute(
            sql.SQL("UPDATE {} SET ").format(self._table) + sql.SQL(what), values
        )

    async def record(self, cur, action: str, target: str, detail: dict, by: str):
        await cur.execute(
            sql.SQL(
                "INSERT INTO {} (action, target, detail, changed_by)"
                " VALUES (%s, %s, %s, %s)"
            ).format(self._changes),
            (action, target, Jsonb(detail), by),
        )

    async def ask(self, cur, order: dict, by: str) -> None:
        now = "asked = %s, asked_by = %s, asked_at = clock_timestamp()"
        await self._set(cur, now, (Jsonb(order), by))

    async def done(self, cur) -> None:
        await self._set(cur, "asked = NULL, asked_by = NULL, asked_at = NULL")

    async def result(self, cur, result: dict) -> None:
        await self._set(cur, "result = %s", (Jsonb(result),))

    async def came(self, cur, report: dict) -> dict:
        """Keeps the report. Returns the row as it was before."""
        row = await self.row(cur, lock=True)
        now = "report = %s, reported_at = clock_timestamp()"
        await self._set(cur, now, (Jsonb(report),))
        return row

    async def order(self, cur) -> Optional[dict]:
        """The order for the program, unless nobody came for it in time."""
        row = await self.row(cur)
        now = dt.datetime.now(dt.timezone.utc)
        if row["asked"] and now - row["asked_at"] > FORGET_AFTER:
            await self.done(cur)
            return None
        return row["asked"]


async def shown(pool, row: dict, *also: str) -> Optional[dict]:
    """The order for the screen, with the name of who gave it."""
    if not row["asked"]:
        return None
    names = await tenancy.names_of(pool, {row["asked_by"]})
    said: dict[str, Any] = {k: row["asked"].get(k) for k in ("what", *also)}
    said["by"] = names.get(row["asked_by"]) or row["asked_by"]
    return said | {"at": row["asked_at"].isoformat()}
