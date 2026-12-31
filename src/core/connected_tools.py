# -*- coding: utf-8 -*-
# =============================================================================
# FILE: src/core/connected_tools.py
# PURPOSE:
#   The connected business systems as tools for a model that doesn't run on the
#   Coordinator: the one on a person's own computer (#829), and the one behind
#   an AI program that a person connected by MCP (#31).
#
#   The Launcher offers these tools to the model on its NODE, and asks here
#   when the model wants one. An MCP program asks at POST /mcp. Every question
#   is one of a person, in one of their workspaces, and goes the way of every
#   other question to a system (connections.ask): the same rules, the same
#   record. They get the answer and never the address or the credential of a
#   system.
#
#   An administrator allows each of the two by itself, because the answer then
#   is on a person's computer (connections.on_computers), or with a program that
#   can pass it on to the AI service it uses (mcp.connected_systems). That is
#   looked up for each question, so switching it off counts at once, also in the
#   middle of an answer.
#
#   use() only reads. The tools that change something are offered only to a
#   Launcher that can show a change to its person, and they only propose:
#   connected_changes.py makes the change after the person's yes (#293).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import json

import agent_stop
import connections
import settings
from agents.common import as_data

ALLOWED = "connections.on_computers"
FOR_PROGRAMS = "mcp.connected_systems"
# As much as the NODE's own tool gives of a file at once: a model on a person's
# computer can hold less than one on a server.
MAX_TEXT = 12_000
_TYPES = {
    "str": {"type": "string"},
    "int": {"type": "integer"},
    "bool": {"type": "boolean"},
    "float": {"type": "number"},
    "date": {"type": "string", "format": "date"},
}


class NotAllowed(Exception):
    """An administrator hasn't allowed this."""


class NoSuchTool(Exception):
    """There is none with this name for this person, in this workspace."""


def _name(capability: str) -> str:
    """crm.leads.search -> crm_leads_search: a name of a tool has no dots."""
    return capability.replace(".", "_")


async def _by_name(
    pool, workspace_id: str, to_change: bool = False
) -> dict[str, tuple[str, list[str]]]:
    """Tool -> (capability, the titles of the systems that have it)."""
    found = await connections.offered(
        pool, workspace_id=workspace_id, to_change=to_change
    )
    return {_name(c): (c, titles) for c, titles in sorted(found.items())}


async def allowed(pool, switch: str = ALLOWED) -> bool:
    return bool(await settings.value(pool, switch))


async def change_of(pool, tool: str, workspace_id: str) -> str:
    """The capability behind a tool that proposes a change."""
    if not await allowed(pool):
        raise NotAllowed
    capability, _ = (await _by_name(pool, workspace_id, True)).get(tool, (None, None))
    if capability is None:
        raise NoSuchTool
    return capability


def _to_change(name: str, titles: list[str], known: dict) -> dict:
    """The tool that proposes a change."""
    return {
        "name": name,
        "title": known["about"],
        "systems": titles,
        "changes": True,
        "description": f"{known['about']}, in {', '.join(titles)}. It changes"
        " nothing by itself: the person sees exactly what would change, and has to"
        " allow it. Use it only when the person asks for it. IDs come from a"
        " search in the same system.",
        "parameters": {
            "type": "object",
            "properties": {k: _TYPES[t] for k, t in known["takes"].items()}
            | {"system": {"type": "string", "enum": titles}},
            "required": known["needs"] + ["system"] * (len(titles) > 1),
            "additionalProperties": False,
        },
    }


async def names(pool, workspace_id: str, *, switch: str = ALLOWED) -> set[str]:
    """The tools that a person may use now, without asking the gateway."""
    if not await allowed(pool, switch):
        return set()
    return set(await _by_name(pool, workspace_id))


async def offered(
    pool, workspace_id: str, *, switch: str = ALLOWED, to_change: bool = False
) -> list[dict]:
    """The tools of a person, with what a model needs to know to use them.
    to_change: also those that propose a change, for a program that shows it.
    Raises NotAllowed, connections.Unavailable when the gateway is away, and
    agent_stop.Stopped while an administrator has stopped the agents."""
    if not await allowed(pool, switch):
        raise NotAllowed
    if await agent_stop.in_force(pool):
        raise agent_stop.Stopped
    mine = await _by_name(pool, workspace_id)
    changing = await _by_name(pool, workspace_id, True) if to_change else {}
    if not mine and not changing:
        return []
    can, problem = await connections.what_can_be_asked()
    if problem:
        raise connections.Unavailable(problem)
    tools = []
    for name, (capability, titles) in mine.items():
        known = can["capabilities"].get(capability)
        if known is None:  # the gateway is of another version
            continue
        schemas = known.get("schemas", {})
        takes = {k: schemas.get(k) or _TYPES[t] for k, t in known["takes"].items()}
        gives = ", ".join(known["returns"]) or "the columns that you ask for"
        takes["limit"] = {"type": "integer", "minimum": 1, "maximum": 100}
        tools.append(
            {
                "name": name,
                "title": known["about"],
                "systems": titles,
                "description": f"{known['about']}, from {', '.join(titles)}."
                f" Gives: {gives}. It only reads.",
                "parameters": {
                    "type": "object",
                    "properties": takes,
                    "additionalProperties": False,
                },
            }
        )
    for name, (capability, titles) in changing.items():
        known = can["capabilities"].get(capability)
        if known is not None and known.get("changes"):
            tools.append(_to_change(name, titles, known))
    return tools


def _within(answers: list[dict]) -> tuple[list[dict], bool]:
    """As many rows as fit into MAX_TEXT, a row of each system in turn, so that
    a system with much to say doesn't take the place of another. And whether
    all are there."""
    kept: list[dict] = [{"system": a["title"], "rows": []} for a in answers]
    left, whole = MAX_TEXT, True
    for turn in range(max((len(a["rows"]) for a in answers), default=0)):
        for a, k in zip(answers, kept):
            if turn >= len(a["rows"]):
                continue
            row = a["rows"][turn]
            size = len(json.dumps(row, ensure_ascii=False, default=str))
            if size > left:
                whole = False
                continue
            left -= size
            k["rows"].append(row)
    return kept, whole


async def use(
    pool,
    tool: str,
    arguments: dict,
    *,
    workspace_id: str,
    person: str,
    switch: str = ALLOWED,
) -> dict:
    """What the systems answer: {text, systems, records}. text is for the model:
    it says what is missing, and that the rest is information. Raises
    NotAllowed, NoSuchTool, connections.Unavailable, and agent_stop.Stopped."""
    if not await allowed(pool, switch):
        raise NotAllowed
    capability, _ = (await _by_name(pool, workspace_id)).get(tool, (None, None))
    if capability is None:
        raise NoSuchTool
    try:
        said = await connections.ask(
            pool,
            capability,
            arguments,
            workspace_id=workspace_id,
            asked_by=person,
            person=person,
        )
    except connections.NotConnected:  # switched off a moment ago
        raise NoSuchTool from None
    kept, whole = _within(said["answers"])
    text = [as_data(kept)] if said["answers"] else []
    if not whole:
        text.append(
            "There is more than fits here. Ask for something more specific, or"
            " for fewer with limit."
        )
    elif any(a["more"] for a in said["answers"]):
        text.append("There are more than these. Ask for something more specific.")
    text += [f"No answer from {f['title']}: {f['message']}" for f in said["failed"]]
    return {
        "text": "\n".join(text),
        "systems": [a["title"] for a in said["answers"]],
        "failed": [f["title"] for f in said["failed"]],
        "records": sum(len(k["rows"]) for k in kept),
    }
