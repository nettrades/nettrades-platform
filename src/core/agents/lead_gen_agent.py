# =============================================================================
# FILE: src/core/agents/lead_gen_agent.py
# PURPOSE:
#   Looks at the open sales leads in the connected business system: which to
#   talk to first, why, and what to do next. A proposal: it adds and changes
#   nothing there, and it makes up no lead.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import re

import placement
from agents import common

CAPABILITY = "crm.leads.search"
MAX_LEADS = 50


async def _about(state: dict) -> str:
    """The words to look for, when the person asks about certain leads."""
    asked = common.question(state)
    reply = await placement.ask(
        dict(state),
        f'Message:\n"""\n{asked[-2000:]}\n"""\n\n'
        "The message is about sales leads. Which product, customer or topic does"
        " it name? Reply with that one word or name as it is written there. If it"
        " asks about leads in general, reply ALL.",
        common.ONE_WORD,
    )
    word = reply.strip().strip("\"'`*.")
    if word == "ALL" or not 1 < len(word) <= 100:
        return ""
    # Only what the person has written themselves, and not as a part of a word.
    own = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", asked, re.IGNORECASE)
    return word if own else ""


def _worth(lead: dict) -> float:
    """What a lead brings in on average: its revenue times its probability,
    which systems give in percent."""
    return (lead.get("expected_revenue") or 0) * (lead.get("probability") or 0) / 100


def _in_order(found: list) -> list:
    """The leads for the prompt, the most promising first. Computed here,
    because models are bad at sorting numbers."""
    return [
        {k: v for k, v in lead.items() if v is not None}
        | {"weighted_revenue": round(_worth(lead))}
        for lead in sorted(found, key=_worth, reverse=True)
    ]


async def propose(state: dict) -> str:
    # Whether there is a system at all comes first: it costs no model.
    systems = await common.read(CAPABILITY, {"open_only": True, "limit": MAX_LEADS})
    word = await _about(state) if any(f.rows for f in systems) else ""
    if word:
        chosen = await common.read(
            CAPABILITY, {"open_only": True, "limit": MAX_LEADS, "text": word}
        )
        systems = chosen if any(f.rows for f in chosen) else systems
    systems = [f for f in systems if f.rows]
    if not systems:
        raise common.Say("There are no open leads.")
    leads = {f.title: _in_order(f.rows) for f in systems}
    reply = await placement.ask(
        state,
        f"{common.as_data(leads)}\n\nSomebody in sales asks:\n"
        f'"""\n{common.question(state)}\n"""\n\n'
        "The leads are sorted by weighted_revenue, the expected revenue times the"
        " probability, highest first. Answer with these leads only, and never"
        " make one up. Unless something"
        " else is asked, name the five to talk to first, why, and the next step"
        " for each. Answer in the language of the question.",
        {"temperature": 0.2},
    )
    newest = (
        f" Only the newest {MAX_LEADS} were looked at."
        if any(f.more for f in systems)
        else ""
    )
    title = " or ".join(leads)
    return f"{reply}\n\n{common.PROPOSAL.format(title=title)[:-1]}{newest}*"


def create_lead_gen_agent():
    return common.graph(propose)
