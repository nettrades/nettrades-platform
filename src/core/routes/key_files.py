# -*- coding: utf-8 -*-
# FILE: src/core/routes/key_files.py
"""Is there a recovery kit, and is it still good? (#240)

  GET /recovery-kit
        state            none      no kit was made yet
                         outdated  a key file changed after the last kit
                         current   the last kit holds the key files as they are
        last_kit_at      when the last kit was made, or null
        last_kit_sha256  of the kit file, to recognise it by, or null
        keys_changed_at  when the key files last changed, or null

The scripts on the Coordinator write the times (scripts/lib/key-files.sh,
migration 0022). There is nothing here that changes them, and nothing that
says where a kit is.

Readers are the admin, operator and auditor roles. The service key also
works; an application key never does.
"""

from fastapi import APIRouter, Depends, Request
from psycopg.rows import dict_row

from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(tags=["key-files"])

_reader = identity_access.require_principal("admin", "operator", "auditor")

_LAST = (
    "SELECT DISTINCT ON (event) event, happened_at, kit_sha256"
    " FROM nettrades_key_file_event ORDER BY event, happened_at DESC"
)


@router.get("/recovery-kit", dependencies=[Depends(_reader)])
async def get_recovery_kit(request: Request):
    """When the last recovery kit was made, and whether it is out of date."""
    async with infra_pool(request).connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_LAST)
            last = {r["event"]: r for r in await cur.fetchall()}
    kit, change = last.get("kit_created"), last.get("keys_changed")
    if kit is None:
        state = "none"
    elif change is not None and change["happened_at"] > kit["happened_at"]:
        state = "outdated"
    else:
        state = "current"
    return {
        "state": state,
        "last_kit_at": kit["happened_at"].isoformat() if kit else None,
        "last_kit_sha256": kit["kit_sha256"] if kit else None,
        "keys_changed_at": change["happened_at"].isoformat() if change else None,
    }
