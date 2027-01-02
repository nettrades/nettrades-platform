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
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import secrets
from typing import Any, Optional

from psycopg.rows import dict_row

import server_orders
from server_orders import Conflict, Invalid

ORDERS = ("restart", "start", "stop")
SILENT_AFTER = dt.timedelta(minutes=15)
_desk = server_orders.Desk("nettrades_service_desk")


def _is_report(report: dict) -> bool:
    return all(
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


async def exchange(pool, report: dict) -> dict:
    """Keeps the server's report, and returns its order."""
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
        return {"order": await _desk.order(cur)}
