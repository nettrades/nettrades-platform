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
#     own_models          which models people may run on their NODE (#616):
#                         any (the default), listed or fixed (one only), with
#                         the models as {name, sha256}. The NODE compares the
#                         SHA-256 of the file, so a name proves nothing.
#
#     agent_tools         whether a model on a NODE may list, read and search
#                         the folders of the computer that the person there
#                         chose (#645). No at first.
#     agent_changes       whether it may also propose changes to text files
#                         there; each one is made only after the person
#                         said yes to it (#645). No at first, and never
#                         without agent_tools.
#     agent_servers       the programs with tools (MCP servers) that people may
#                         add for the assistant on a NODE (#646): each a
#                         command and its arguments, exactly. None at first.
#
#   With it goes the rule for the chats that people save on their NODEs
#   (#644). It is no part of this policy: it comes from the rules for
#   conversations (conversation_rules.py), which have a screen of their own.
#   So do two of the settings (settings.py): whether NETTRADES on these
#   computers updates itself, and how long a new version waits (#321).
#
#   Stored in nettrades_infra (migrations 0005, 0010, 0046 and 0057), one row, with a change
#   record written in the same transaction as each change. The heartbeat
#   answer carries it (for_nodes()); the NODE applies "stricter wins" with
#   its local settings.
#
#   Fail closed: a policy that can't be read is sent as every format off
#   models from the cache only and none that may run, so a NODE never serves
#   or downloads more than the administrator allowed. While the rule for chats can't be
#   read, NODEs remove none. The NODE's
#   own operational mode fails closed separately (operational_mode.py).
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

import agent_stop
import conversation_rules
import settings
import updates

_logger = logging.getLogger(__name__)

FORMATS = ("chat_completions", "responses", "messages")
LAPSE_MIN, LAPSE_MAX, LAPSE_DEFAULT = 60, 86400, 900
# Loosest first; the last is the strictest. The CHECK in migration 0010
# allows exactly these.
MODEL_SOURCES = ("internet", "catalogue", "cache")
MODEL_SOURCE_DEFAULT = "catalogue"
OWN_MODELS = ("any", "listed", "fixed")
OWN_MODELS_MAX = 200
ANY_MODEL = {"choice": "any", "models": []}
# As many programs as one NODE can have, and as many arguments. Every NODE
# gets the list with each heartbeat, so it stays small.
AGENT_SERVERS_MAX = 20
AGENT_SERVER_ARGS_MAX = 100
AGENT_SERVERS_BYTES = 8000
_KEYS = {
    "api_formats",
    "mode_lapse_seconds",
    "model_source",
    "own_models",
    "agent_tools",
    "agent_changes",
    "agent_servers",
}
_CAN_BE_LEFT_OUT = {"own_models", "agent_tools", "agent_changes", "agent_servers"}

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
# While the settings for updates can't be read none is looked for: what the
# administrator chose isn't known. The next heartbeat asks again.
UPDATES_UNREADABLE = {"by_themselves": False, "wait_days": 0, "major": 0}

_pool: Optional[Any] = None
_chats: Optional[tuple[float, dict]] = None  # until when it is used, the rule
_updates: Optional[tuple[float, dict]] = None


def configure(pool) -> None:
    """Set the nettrades_infra pool for_nodes() reads; None to unset."""
    global _pool, _chats, _updates
    _pool, _chats, _updates = pool, None, None


def strictest() -> dict:
    """Every format off, models from the cache only and none that may run:
    what the NODEs get while the policy is unreadable."""
    return {
        "api_formats": {f: False for f in FORMATS},
        "mode_lapse_seconds": LAPSE_DEFAULT,
        "model_source": MODEL_SOURCES[-1],
        "own_models": {"choice": "listed", "models": []},
        "agent_tools": False,
        "agent_changes": False,
        "agent_servers": [],
    }


def _agent_servers(rule: Any) -> list[dict]:
    """The programs with tools that people may add, checked. Raises ValueError."""
    if not isinstance(rule, list) or len(rule) > AGENT_SERVERS_MAX:
        raise ValueError(f"agent_servers is a list of at most {AGENT_SERVERS_MAX}")
    checked: list[dict] = []
    for p in rule:
        if not isinstance(p, dict) or set(p) != {"command", "args"}:
            raise ValueError("each program needs exactly command and args")
        command, args = p["command"], p["args"]
        if not isinstance(args, list) or len(args) > AGENT_SERVER_ARGS_MAX:
            raise ValueError(f"args is a list of at most {AGENT_SERVER_ARGS_MAX}")
        if not all(isinstance(text, str) for text in (command, *args)):
            raise ValueError("a command and its arguments are texts")
        if not command or command != command.strip():
            raise ValueError("a command is a path, or the name of a program")
        if not all(text.isprintable() for text in (command, *args)):
            raise ValueError(f"{command!r}: a command is ordinary text on one line")
        if p in checked:
            raise ValueError(f"{command}: agent_servers lists a program twice")
        checked.append({"command": command, "args": list(args)})
    if len(json.dumps(checked, ensure_ascii=False).encode()) > AGENT_SERVERS_BYTES:
        raise ValueError(
            f"the programs are more than {AGENT_SERVERS_BYTES} bytes together"
        )
    return checked


def _own_models(rule: Any) -> dict:
    """The rule for people's own models, checked. Raises ValueError."""
    if not isinstance(rule, dict) or set(rule) != {"choice", "models"}:
        raise ValueError("own_models needs exactly choice and models")
    choice, models = rule["choice"], rule["models"]
    if choice not in OWN_MODELS:
        raise ValueError(f"choice must be one of {', '.join(OWN_MODELS)}")
    if not isinstance(models, list) or len(models) > OWN_MODELS_MAX:
        raise ValueError(f"models is a list of at most {OWN_MODELS_MAX}")
    checked = []
    for m in models:
        if not isinstance(m, dict) or set(m) != {"name", "sha256"}:
            raise ValueError("each model needs exactly name and sha256")
        name, digest = m["name"], m["sha256"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 200:
            raise ValueError("the name of a model has 1 to 200 characters")
        if not name.isprintable():
            raise ValueError("the name of a model is ordinary text")
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{64}", digest):
            raise ValueError(f"{name.strip()}: sha256 has 64 characters, 0-9 and a-f")
        checked.append({"name": name.strip(), "sha256": digest.lower()})
    if len({m["sha256"] for m in checked}) != len(checked):
        raise ValueError("models lists a file twice")
    if choice == "any" and checked:
        raise ValueError("a list has no meaning while any model may run")
    if choice == "fixed" and len(checked) != 1:
        raise ValueError("choose exactly one model, or a list")
    return {"choice": choice, "models": checked}


def validate(policy: Any) -> dict:
    """The policy, checked: exactly the known formats, each a bool, a lapse
    time in range and one of the model sources. The rule for people's own
    models and the three for the assistant may be left out. Raises ValueError
    otherwise."""
    if not isinstance(policy, dict) or set(policy) | _CAN_BE_LEFT_OUT != _KEYS:
        raise ValueError(
            "policy needs exactly api_formats, mode_lapse_seconds and"
            " model_source, and may have own_models, agent_tools, agent_changes"
            " and agent_servers"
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
    checked = {
        "api_formats": {f: formats[f] for f in FORMATS},
        "mode_lapse_seconds": lapse,
        "model_source": source,
    }
    if policy.get("own_models") is not None:
        checked["own_models"] = _own_models(policy["own_models"])
    for key in ("agent_tools", "agent_changes"):
        if policy.get(key) is not None:
            if not isinstance(policy[key], bool):
                raise ValueError(f"{key} is true or false")
            checked[key] = policy[key]
    if policy.get("agent_servers") is not None:
        checked["agent_servers"] = _agent_servers(policy["agent_servers"])
    return checked


def _from_row(row: dict) -> dict:
    return {
        "api_formats": {f: bool(row[f]) for f in FORMATS},
        "mode_lapse_seconds": int(row["mode_lapse_seconds"]),
        "model_source": row["model_source"],
        "own_models": row["own_models"],
        "agent_tools": row["agent_tools"],
        "agent_changes": row["agent_changes"],
        "agent_servers": row["agent_servers"],
        "changed_by": row.get("changed_by", ""),
        "changed_at": row.get("changed_at"),
    }


_SELECT = (
    "SELECT chat_completions, responses, messages, mode_lapse_seconds,"
    " model_source, own_models, agent_tools, agent_changes, agent_servers,"
    " changed_by, changed_at"
    " FROM nettrades_node_policy WHERE id = 1"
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
            "own_models": ANY_MODEL,
            "agent_tools": False,
            "agent_changes": False,
            "agent_servers": [],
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


async def _rule_for_updates() -> dict:
    global _updates
    now = time.monotonic()
    if _updates is None or now >= _updates[0]:
        if _pool is None:
            return UPDATES_UNREADABLE
        try:
            rule = {
                # They follow this Coordinator to a new major version (ADR-041).
                "major": await updates.installed_major(_pool),
                "by_themselves": bool(
                    await settings.value(_pool, "computers.update_by_themselves")
                ),
                "wait_days": await settings.value(_pool, "computers.update_wait_days"),
            }
        except Exception as e:
            _logger.error("settings for updates unreadable, NODEs wait: %s", e)
            return UPDATES_UNREADABLE
        _updates = (now + CHATS_FOR_SECONDS, rule)
    return _updates[1]


async def for_nodes() -> dict:
    """The policy for the heartbeat answer; the strictest if unreadable.
    A stored model source that isn't one of MODEL_SOURCES (the CHECK makes
    that impossible) is sent as the strictest, never passed through."""
    policy = await _policy_for_nodes()
    if await agent_stop.in_force(_pool):
        # What the administrator chose stays stored for afterwards.
        policy |= {"agent_tools": False, "agent_changes": False, "agent_servers": []}
    return {
        **policy,
        "chats": await _rule_for_chats(),
        "updates": await _rule_for_updates(),
    }


async def _policy_for_nodes() -> dict:
    if _pool is None:
        return strictest()
    try:
        p = await read(_pool)
    except Exception as e:  # fail closed on any read problem
        _logger.error(
            "NODE policy unreadable, sending every API format off, models"
            " from the cache only and none that may run: %s",
            e,
        )
        return strictest()
    source = p["model_source"]
    try:
        own = _own_models(p["own_models"])
    except ValueError as e:  # a later release's: never passed on as it is
        _logger.error("the rule for people's own models can't be used: %s", e)
        own = strictest()["own_models"]
    try:
        servers = _agent_servers(p["agent_servers"])
    except ValueError as e:
        _logger.error("the rule for programs with tools can't be used: %s", e)
        servers = []
    return {
        "api_formats": p["api_formats"],
        "mode_lapse_seconds": p["mode_lapse_seconds"],
        "model_source": source if source in MODEL_SOURCES else MODEL_SOURCES[-1],
        "own_models": own,
        "agent_tools": p["agent_tools"],
        "agent_changes": p["agent_tools"] and p["agent_changes"],
        "agent_servers": servers,
    }


async def set_policy(pool, policy: Any, *, changed_by: str) -> dict:
    """Store a new policy and its change record in one transaction.

    Raises ValueError for a bad policy and psycopg.Error if it could not be
    saved; in both cases the previous policy stays in force. own_models,
    agent_tools, agent_changes and agent_servers stay as they are when they
    are left out; without agent_tools there are no changes either.
    """
    new = validate(policy)
    f = new["api_formats"]
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(_SELECT + " FOR UPDATE")
                prev = await cur.fetchone()
                new.setdefault("own_models", prev["own_models"] if prev else ANY_MODEL)
                new.setdefault("agent_tools", prev["agent_tools"] if prev else False)
                if new.get("agent_changes") and not new["agent_tools"]:
                    raise ValueError(
                        "a model that may not look into folders can't change files"
                    )
                new.setdefault(
                    "agent_changes",
                    bool(prev and prev["agent_changes"] and new["agent_tools"]),
                )
                new.setdefault("agent_servers", prev["agent_servers"] if prev else [])
                await cur.execute(
                    "INSERT INTO nettrades_node_policy (id, chat_completions, responses,"
                    " messages, mode_lapse_seconds, model_source, own_models,"
                    " agent_tools, agent_changes, agent_servers, changed_by, changed_at)"
                    " VALUES (1, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())"
                    " ON CONFLICT (id) DO UPDATE SET"
                    " chat_completions = EXCLUDED.chat_completions,"
                    " responses = EXCLUDED.responses, messages = EXCLUDED.messages,"
                    " mode_lapse_seconds = EXCLUDED.mode_lapse_seconds,"
                    " model_source = EXCLUDED.model_source,"
                    " own_models = EXCLUDED.own_models,"
                    " agent_tools = EXCLUDED.agent_tools,"
                    " agent_changes = EXCLUDED.agent_changes,"
                    " agent_servers = EXCLUDED.agent_servers,"
                    " changed_by = EXCLUDED.changed_by, changed_at = EXCLUDED.changed_at"
                    " RETURNING chat_completions, responses, messages, mode_lapse_seconds,"
                    " model_source, own_models, agent_tools, agent_changes,"
                    " agent_servers, changed_by, changed_at",
                    (
                        f["chat_completions"],
                        f["responses"],
                        f["messages"],
                        new["mode_lapse_seconds"],
                        new["model_source"],
                        json.dumps(new["own_models"]),
                        new["agent_tools"],
                        new["agent_changes"],
                        json.dumps(new["agent_servers"]),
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
