# =============================================================================
# FILE: src/core/agents/asker.py
# PURPOSE:
#   Who asks the agents (#268). A route says it for the time of one run, and an
#   agent reads it before it looks anything up:
#
#       with asker.asking(request.state.caller):    # a route
#           await invoke_supervisor_with_retry(...)
#       asker.who().workspace_id                    # an agent
#
#   It isn't in the state of the graph: a caller can send a state, and the
#   state is saved with the conversation. Without a route, nobody asks: an
#   agent then finds only what every workspace may ask, and no computers.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import contextlib
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Asker:
    workspace_id: Optional[str] = None
    # A person who is signed in; never set for a key or a service.
    principal_id: Optional[str] = None
    roles: tuple = ()
    name: str = "agent"  # for the records: Caller.changed_by


_now: ContextVar[Asker] = ContextVar("asker", default=Asker())


def who() -> Asker:
    return _now.get()


@contextlib.contextmanager
def asking(caller):
    """caller: the identity.access.Caller of the request, or None."""
    person = getattr(caller, "kind", None) == "principal"
    token = _now.set(
        Asker(
            workspace_id=getattr(caller, "workspace_id", None),
            principal_id=caller.principal_id if person else None,
            roles=tuple(caller.roles) if person else (),
            name=caller.changed_by if caller is not None else "agent",
        )
    )
    try:
        yield
    finally:
        _now.reset(token)
