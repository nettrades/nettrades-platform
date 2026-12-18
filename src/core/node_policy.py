# =============================================================================
# FILE: src/core/node_policy.py
# PURPOSE:
#   The Coordinator's policy for its NODEs, beyond the operational mode
#   (issue #184, ADR-045 decision 8):
#
#     api_formats         which API formats the NODEs serve from their local
#                         models: chat_completions (OpenAI Chat Completions),
#                         responses (OpenAI Responses), messages (Anthropic
#                         Messages). Nothing is sent to OpenAI or Anthropic:
#                         these are request formats only.
#     mode_lapse_seconds  how long a looser operational mode holds on a NODE
#                         that can't reach the Coordinator.
#
#   Stored in nettrades_infra (migration 0005), one row, with a change
#   record written in the same transaction as each change. The heartbeat
#   answer carries it (for_nodes()); the NODE applies "stricter wins" with
#   its local settings.
#
#   Fail closed: a policy that can't be read is sent as every format off,
#   so a NODE never serves more than the administrator allowed. The NODE's
#   own operational mode fails closed separately (operational_mode.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from psycopg.rows import dict_row

_logger = logging.getLogger(__name__)

FORMATS = ("chat_completions", "responses", "messages")
LAPSE_MIN, LAPSE_MAX, LAPSE_DEFAULT = 60, 86400, 900

_pool: Optional[Any] = None


def configure(pool) -> None:
    """Set the nettrades_infra pool for_nodes() reads; None to unset."""
    global _pool
    _pool = pool


def strictest() -> dict:
    """Every format off: what the NODEs get while the policy is unreadable."""
    return {
        "api_formats": {f: False for f in FORMATS},
        "mode_lapse_seconds": LAPSE_DEFAULT,
    }


def validate(policy: Any) -> dict:
    """The policy, checked: exactly the known formats, each a bool, and a
    lapse time in range. Raises ValueError otherwise."""
    if not isinstance(policy, dict) or set(policy) != {
        "api_formats",
        "mode_lapse_seconds",
    }:
        raise ValueError("policy needs exactly api_formats and mode_lapse_seconds")
    formats = policy["api_formats"]
    if not isinstance(formats, dict) or set(formats) != set(FORMATS):
        raise ValueError(f"api_formats needs exactly {', '.join(FORMATS)}")
    if not all(isinstance(formats[f], bool) for f in FORMATS):
        raise ValueError("each API format is true or false")
    lapse = policy["mode_lapse_seconds"]
    if (
        isinstance(lapse, bool)
        or not isinstance(lapse, int)
        or not LAPSE_MIN <= lapse <= LAPSE_MAX
    ):
        raise ValueError(
            f"mode_lapse_seconds must be a whole number from {LAPSE_MIN} to {LAPSE_MAX}"
        )
    return {
        "api_formats": {f: formats[f] for f in FORMATS},
        "mode_lapse_seconds": lapse,
    }


def _from_row(row: dict) -> dict:
    return {
        "api_formats": {f: bool(row[f]) for f in FORMATS},
        "mode_lapse_seconds": int(row["mode_lapse_seconds"]),
        "changed_by": row.get("changed_by", ""),
        "changed_at": row.get("changed_at"),
    }


_SELECT = (
    "SELECT chat_completions, responses, messages, mode_lapse_seconds,"
    " changed_by, changed_at FROM nettrades_node_policy WHERE id = 1"
)


async def read(pool) -> dict:
    """The stored policy with changed_by and changed_at. Raises if unreadable."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_SELECT)
            row = await cur.fetchone()
    if row is None:
        return {
            "api_formats": {
                "chat_completions": True,
                "responses": False,
                "messages": False,
            },
            "mode_lapse_seconds": LAPSE_DEFAULT,
            "changed_by": "",
            "changed_at": None,
        }
    return _from_row(row)


async def for_nodes() -> dict:
    """The policy for the heartbeat answer; the strictest if unreadable."""
    if _pool is None:
        return strictest()
    try:
        p = await read(_pool)
    except Exception as e:  # fail closed on any read problem
        _logger.error("NODE policy unreadable, sending every API format off: %s", e)
        return strictest()
    return {
        "api_formats": p["api_formats"],
        "mode_lapse_seconds": p["mode_lapse_seconds"],
    }


async def set_policy(pool, policy: Any, *, changed_by: str) -> dict:
    """Store a new policy and its change record in one transaction.

    Raises ValueError for a bad policy and psycopg.Error if it could not be
    saved; in both cases the previous policy stays in force.
    """
    new = validate(policy)
    f = new["api_formats"]
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(_SELECT + " FOR UPDATE")
                prev = await cur.fetchone()
                await cur.execute(
                    "INSERT INTO nettrades_node_policy (id, chat_completions, responses,"
                    " messages, mode_lapse_seconds, changed_by, changed_at)"
                    " VALUES (1, %s, %s, %s, %s, %s, now())"
                    " ON CONFLICT (id) DO UPDATE SET"
                    " chat_completions = EXCLUDED.chat_completions,"
                    " responses = EXCLUDED.responses, messages = EXCLUDED.messages,"
                    " mode_lapse_seconds = EXCLUDED.mode_lapse_seconds,"
                    " changed_by = EXCLUDED.changed_by, changed_at = EXCLUDED.changed_at"
                    " RETURNING chat_completions, responses, messages, mode_lapse_seconds,"
                    " changed_by, changed_at",
                    (
                        f["chat_completions"],
                        f["responses"],
                        f["messages"],
                        new["mode_lapse_seconds"],
                        changed_by,
                    ),
                )
                row = await cur.fetchone()
                previous = _from_row(prev) if prev else strictest()
                previous.pop("changed_by", None)
                previous.pop("changed_at", None)
                await cur.execute(
                    "INSERT INTO nettrades_node_policy_change (previous, policy, changed_by)"
                    " VALUES (%s, %s, %s)",
                    (json.dumps(previous), json.dumps(new), changed_by),
                )
    _logger.warning("NODE policy changed by %s: %s", changed_by, new)
    return _from_row(row)
