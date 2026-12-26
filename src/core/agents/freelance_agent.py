# =============================================================================
# FILE: src/core/agents/freelance_agent.py
# PURPOSE:
#   Describes who a project needs: skills, tasks, what to ask, and a text to
#   publish. The project comes from the connected business system.
#
#   It doesn't search for people. That needs profiles of freelancers, which
#   come with the marketplace of the HUB (ADR-037).
#
#   state["project_id"], from a program, names the project; from the chat, the
#   agent finds it by what the person says.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import placement
from agents import common

NO_SEARCH = "NETTRADES doesn't search for freelancers yet."


async def describe(state: dict) -> str:
    try:
        system, project = await common.choose(
            state, "project", "projects.search", state.get("project_id")
        )
    except common.Without as e:
        raise common.Without(f"{e}\n\n*{NO_SEARCH}*") from None
    reply = await placement.ask(
        state,
        f"{common.as_data(project)}\n\nSomebody who runs this project asks:\n"
        f'"""\n{common.question(state)}\n"""\n\n'
        "Describe the freelancer that the project needs: the skills, the tasks,"
        " five questions to ask in a first talk, and a short text to publish."
        " Leave the customer's name out of that text. Mark what the data doesn't"
        " say as open instead of making it up. Answer in the language of the"
        " question.",
        {"temperature": 0.2},
    )
    return (
        f"**{project['name']}**\n\n{reply}\n\n"
        f"{common.PROPOSAL.format(title=system.title)[:-1]} {NO_SEARCH}*"
    )


def create_freelance_agent():
    return common.graph(describe)
