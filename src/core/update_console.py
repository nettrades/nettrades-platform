# =============================================================================
# FILE: src/core/update_console.py
# PURPOSE:
#   Where the updater on the server and the administration meet (#602). The
#   updater starts this in the Coordinator's container every few minutes, with
#   its report on standard input, and reads the administrator's choices from
#   standard output, both as JSON (nettrades-updater, console.go). What they
#   mean: updates.py.
#
# USAGE:   python update_console.py < report.json
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import json
import os
import sys

from psycopg_pool import AsyncConnectionPool

import db
import updates


async def exchange(raw: bytes) -> dict:
    report = updates.read_report(raw)
    url = db.with_password(os.environ["INFRA_DATABASE_URL"])
    async with AsyncConnectionPool(
        url, min_size=1, max_size=1, open=False, timeout=20
    ) as pool:
        return await updates.exchange(pool, report)


def main() -> int:
    try:
        answer = asyncio.run(exchange(sys.stdin.buffer.read(updates.MAX_REPORT + 1)))
    except updates.Invalid as e:
        print(f"update_console: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # the type only: a message can hold an address
        print(f"update_console: {type(e).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
