# =============================================================================
# FILE: src/core/key_files.py
# PURPOSE:
#   Is there a recovery kit, and is it still good (#240, #670)? Without one, a
#   backup is of no use on another computer. So this isn't left to somebody
#   looking at a page: once a day a job asks, and the administrators are told,
#   by e-mail too. They are told again after backup.kit_reminder_days, and at
#   once when the key files change, until there is a good kit.
#
#   The scripts on the server write when a kit was made and when a key file
#   changed (scripts/lib/key-files.sh, migration 0022). Where the kit is
#   nobody here knows, so it can't be checked from here that it still exists.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import Optional

from psycopg.rows import dict_row

import jobs
import notifications
import settings

NONE, OUTDATED, CURRENT = "none", "outdated", "current"
LINK = "/admin?tab=backup"
TITLES = {
    NONE: "There is no recovery kit yet",
    OUTDATED: "The recovery kit is out of date",
}
_WHY = {
    NONE: "If this server is lost, its backups can't be opened without one.",
    OUTDATED: "The key files of the server changed after it was made. A backup"
    " from after that may not open with it.",
}
_HOW = (
    " Make one on the server: ./scripts/recovery-kit.sh create. Keep it apart from"
    " the server and its backups, and the passphrase apart from both."
)

_LAST = (
    "SELECT DISTINCT ON (event) event, happened_at, kit_sha256"
    " FROM nettrades_key_file_event ORDER BY event, happened_at DESC"
)


async def last_kit(cur) -> dict:
    """{"state", "last_kit_at", "last_kit_sha256", "keys_changed_at"}; cur
    gives rows as dicts."""
    await cur.execute(_LAST)
    last = {r["event"]: r for r in await cur.fetchall()}
    kit, change = last.get("kit_created"), last.get("keys_changed")
    if kit is None:
        state = NONE
    elif change is not None and change["happened_at"] > kit["happened_at"]:
        state = OUTDATED
    else:
        state = CURRENT
    return {
        "state": state,
        "last_kit_at": kit and kit["happened_at"],
        "last_kit_sha256": kit and kit["kit_sha256"],
        "keys_changed_at": change and change["happened_at"],
    }


# Were the administrators told of this already? Not when a key file has
# changed since: a kit that somebody made meanwhile is out of date again.
_TOLD = """
SELECT 1 FROM nettrades_notification
 WHERE kind = 'security' AND link = %(link)s AND title = %(title)s
   AND created_at > now() - make_interval(days => %(days)s)
   AND created_at >= coalesce((SELECT max(recorded_at) FROM nettrades_key_file_event), created_at)
 LIMIT 1
"""


async def remind(pool) -> Optional[str]:
    """Tell the administrators when there is no good kit. Returns the state
    that they were told of, or None."""
    days = await settings.value(pool, "backup.kit_reminder_days")
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            state = (await last_kit(cur))["state"]
            if state == CURRENT:
                return None
            title = TITLES[state]
            await cur.execute(_TOLD, {"link": LINK, "title": title, "days": days})
            if await cur.fetchone():
                return None
            await notifications.notify(
                cur,
                kind="security",
                severity="warning",
                title=title,
                body=_WHY[state] + _HOW,
                link=LINK,
                roles=("admin",),
            )
    return state


@jobs.job(
    "backup.kit",
    "Reminds administrators until there is a recovery kit that is up to date",
    every=24 * 3600,
    wait_first=True,  # a day to make one
)
async def _remind(work: jobs.Work) -> None:
    await remind(work.pool)
