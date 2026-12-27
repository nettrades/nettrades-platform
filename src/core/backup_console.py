# =============================================================================
# FILE: src/core/backup_console.py
# PURPOSE:
#   Where the server's backup program and the administration meet (#636).
#   scripts/backup-console.py starts this in the Coordinator's container once a
#   minute, with its report on standard input, and reads its order from standard
#   output, both as JSON. What they mean: backups.py.
#
# USAGE:   python backup_console.py < report.json
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import json
import os
import sys

from psycopg_pool import AsyncConnectionPool

import backups
import db


async def exchange(raw: bytes) -> dict:
    report = backups.read_report(raw)
    url = db.with_password(os.environ["INFRA_DATABASE_URL"])
    async with AsyncConnectionPool(
        url, min_size=1, max_size=1, open=False, timeout=20
    ) as pool:
        return await backups.exchange(pool, report)


def main() -> int:
    try:
        answer = asyncio.run(exchange(sys.stdin.buffer.read(backups.MAX_REPORT + 1)))
    except backups.Invalid as e:
        print(f"backup_console: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # the type only: a message can hold an address
        print(f"backup_console: {type(e).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
