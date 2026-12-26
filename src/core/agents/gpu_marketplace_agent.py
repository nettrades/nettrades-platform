# =============================================================================
# FILE: src/core/agents/gpu_marketplace_agent.py
# PURPOSE:
#   Says how things are with renting and offering GPUs: that comes with the
#   marketplace of the HUB (ADR-037, #292), and what an organisation can do
#   until then. It asks no model, so it promises nothing that isn't there.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

from agents import common

ANSWER = """NETTRADES can't rent or offer GPUs yet. That comes with the marketplace.

Until then, you can use more of your own computers:

- **Add a computer.** Install the NETTRADES Launcher on it, and an administrator lets it join under **Nodes**.
- **Combine several computers** for a model that is too large for one, under **Cluster**."""


async def tell(state: dict) -> str:
    return ANSWER


def create_gpu_marketplace_agent():
    return common.graph(tell)
