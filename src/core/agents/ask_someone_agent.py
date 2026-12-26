# =============================================================================
# FILE: src/core/agents/ask_someone_agent.py
# PURPOSE:
#   Somebody wants a human expert (#238, ADR-039). In this order:
#     1. an expert's answer to a similar question from before (knowledge.py),
#        which is there at once;
#     2. else the model's answer;
#   and under it how to send the question to an expert of the organisation.
#
#   It never sends the question itself. A person decides what a colleague gets
#   to read, for which subject, and whether others may find it: the page asks
#   for that (reviews.py).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import logging

import cluster_store
import knowledge
import placement
import reviews
from agents import asker, common
from tenancy import names_of

_logger = logging.getLogger(__name__)

NOBODY = (
    "*No experts are set up here yet. An administrator can add them under Experts.*"
)


async def _earlier(pool, state: dict) -> str:
    workspace_id = asker.who().workspace_id
    if not workspace_id:
        return ""
    found = await knowledge.search(pool, workspace_id, common.question(state), limit=1)
    if not found:
        return ""
    [f] = found
    names = await names_of(pool, {f["author"]})
    who = names.get(f["author"]) or "An expert"
    return (
        f"{who} answered a similar question on {f['made_at']:%d %B %Y}:\n\n"
        f"> {f['question'].replace(chr(10), chr(10) + '> ')}\n\n{f['answer']}"
    )


async def _how_to_ask(pool) -> str:
    subjects = [f["name"] for f in await reviews.fields(pool, with_counts=True)
                if f["reviewers"]]  # fmt: skip
    if not subjects:
        return NOBODY
    return (
        "*To ask an expert of your organisation, press **🙋 Ask an expert** under"
        f" this answer. Subjects: {', '.join(subjects[:20])}.*"
    )


async def _until_then(state: dict) -> str:
    """The model's own answer. It is told that a person is wanted, so that it
    doesn't offer to be one."""
    return await placement.ask(
        state,
        placement.conversation(state)[:-1]
        + [
            {
                "role": "user",
                "content": f"{common.question(state)}\n\n(Note from the system: they"
                " want a person to help, and are told separately how to reach one."
                " You are an AI model: say so in half a sentence, and never offer to"
                " act as an expert. Then help briefly with what you know, and name"
                " what they should have ready for the expert. Answer in the language"
                " of the message.)",
            }
        ],
    )


async def find(state: dict) -> str:
    earlier, how = "", ""
    try:
        pool = cluster_store.pool()
        earlier = await _earlier(pool, state)
        how = await _how_to_ask(pool)
    except Exception as e:  # the answer of the model is still there
        _logger.warning("the experts' answers can't be read: %s", type(e).__name__)
    text = earlier or await _until_then(state)
    return f"{text}\n\n{how}".strip()


def create_ask_someone_agent():
    return common.graph(find)
