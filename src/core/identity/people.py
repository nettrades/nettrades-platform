# =============================================================================
# FILE: src/core/identity/people.py
# PURPOSE:
#   Find a person of the organisation, for the screens of an administrator:
#
#       found = await people.find(pool, "ada")      # Ada Lovelace, ada@...
#
#   By the start of any word of the name, or of the address the person was
#   invited with (the indexes of migration 0028).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import re

from psycopg.rows import dict_row

MAX_FOUND = 50

_WORD = re.compile(r"[^\W_]+")

# The names and the addresses are searched apart, so that each uses its index.
_FOUND = (
    "WITH found AS ("
    "SELECT principal_id FROM nettrades_principal WHERE kind = 'user'"
    " AND %(words)s <> ''"
    " AND to_tsvector('simple', display_name) @@ to_tsquery('simple', %(words)s)"
    " UNION SELECT accepted_by FROM nettrades_invitation"
    " WHERE accepted_by IS NOT NULL AND email LIKE %(address)s)"
    " SELECT principal_id FROM nettrades_principal JOIN found USING (principal_id)"
    " WHERE disabled_at IS NULL"
)
_ALL = (
    "SELECT principal_id FROM nettrades_principal"
    " WHERE kind = 'user' AND disabled_at IS NULL"
)


async def find(pool, text: str = "", limit: int = 20) -> list[dict]:
    """Up to limit people who are active, by name. "" gives the first ones."""
    text = text.strip().lower()[:200]
    limit = max(1, min(limit, MAX_FOUND))
    # Only letters and digits get into the question: "ada:* & lov:*".
    words = " & ".join(f"{w}:*" for w in _WORD.findall(text))
    address = re.sub(r"([\\%_])", r"\\\1", text) + "%"
    order = ' ORDER BY lower(display_name) COLLATE "C", principal_id LIMIT %(limit)s'
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"WITH picked AS ({(_FOUND if text else _ALL)}{order})"
            " SELECT p.principal_id, p.display_name AS name,"
            " (SELECT email FROM nettrades_invitation i"
            " WHERE i.accepted_by = p.principal_id"
            " ORDER BY i.accepted_at DESC LIMIT 1) AS email"
            " FROM picked JOIN nettrades_principal p USING (principal_id)"
            ' ORDER BY lower(p.display_name) COLLATE "C", p.principal_id',
            {"words": words, "address": address, "limit": limit},
            prepare=False,
        )
        return await cur.fetchall()
