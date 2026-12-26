"""An RPC cluster for tests: what the scheduler's last look has found
(rpc_scheduler.running()), without computers, an engine or a database."""

import rpc_scheduler

MODEL = "acme-assistant@v3"


def started(state="ready", model=MODEL, **found):
    """The administrator has started a cluster, and it is in this state:
    "waiting", "starting", "ready" or "failed"."""
    if state == "ready":
        found = {"places": 4, "context_tokens": 8192, **found}
    return _found(rpc_scheduler.Running(1, "office", model, state, **found))


def off():
    """No cluster is started."""
    return _found(None)


def _found(cluster):
    scheduler = rpc_scheduler.begin()
    scheduler.known, scheduler.running = True, cluster
    return cluster


def not_looked_yet():
    """The Coordinator has just started."""
    rpc_scheduler.begin()
