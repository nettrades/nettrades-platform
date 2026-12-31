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
migration 0022), and key_files.py compares them. There is nothing here that changes them, and nothing that
says where a kit is.

Readers are the admin, operator and auditor roles. The service key also
works; an application key never does.
"""

import datetime as dt

from fastapi import APIRouter, Depends, Request
from psycopg.rows import dict_row

import key_files
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(tags=["key-files"])

_reader = identity_access.require_principal("admin", "operator", "auditor")


@router.get("/recovery-kit", dependencies=[Depends(_reader)])
async def get_recovery_kit(request: Request):
    """When the last recovery kit was made, and whether it is out of date."""
    async with infra_pool(request).connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            found = await key_files.last_kit(cur)
    return {
        k: v.isoformat() if isinstance(v, dt.datetime) else v for k, v in found.items()
    }
