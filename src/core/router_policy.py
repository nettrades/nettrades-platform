# =============================================================================
# FILE: src/core/router_policy.py
# PURPOSE:
#   How the administrator wants requests routed (#435, ADR-045 decisions 3
#   and 9). These are preferences: they order the engines a request may use
#   and never add one. What a request may use is decided first, by the
#   operational mode, the data class and the registry (placement.py).
#
#     failover        try the next engine when one fails before it has sent
#                     anything. On by default. An answer that has begun is
#                     never started again on another engine.
#     max_attempts    how many engines one request may try, the first one
#                     included: 1 to 5, 3 by default.
#     wait_target_ms  how long the first token may take before other engines
#                     come first: 100 ms to 60 s, 2 s by default. A NODE
#                     whose expected time is above it no longer goes before
#                     the registered engines, and the model "auto" moves on
#                     to the next model in the list.
#     first_token_limit_seconds
#                     how long an engine may take to begin a streamed answer
#                     while another engine is left to try: 1 to 600 s, 60 s
#                     by default. The last engine has no such limit.
#     auto_models     the models the name "auto" stands for, the best first.
#                     Each entry: model; images (it can read pictures); tools
#                     (it can call tools); context_tokens (the longest
#                     conversation it takes, null = not checked). An empty
#                     list: "auto" is the default model.
#
#   Stored in nettrades_infra (migration 0017), one row, with a change record
#   written in the same transaction as each change. current() is what routing
#   uses: the policy as last read, kept in memory and refreshed in the
#   background (placement.refresh), so a request never waits for the
#   database. A read that began before a change made here can't undo it. Until
#   the policy was read once, and in a service without a database, the
#   defaults apply; they allow nothing that the limits above don't.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Optional

from psycopg.rows import dict_row

_logger = logging.getLogger(__name__)

AUTO = "auto"  # the model name that asks for a choice

ATTEMPTS_MIN, ATTEMPTS_MAX, ATTEMPTS_DEFAULT = 1, 5, 3
WAIT_MIN_MS, WAIT_MAX_MS, WAIT_DEFAULT_MS = 100, 60_000, 2_000
FIRST_TOKEN_MIN_S, FIRST_TOKEN_MAX_S, FIRST_TOKEN_DEFAULT_S = 1, 600, 60
AUTO_MODELS_MAX = 20
CONTEXT_MIN, CONTEXT_MAX = 512, 100_000_000

DEFAULTS = {
    "failover": True,
    "max_attempts": ATTEMPTS_DEFAULT,
    "wait_target_ms": WAIT_DEFAULT_MS,
    "first_token_limit_seconds": FIRST_TOKEN_DEFAULT_S,
    "auto_models": [],
}
_ENTRY = {"model", "images", "tools", "context_tokens"}

# The model names a request may use (inference_api.py checks the same).
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")


def _whole(value: Any, low: int, high: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{what} must be a whole number")
    if not low <= value <= high:
        raise ValueError(f"{what} must be from {low} to {high}")
    return value


def validate(policy: Any) -> dict:
    """The policy, checked: exactly the known settings, each in its range.
    Raises ValueError with a message for the administrator otherwise."""
    if not isinstance(policy, dict) or set(policy) != set(DEFAULTS):
        raise ValueError(f"the policy needs exactly {', '.join(DEFAULTS)}")
    if not isinstance(policy["failover"], bool):
        raise ValueError("failover is true or false")
    entries = policy["auto_models"]
    if not isinstance(entries, list) or len(entries) > AUTO_MODELS_MAX:
        raise ValueError(f"auto_models is a list of at most {AUTO_MODELS_MAX} models")
    clean, seen = [], set()
    for e in entries:
        if not isinstance(e, dict) or set(e) != _ENTRY:
            raise ValueError(
                "each entry of auto_models needs exactly " + ", ".join(sorted(_ENTRY))
            )
        name = e["model"]
        if not isinstance(name, str) or not MODEL_NAME.fullmatch(name):
            raise ValueError("auto_models: a model name is not valid")
        if name == AUTO:
            raise ValueError(f"auto_models can't contain {AUTO!r} itself")
        if name in seen:
            raise ValueError(f"auto_models lists {name!r} twice")
        seen.add(name)
        for flag in ("images", "tools"):
            if not isinstance(e[flag], bool):
                raise ValueError(f"auto_models: {flag} is true or false")
        context = e["context_tokens"]
        if context is not None:
            _whole(context, CONTEXT_MIN, CONTEXT_MAX, "auto_models: context_tokens")
        clean.append(
            {
                "model": name,
                "images": e["images"],
                "tools": e["tools"],
                "context_tokens": context,
            }
        )
    return {
        "failover": policy["failover"],
        "max_attempts": _whole(
            policy["max_attempts"], ATTEMPTS_MIN, ATTEMPTS_MAX, "max_attempts"
        ),
        "wait_target_ms": _whole(
            policy["wait_target_ms"], WAIT_MIN_MS, WAIT_MAX_MS, "wait_target_ms"
        ),
        "first_token_limit_seconds": _whole(
            policy["first_token_limit_seconds"],
            FIRST_TOKEN_MIN_S,
            FIRST_TOKEN_MAX_S,
            "first_token_limit_seconds",
        ),
        "auto_models": clean,
    }


# -----------------------------------------------------------------------------
# In memory
# -----------------------------------------------------------------------------
_current: dict = dict(DEFAULTS)
_as_of = 0.0  # time.monotonic(): when the read or the change of it began
_readable = True


def current() -> dict:
    """The policy in force, as last read; the defaults before that."""
    return _current


def _remember(policy: dict, as_of: Optional[float] = None) -> None:
    """Route with the policy as it was at ``as_of`` (None = now), unless a
    later one is known already."""
    global _current, _as_of
    as_of = time.monotonic() if as_of is None else as_of
    if as_of >= _as_of:
        _current, _as_of = {k: policy[k] for k in DEFAULTS}, as_of


def reset() -> None:
    """Back to the defaults: the service stops, or a test starts."""
    global _current, _as_of, _readable
    _current, _as_of, _readable = dict(DEFAULTS), 0.0, True


async def refresh(pool) -> None:
    """Read the policy again. While it can't be read, the last one stays in
    force; the first failure and the recovery are logged, not every try."""
    global _readable
    started = time.monotonic()
    try:
        _remember(await read(pool), started)
    except Exception as e:
        if _readable:
            _logger.error(
                "the routing policy can't be read, the last one stays in force: %s",
                type(e).__name__,
            )
        _readable = False
        return
    if not _readable:
        _logger.info("the routing policy can be read again")
    _readable = True


# -----------------------------------------------------------------------------
# Store
# -----------------------------------------------------------------------------
_COLUMNS = (
    "failover, max_attempts, wait_target_ms, first_token_limit_seconds,"
    " auto_models, changed_by, changed_at"
)
_SELECT = f"SELECT {_COLUMNS} FROM nettrades_router_policy WHERE id = 1"


async def read(pool) -> dict:
    """The stored policy with changed_by and changed_at. Raises if unreadable."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_SELECT)
            row = await cur.fetchone()
    if row is None:
        return {**DEFAULTS, "changed_by": "", "changed_at": None}
    return row


async def set_policy(pool, policy: Any, *, changed_by: str) -> dict:
    """Store a new policy and its change record in one transaction, and use
    it from now on in this process (the others read it within seconds).

    Raises ValueError for a bad policy and psycopg.Error if it could not be
    saved; in both cases the previous policy stays in force.
    """
    new = validate(policy)
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(_SELECT + " FOR UPDATE")
                prev = await cur.fetchone()
                previous = {k: (prev or DEFAULTS)[k] for k in DEFAULTS}
                await cur.execute(
                    "INSERT INTO nettrades_router_policy (id, failover, max_attempts,"
                    " wait_target_ms, first_token_limit_seconds, auto_models,"
                    " changed_by, changed_at)"
                    " VALUES (1, %s, %s, %s, %s, %s, %s, now())"
                    " ON CONFLICT (id) DO UPDATE SET"
                    " failover = EXCLUDED.failover,"
                    " max_attempts = EXCLUDED.max_attempts,"
                    " wait_target_ms = EXCLUDED.wait_target_ms,"
                    " first_token_limit_seconds = EXCLUDED.first_token_limit_seconds,"
                    " auto_models = EXCLUDED.auto_models,"
                    " changed_by = EXCLUDED.changed_by, changed_at = EXCLUDED.changed_at"
                    f" RETURNING {_COLUMNS}",
                    (
                        new["failover"],
                        new["max_attempts"],
                        new["wait_target_ms"],
                        new["first_token_limit_seconds"],
                        json.dumps(new["auto_models"]),
                        changed_by,
                    ),
                )
                row = await cur.fetchone()
                await cur.execute(
                    "INSERT INTO nettrades_router_policy_change (previous, policy,"
                    " changed_by) VALUES (%s, %s, %s)",
                    (json.dumps(previous), json.dumps(new), changed_by),
                )
    _remember(row)
    _logger.warning("routing policy changed by %s: %s", changed_by, new)
    return row
