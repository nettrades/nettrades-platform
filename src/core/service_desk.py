# =============================================================================
# FILE: src/core/service_desk.py
# PURPOSE:
#   The services of the Coordinator's server, for its administrator (#778), on
#   the tables of migration 0054: how each one is, and restart, start or stop
#   one.
#
#   WHO DOES WHAT. Who can speak to Docker can do everything on the server, so
#   the Coordinator can't. scripts/service-console.py runs on the server and
#   comes for the orders (server_orders.py). Its report says for each service
#   what can be asked for ("may"), and it looks again before it does it.
#
#   THE CHECKS OF THE INSTALLATION (#891) come with the same report. diagnosis.py
#   shows them. They aren't an order: they only read, nobody has to take them
#   back, and a service can be restarted while somebody waits for them. In the
#   same way the answer names a support file that somebody ordered (#893,
#   support_files.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import secrets
from typing import Any, Optional

from psycopg.rows import dict_row

import server_orders
import support_files
from server_orders import Conflict, Invalid

ORDERS = ("restart", "start", "stop")
CHECK_OUTCOMES = ("warn", "fail", "unknown")
# Longer than that nobody waits for the checks: the program may be an older one.
CHECKS_AT_MOST = dt.timedelta(minutes=10)
SILENT_AFTER = dt.timedelta(minutes=15)
_desk = server_orders.Desk("nettrades_service_desk")


def _are_checks(checks: Any) -> bool:
    """None: there are none yet, or the program is an older one."""
    return checks is None or (
        dt.datetime.fromisoformat(checks["at"]).tzinfo is not None
        and isinstance(checks["complete"], bool)
        and isinstance(checks["passed"], int)
        and all(
            f["outcome"] in CHECK_OUTCOMES
            and isinstance(f["text"], str)
            and isinstance(f["todo"], str)
            for f in checks["found"]
        )
    )


def _is_report(report: dict) -> bool:
    return _are_checks(report.get("checks")) and all(
        isinstance(s["service"], str)
        and isinstance(s["state"], str)
        and isinstance(s["health"], str)
        and isinstance(s["may"], list)
        for s in report["services"]
    )


def read_report(raw: bytes) -> dict:
    return server_orders.read_report(raw, "service-console.py", _is_report)


async def overview(pool) -> dict:
    """Everything the screen shows."""
    async with pool.connection() as conn:
        row = await _desk.row(conn.cursor(row_factory=dict_row))
    at = row["reported_at"]
    now = dt.datetime.now(dt.timezone.utc)
    return {
        "server": row["report"] is not None,
        "silent": at is not None and now - at > SILENT_AFTER,
        "reported_at": at and at.isoformat(),
        "services": (row["report"] or {}).get("services", []),
        "result": row["result"],
        "asked": await server_orders.shown(pool, row, "service"),
    }


async def ask(
    pool, what: Any, *, service: Any, changed_by: str, check: Optional[str] = None
) -> None:
    """The order for the server's next visit. check: for which result on the
    page Diagnosis somebody gave it (diagnosis.py)."""
    if what not in ORDERS:
        raise Invalid("what must be one of: " + ", ".join(ORDERS))
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.row(cur, lock=True)
        if row["report"] is None:
            raise Conflict("the program of the server hasn't come yet")
        if row["asked"]:
            raise Conflict("the server has an order already")
        has = next(
            (s for s in row["report"]["services"] if s["service"] == service), None
        )
        if has is None:
            raise Invalid("this service isn't on the server")
        if what not in has["may"]:
            stays = what == "stop" and "restart" in has["may"]
            raise Conflict(
                "without this service nobody could start it again"
                if stays
                else f"this service can't be asked to {what} now"
            )
        order = {"id": secrets.token_hex(8), "what": what, "service": service}
        why = {"check": check} if check else {}
        await _desk.ask(cur, order | why, changed_by)
        await _desk.record(cur, what, service, why, changed_by)


async def take_back(pool, *, changed_by: str) -> None:
    """Takes back an order that the server hasn't come for."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.row(cur, lock=True)
        if not row["asked"]:
            raise Conflict("there is no order")
        order = row["asked"]
        detail = {"order": order["what"]}
        await _desk.record(cur, "take_back", order["service"], detail, changed_by)
        await _desk.done(cur)


async def checks(pool) -> tuple[Optional[dict], bool]:
    """(what the checks of the installation found, or None; whether somebody
    waits for new ones)"""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT report->'checks' AS checks,"
            " coalesce(checks_asked_at > now() - %s, false) AS waits"
            " FROM nettrades_service_desk",
            (CHECKS_AT_MOST,),
        )
        row = await cur.fetchone()
    return row["checks"], row["waits"]


async def ask_for_checks(pool) -> None:
    """The server runs them with its next visit, once for everybody who asked.
    Nobody waits for a server that doesn't come."""
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE nettrades_service_desk SET checks_asked_at = now()"
            " WHERE reported_at > now() - %s",
            (SILENT_AFTER,),
        )


async def exchange(pool, report: dict) -> dict:
    """Keeps the server's report, and returns its order, whether somebody waits
    for the checks, and which support file is ordered."""
    result = report.pop("result", None)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.came(cur, report)
        if result and row["asked"] and row["asked"]["id"] == result.get("id"):
            order = row["asked"]
            await _desk.result(cur, result)
            # How it went, under the name of who asked for it.
            went = {k: order[k] for k in ("what", "check") if k in order}
            if not result["ok"]:
                went["why"] = str(result.get("code"))[:40]
            action = "done" if result["ok"] else "not_done"
            await _desk.record(cur, action, order["service"], went, row["asked_by"])
            await _desk.done(cur)
        # New ones have come, so nobody waits any more.
        had, has = (row["report"] or {}).get("checks"), report.get("checks")
        new = has is not None and has["at"] != (had or {}).get("at")
        if new:
            await cur.execute(
                "UPDATE nettrades_service_desk SET checks_asked_at = NULL"
            )
        waits = row["checks_asked_at"] is not None and not new
        return {
            "order": await _desk.order(cur),
            "check": waits,
            "support": await support_files.wanted(cur),
        }
