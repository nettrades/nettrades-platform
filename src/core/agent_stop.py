# =============================================================================
# FILE: src/core/agent_stop.py
# PURPOSE:
#   The stop for all agents (#293, ADR-049 decision 6): the setting
#   agents.stopped. An administrator turns it on under Settings, which is in the
#   change record, and only an administrator turns it off again.
#
#   While it is on:
#     - no agent of the Coordinator starts (supervisor.route);
#     - no agent asks a business system, also one that is at work already
#       (connections.ask);
#     - no model on a NODE uses files or programs (node_policy.for_nodes): the
#       NODEs hear of it with their next heartbeat, within 10 seconds.
#   Models go on answering questions: an answer changes nothing.
#
#   It is read from the database each time and never remembered, so every replica
#   follows it with the next step. While it can't be read, the agents are stopped.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import logging
from typing import Any, Optional

import settings

_logger = logging.getLogger(__name__)

SETTING = "agents.stopped"
SAID = (
    "An administrator has stopped the agents, so I can't do this at the moment."
    " Questions that need no agent are answered as usual."
)

_pool: Optional[Any] = None


class Stopped(Exception):
    """The agents are stopped; the text is for the person who asked."""

    def __init__(self):
        super().__init__(SAID)


def configure(pool) -> None:
    """The nettrades_infra pool, at the start; None: a server without one, which
    has no setting that could stop anything."""
    global _pool
    _pool = pool


async def in_force(pool=None) -> bool:
    """Whether the agents are stopped now. pool: if not the configured one."""
    pool = pool if pool is not None else _pool
    if pool is None:
        return False
    try:
        return bool(await settings.value(pool, SETTING))
    except Exception as e:  # also a pool without a free connection
        _logger.error("%s can't be read, so the agents are stopped: %s", SETTING, e)
        return True
