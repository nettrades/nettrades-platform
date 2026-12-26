# =============================================================================
# FILE: src/core/agents/recruitment_agent.py
# PURPOSE:
#   Compares the applicants for an open position with what it needs.
#
#   The position and its applicants come from the connected business system.
#   Applicants come without name, address or photo (the gateway leaves them
#   out), so none of that can lead the model. The answer is a proposal with
#   reasons: a person decides, and nothing is changed anywhere.
#
#   state["job_id"], from a program, names the position; from the chat, the
#   agent finds it by what the person says.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import placement
from agents import common

MAX_APPLICANTS = 50


async def compare(state: dict) -> str:
    system, job = await common.choose(
        state, "open position", "jobs.search", state.get("job_id")
    )
    [found] = await common.read(
        "applicants.search",
        {"job_id": job["id"], "limit": MAX_APPLICANTS},
        connection=system.connection,
    )
    if not found.rows:
        return f"Nobody has applied for {job['name']} in {system.title} yet."
    applicants = [
        {k: v for k, v in row.items() if k != "job" and v is not None}
        for row in found.rows
    ]
    reply = await placement.ask(
        state,
        f"{common.as_data({'position': job, 'applicants': applicants})}\n\n"
        "Somebody who fills this position asks:\n"
        f'"""\n{common.question(state)}\n"""\n\n'
        "Compare the applicants with what the position needs. Name the up to five"
        ' that fit best, each by its id as "Applicant 12", and say why, and what'
        " to ask them. Go only by their skills, degree and the position. When the"
        " data doesn't say enough to compare them, say that instead of guessing."
        " Answer in the language of the question.",
        {"temperature": 0.1},
    )
    newest = f" Only the newest {MAX_APPLICANTS} were compared." if found.more else ""
    return (
        f"**{job['name']}**\n\n{reply}\n\n"
        f"{common.PROPOSAL.format(title=system.title)[:-1]} The applicants are"
        f" compared without their names. A person has to decide.{newest}*"
    )


def create_recruitment_agent():
    return common.graph(compare)
