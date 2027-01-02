# =============================================================================
# FILE: src/core/audit.py
# PURPOSE:
#   What was changed, by whom and when, across every part of the platform
#   (#275): one page at a time from the view nettrades_audit (migration 0024),
#   the newest first.
#
#   The change records themselves are written by the code that makes a change,
#   in the same transaction. Nothing here writes.
#
#   A page is found through the indexes on the time of each change table, so
#   the last changes of a long history come as quickly as those of a short
#   one. The next page starts after the last row of this one (a cursor), not
#   at a row number, so changes that are made meanwhile don't move the pages.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import datetime as dt
import json
from typing import Optional

from psycopg.rows import dict_row

MAX_LIST = 200

# The parts of the platform that have change records, as in the view.
DOMAINS = (
    "application_key",
    "assistant",
    "audit",
    "backup",
    "connection",
    "conversation",
    "diagnosis",
    "fairness",
    "file",
    "first_page",
    "inference_provider",
    "job",
    "key_files",
    "model",
    "model_rule",
    "node",
    "node_policy",
    "operational_mode",
    "project",
    "review",
    "router_policy",
    "rpc_cluster",
    "service",
    "setting",
    "tenancy",
    "training",
    "update",
    "wireguard",
)


class BadCursor(ValueError):
    """before is not a cursor that page() gave."""


def _cursor(row: dict) -> str:
    place = [row["changed_at"].isoformat(), row["domain"], row["entry"]]
    return base64.urlsafe_b64encode(json.dumps(place).encode()).decode().rstrip("=")


def _place(cursor: str) -> tuple[dt.datetime, str, str]:
    try:
        text = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        at, domain, entry = json.loads(text)
        place = dt.datetime.fromisoformat(at), str(domain), str(entry)
        if place[0].tzinfo is None or "\0" in domain + entry:
            raise ValueError
        return place
    except (ValueError, TypeError):
        raise BadCursor("before must be the next of an earlier page") from None


async def page(
    pool,
    *,
    limit: int = 50,
    before: Optional[str] = None,
    domain: Optional[str] = None,
    target: Optional[str] = None,
    changed_by: Optional[str] = None,
    since: Optional[dt.datetime] = None,
    until: Optional[dt.datetime] = None,
) -> tuple[list[dict], Optional[str]]:
    """(changes, next): up to limit changes, the newest first, and the cursor
    of the next page, or None when there is none."""
    where, values = [], []
    for condition, value in (
        ("domain = %s", domain),
        ("target = %s", target),
        ("changed_by = %s", changed_by),
        ("changed_at >= %s", since),
        ("changed_at < %s", until),
    ):
        if value is not None:
            where.append(condition)
            values.append(value)
    if before is not None:
        at, *_ = place = _place(before)
        # The first condition is for the indexes.
        where += ["changed_at <= %s", "(changed_at, domain, entry) < (%s, %s, %s)"]
        values += [at, *place]
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT domain, entry, action, target, detail, changed_by, changed_at"
                " FROM nettrades_audit"
                + (" WHERE " + " AND ".join(where) if where else "")
                + " ORDER BY changed_at DESC, domain DESC, entry DESC LIMIT %s",
                (*values, limit + 1),
                prepare=False,
            )
            found = await cur.fetchall()
    changes = found[:limit]
    following = _cursor(changes[-1]) if len(found) > limit else None
    for change in changes:
        del change["entry"]
    return changes, following
