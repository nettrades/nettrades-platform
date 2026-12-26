# =============================================================================
# FILE: src/core/agents/good_answer_agent.py
# PURPOSE:
#   Somebody praises an answer in words. A rating belongs to one answer and one
#   person, and the page gives it with one press (ratings.py, #238), so the
#   agent says where. It rates nothing itself: which answer was meant, and
#   whether it was meant as a rating, would be a guess.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

from agents import common

ANSWER = (
    "Thank you! Press 👍 under the answer that helped you, or 👎 when one didn't."
    " Your organisation sees from that which model answers well, and nobody sees"
    " your question."
)


async def tell(state: dict) -> str:
    return ANSWER


def create_good_answer_agent():
    return common.graph(tell)
