# =============================================================================
# FILE: src/core/server_console.py
# PURPOSE:
#   Where the programs of the server and the administration meet (#636, #617,
#   #626, #778, #624, #893, #945).
#   scripts/backup-console.py, model-console.py, service-console.py,
#   wireguard-console.py, keycloak-mail-console.py and training-console.py start this in the
#   Coordinator's container once a minute, with a report on standard input, and
#   read the answer from standard output, both as JSON. What they mean:
#   backups.py, model_store.py, service_desk.py, wireguard_peers.py,
#   keycloak_mail.py and training.py. service-console.py also brings the support file, which is
#   for support_files.py.
#
# USAGE:   python server_console.py backups|models|services|wireguard|
#              keycloak-mail|support|training < report.json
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
import keycloak_mail
import model_store
import server_orders
import service_desk
import support_files
import training
import wireguard_peers

PARTS = {
    "backups": backups,
    "models": model_store,
    "services": service_desk,
    "wireguard": wireguard_peers,
    "keycloak-mail": keycloak_mail,
    "support": support_files,
    "training": training,
}


async def exchange(part, raw: bytes) -> dict:
    report = part.read_report(raw)
    url = db.with_password(os.environ["INFRA_DATABASE_URL"])
    async with AsyncConnectionPool(
        url, min_size=1, max_size=1, open=False, timeout=20
    ) as pool:
        return await part.exchange(pool, report)


def main(args: list[str]) -> int:
    part = PARTS.get(args[0]) if len(args) == 1 else None
    if part is None:
        print("server_console: name one of " + ", ".join(PARTS), file=sys.stderr)
        return 2
    try:
        most = getattr(part, "MAX_REPORT", server_orders.MAX_REPORT)
        raw = sys.stdin.buffer.read(most + 1)
        answer = asyncio.run(exchange(part, raw))
    except server_orders.Invalid as e:
        print(f"server_console: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # the type only: a message can hold an address
        print(f"server_console: {type(e).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
