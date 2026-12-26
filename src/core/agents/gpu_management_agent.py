# =============================================================================
# FILE: src/core/agents/gpu_management_agent.py
# PURPOSE:
#   The state of the organisation's computers and clusters, and what to do about
#   it, for administrators and operators. The facts are the Coordinator's own:
#   the health monitor and the clusters (node_health.py, cluster_store.py).
#
#   The facts come first and are written without a model, so they are right and
#   also there when the computers that run the models are away. The advice under
#   them is the model's.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import logging

import cluster_store
import placement
from agents import asker, common
from identity.access import has_role
from node_health import get_health_monitor

_logger = logging.getLogger(__name__)

NOT_FOR_ALL = (
    "*Only administrators and operators see the state of this organisation's"
    " computers.*"
)
ROLES = {"rpc_worker": "part of a cluster", "dynamo_worker": "runs models"}
MOST = 50


def _node(node) -> str:
    facts = [ROLES.get(node.role, node.role)]
    if node.draining:
        facts.append("gets no new work")
    elif not node.is_healthy:
        facts.append("**doesn't answer**")
    if node.vram_total_mb:
        cards = f"{node.gpu_count} graphics cards" if node.gpu_count > 1 else "graphics card"  # fmt: skip
        facts.append(f"{cards} with {node.vram_total_mb / 1024:.0f} GB")
    if node.is_healthy and node.gpu_utilization:
        busy = sum(node.gpu_utilization.values()) / len(node.gpu_utilization)
        facts.append(f"{busy:.0f} % busy")
    return f"- {node.hostname or node.node_id}: {', '.join(facts)}"


async def facts() -> str:
    # The ones that need somebody come first.
    nodes = sorted(
        get_health_monitor().nodes(),
        key=lambda n: (n.is_healthy, n.hostname or n.node_id),
    )
    if nodes:
        well = sum(n.is_healthy for n in nodes)
        lines = [f"**{well} of {len(nodes)} computers answer.**", ""]
        lines += [_node(n) for n in nodes[:MOST]]
        if len(nodes) > MOST:
            lines.append(f"- … and {len(nodes) - MOST} more")
    else:
        lines = ["**No computer has joined yet.** An administrator adds one under Nodes."]  # fmt: skip
    try:
        clusters = await cluster_store.list_clusters(cluster_store.pool())
    except Exception as e:
        _logger.warning("the clusters can't be read: %s", type(e).__name__)
        lines += ["", "The clusters can't be read at the moment."]
    else:
        for c in clusters:
            state = "started" if c["running"] else "stopped"
            lines += ["", f"Cluster **{c['name']}**: {state}, {len(c['members'])} computers, model {c['model'] or 'not chosen'}"]  # fmt: skip
    return "\n".join(lines)


async def report(state: dict) -> str:
    if not has_role(asker.who().roles, ("admin", "operator")):
        raise common.Without(NOT_FOR_ALL)
    known = await facts()
    try:
        advice = await placement.ask(
            state,
            f"{common.as_data(known)}\n\nAn administrator of these computers asks:\n"
            f'"""\n{common.question(state)}\n"""\n\n'
            "The facts are shown above your answer, so don't repeat them. Answer in"
            " a few sentences what follows from them, and what to do first. Go only"
            " by the facts. Answer in the language of the question.",
            {"temperature": 0.1},
        )
    except Exception as e:
        # The computers that would answer are what this is about.
        _logger.warning("no advice about the computers: %s", type(e).__name__)
        return known
    return f"{known}\n\n{advice}"


def create_gpu_management_agent():
    return common.graph(report)
