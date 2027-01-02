# =============================================================================
# FILE: src/core/support_facts.py
# PURPOSE:
#   What the Coordinator puts into the support file (#893), as JSON on standard
#   output. scripts/support-file.py starts it in the Coordinator's container.
#
#   ONLY WHAT IS NAMED HERE: the ID, the outcome and the time of each check of
#   the diagnosis, versions, and the numbers of the last migrations. No texts
#   and no titles, because people of the organisation chose some of them.
#   Something new is left out until somebody adds it here.
#
# USAGE:   python support_facts.py
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import json
import platform
import sys

from psycopg.rows import dict_row

import db
import diagnosis

MIGRATIONS = 10


async def facts(pools) -> dict:
    page = await diagnosis.page(pools)
    async with pools.infra.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute("SELECT current_setting('server_version') AS version")
        postgres = (await cur.fetchone())["version"]
        await cur.execute(
            "SELECT version, applied_at FROM nettrades_schema_migrations"
            " ORDER BY version DESC LIMIT %s",
            (MIGRATIONS,),
        )
        migrations = await cur.fetchall()
    return {
        "checks": [
            {name: check[name] for name in ("id", "outcome", "because", "at")}
            for check in page["checks"]
        ],
        "versions": {"postgres": postgres, "python": platform.python_version()},
        "migrations": [
            {"version": m["version"], "at": m["applied_at"].isoformat()}
            for m in migrations
        ],
    }


async def _main() -> dict:
    pools = await db.open_pools()
    try:
        return await facts(pools)
    finally:
        await pools.infra.close()
        await pools.checkpoints.close()


if __name__ == "__main__":
    try:
        print(json.dumps(asyncio.run(_main())))
    except Exception as e:  # the kind only: a message can hold an address
        sys.exit(f"support_facts: {type(e).__name__}")
