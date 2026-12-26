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
#     model_source        where the NODEs get models (#310, ADR-048
#                         decision 5): internet (Hugging Face search and the
#                         NETTRADES catalogue), catalogue (the catalogue
#                         only, the default) or cache (the Coordinator's
#                         model cache only, nothing from the internet).
#
#   With it goes the rule for the chats that people save on their NODEs
#   (#644). It is no part of this policy: it comes from the rules for
#   conversations (conversation_rules.py), which have a screen of their own.
#
#   Stored in nettrades_infra (migrations 0005 and 0010), one row, with a change
#   record written in the same transaction as each change. The heartbeat
#   answer carries it (for_nodes()); the NODE applies "stricter wins" with
#   its local settings.
#
#   Fail closed: a policy that can't be read is sent as every format off
#   and models from the cache only, so a NODE never serves or downloads
#   more than the administrator allowed. While the rule for chats can't be
#   read, NODEs remove none. The NODE's
#   own operational mode fails closed separately (operational_mode.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

from psycopg.rows import dict_row

import conversation_rules

_logger = logging.getLogger(__name__)

FORMATS = ("chat_completions", "responses", "messages")
LAPSE_MIN, LAPSE_MAX, LAPSE_DEFAULT = 60, 86400, 900
# Loosest first; the last is the strictest. The CHECK in migration 0010
# allows exactly these.
MODEL_SOURCES = ("internet", "catalogue", "cache")
MODEL_SOURCE_DEFAULT = "catalogue"
_KEYS = {"api_formats", "mode_lapse_seconds", "model_source"}

# What NODEs do with chats while the rule can't be read: a person's delete
# takes a chat off the list, and nothing is removed.
CHATS_UNREADABLE = {
    "keep_days": 0,
    "delete_days": 0,
    "people_delete": "list",
    "unrecorded": False,
    "hold": True,
}
# Every heartbeat of every NODE asks for the rule, so it is read again after
# this many seconds only. A NODE hears of a change with its next heartbeat.
CHATS_FOR_SECONDS = 5.0

_pool: Optional[Any] = None
_chats: Optional[tuple[float, dict]] = None  # until when it is used, the rule


def configure(pool) -> None:
    """Set the nettrades_infra pool for_nodes() reads; None to unset."""
    global _pool, _chats
    _pool, _chats = pool, None


def strictest() -> dict:
    """Every format off and models from the cache only: what the NODEs get
    while the policy is unreadable."""
    return {
        "api_formats": {f: False for f in FORMATS},
        "mode_lapse_seconds": LAPSE_DEFAULT,
        "model_source": MODEL_SOURCES[-1],
    }


def validate(policy: Any) -> dict:
    """The policy, checked: exactly the known formats, each a bool, a lapse
    time in range and one of the model sources. Raises ValueError otherwise."""
    if not isinstance(policy, dict) or set(policy) != _KEYS:
        raise ValueError(
            "policy needs exactly api_formats, mode_lapse_seconds and model_source"
        )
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
    source = policy["model_source"]
    if not isinstance(source, str) or source not in MODEL_SOURCES:
        raise ValueError(f"model_source must be one of {', '.join(MODEL_SOURCES)}")
    return {
        "api_formats": {f: formats[f] for f in FORMATS},
        "mode_lapse_seconds": lapse,
        "model_source": source,
    }


def _from_row(row: dict) -> dict:
    return {
        "api_formats": {f: bool(row[f]) for f in FORMATS},
        "mode_lapse_seconds": int(row["mode_lapse_seconds"]),
        "model_source": row["model_source"],
        "changed_by": row.get("changed_by", ""),
        "changed_at": row.get("changed_at"),
    }


_SELECT = (
    "SELECT chat_completions, responses, messages, mode_lapse_seconds,"
    " model_source, changed_by, changed_at FROM nettrades_node_policy WHERE id = 1"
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
            "model_source": MODEL_SOURCE_DEFAULT,
            "changed_by": "",
            "changed_at": None,
        }
    return _from_row(row)


async def _rule_for_chats() -> dict:
    global _chats
    now = time.monotonic()
    if _chats is None or now >= _chats[0]:
        if _pool is None:
            return CHATS_UNREADABLE
        try:
            rule = await conversation_rules.for_nodes(_pool)
        except Exception as e:  # an old answer isn't used longer: a hold may be new
            _logger.error(
                "rules for conversations unreadable, NODEs remove no chats: %s", e
            )
            return CHATS_UNREADABLE
        _chats = (now + CHATS_FOR_SECONDS, rule)
    return _chats[1]


async def for_nodes() -> dict:
    """The policy for the heartbeat answer; the strictest if unreadable.
    A stored model source that isn't one of MODEL_SOURCES (the CHECK makes
    that impossible) is sent as the strictest, never passed through."""
    return {**(await _policy_for_nodes()), "chats": await _rule_for_chats()}


async def _policy_for_nodes() -> dict:
    if _pool is None:
        return strictest()
    try:
        p = await read(_pool)
    except Exception as e:  # fail closed on any read problem
        _logger.error(
            "NODE policy unreadable, sending every API format off and"
            " models from the cache only: %s",
            e,
        )
        return strictest()
    source = p["model_source"]
    return {
        "api_formats": p["api_formats"],
        "mode_lapse_seconds": p["mode_lapse_seconds"],
        "model_source": source if source in MODEL_SOURCES else MODEL_SOURCES[-1],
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
                    " messages, mode_lapse_seconds, model_source, changed_by, changed_at)"
                    " VALUES (1, %s, %s, %s, %s, %s, %s, now())"
                    " ON CONFLICT (id) DO UPDATE SET"
                    " chat_completions = EXCLUDED.chat_completions,"
                    " responses = EXCLUDED.responses, messages = EXCLUDED.messages,"
                    " mode_lapse_seconds = EXCLUDED.mode_lapse_seconds,"
                    " model_source = EXCLUDED.model_source,"
                    " changed_by = EXCLUDED.changed_by, changed_at = EXCLUDED.changed_at"
                    " RETURNING chat_completions, responses, messages, mode_lapse_seconds,"
                    " model_source, changed_by, changed_at",
                    (
                        f["chat_completions"],
                        f["responses"],
                        f["messages"],
                        new["mode_lapse_seconds"],
                        new["model_source"],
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
