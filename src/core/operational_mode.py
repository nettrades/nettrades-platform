# =============================================================================
# FILE: src/core/operational_mode.py
# PURPOSE:
#   The Coordinator's operational mode (issue #185, ADR-045 decision 8): the
#   administrator's limit on where requests may be processed. The three
#   modes and their documented names are unchanged:
#
#     stored value  name shown              may send requests to
#     ------------  ----------------------  ------------------------------
#     sovereign     100% Sovereign AI  🔴   the organisation's own GPUs/CPUs
#     hybrid        Hybrid Mode        🟡   ... and the GPU marketplace
#     cloud         Cloud              🟢   ... and external API providers
#
#   Rules this module enforces:
#     * The mode is stored in nettrades_infra (migration 0004), one row,
#       with who changed it and when. Every change also adds a row to
#       nettrades_operational_mode_change in the same transaction, so the
#       record and the mode can never disagree.
#     * 100% Sovereign AI is the default. An unset, unknown or unreadable
#       mode is treated as sovereign (fail closed).
#     * Every place that sends a request somewhere asks allows(mode, dest)
#       with one of three destinations: LOCAL, MARKETPLACE, EXTERNAL.
#       Per-cluster fallback settings are checked as well, so they can only
#       narrow what the mode allows, never widen it.
#     * A change can name the mode it was decided on (expected). When another
#       administrator has changed the mode since, nothing is stored and
#       ModeChanged says which mode is in force.
#
#   Reading the mode:
#     refresh()      async; reads the database (through the pool given to
#                    configure() at startup) and remembers the value.
#                    The supervisor calls it once per request, and the
#                    router every few seconds (placement.refresh).
#     cached_mode()  sync; the value refresh() last read, if it is at most
#                    CACHE_SECONDS old, otherwise "sovereign". For code that
#                    cannot await, such as the LLM factory, or should not
#                    wait for the database, such as the router.
#   Reads can overlap with each other and with a change: the one that began
#   last counts, so a slow read never brings back an older mode.
#
#   Destinations of an LLM base URL (destination_of_url):
#     LOCAL     loopback, private and unique-local addresses, single-label
#               host names (Compose service names such as llama-cpp), and
#               hosts the administrator lists in
#               NETTRADES_LOCAL_INFERENCE_HOSTS (comma separated), for the
#               organisation's own data-centre servers, and the hosts of
#               the data-centre engines registered as inference providers
#               (set_registered_hosts, from inference_providers.py).
#     EXTERNAL  everything else, including an empty or unparseable URL
#               (a provider SDK with no base URL calls its vendor's cloud).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import ipaddress
import logging
import os
import time
from typing import Any, Optional
from urllib.parse import urlsplit

from psycopg.rows import dict_row

import notifications

_logger = logging.getLogger(__name__)

SOVEREIGN, HYBRID, CLOUD = "sovereign", "hybrid", "cloud"
MODES = (SOVEREIGN, HYBRID, CLOUD)
DEFAULT = SOVEREIGN

# The names shown to people; these are the documented mode names.
DISPLAY = {
    SOVEREIGN: "100% Sovereign AI",
    HYBRID: "Hybrid Mode",
    CLOUD: "Cloud",
}

LOCAL, MARKETPLACE, EXTERNAL = "local", "marketplace", "external"

_ALLOWED = {
    SOVEREIGN: frozenset({LOCAL}),
    HYBRID: frozenset({LOCAL, MARKETPLACE}),
    CLOUD: frozenset({LOCAL, MARKETPLACE, EXTERNAL}),
}


class ModeChanged(Exception):
    """The mode in force is not the one the change was decided on."""

    def __init__(self, in_force: str):
        super().__init__(f"the mode in force is {DISPLAY[in_force]}")
        self.in_force = in_force


# How long cached_mode() trusts the last database read. After that it
# answers "sovereign" until the next refresh() succeeds.
CACHE_SECONDS = 30.0

_pool = None
_cached: Optional[str] = None
_cached_at = 0.0


def normalise(mode: Any) -> str:
    """The stored mode name for ``mode``; anything not recognised is sovereign."""
    if isinstance(mode, str) and mode in _ALLOWED:
        return mode
    return DEFAULT


def allowed(mode: Any) -> frozenset:
    """The destinations ``mode`` allows."""
    return _ALLOWED[normalise(mode)]


def allows(mode: Any, destination: str) -> bool:
    """True if requests may go to ``destination`` under ``mode``."""
    return destination in allowed(mode)


def describe(mode: Any) -> dict:
    """The mode, its documented name and what it allows, for the API."""
    m = normalise(mode)
    return {
        "mode": m,
        "name": DISPLAY[m],
        "allows": {d: d in _ALLOWED[m] for d in (LOCAL, MARKETPLACE, EXTERNAL)},
    }


# -----------------------------------------------------------------------------
# Destinations
# -----------------------------------------------------------------------------
def _local_hosts() -> set[str]:
    raw = os.getenv("NETTRADES_LOCAL_INFERENCE_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


# Hosts of the data-centre engines the administrator registered
# (inference_providers.py, #180). ADR-045 decision 8 counts them as the
# organisation's own computing. Replaced as a whole on every change.
_registered_hosts: frozenset = frozenset()


def set_registered_hosts(hosts) -> None:
    """Set the hosts of the registered data-centre engines."""
    global _registered_hosts
    _registered_hosts = frozenset(h.lower() for h in hosts)


def destination_of_url(url: Any) -> str:
    """LOCAL if ``url`` points inside the organisation, otherwise EXTERNAL."""
    if not isinstance(url, str) or not url:
        return EXTERNAL
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return EXTERNAL
    if not host:
        return EXTERNAL
    if host == "localhost" or host in _local_hosts() or host in _registered_hosts:
        return LOCAL
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # A name without dots is a Compose service or a LAN host name.
        return LOCAL if "." not in host else EXTERNAL
    if ip.is_loopback or ip.is_private or ip.is_link_local:
        return LOCAL
    return EXTERNAL


# -----------------------------------------------------------------------------
# Cache
# -----------------------------------------------------------------------------
def configure(pool) -> None:
    """Give the module the nettrades_infra pool (app lifespan), or None."""
    global _pool
    _pool = pool


def reset_cache() -> None:
    """Forget the cached mode (tests; cached_mode() is sovereign again)."""
    global _cached, _cached_at
    _cached, _cached_at = None, 0.0


def _remember(mode: str, as_of: Optional[float] = None) -> None:
    """Keep the mode as it was at ``as_of`` (time.monotonic(); None = now),
    unless a later one is known already."""
    global _cached, _cached_at
    as_of = time.monotonic() if as_of is None else as_of
    if _cached is None or as_of >= _cached_at:
        _cached, _cached_at = normalise(mode), as_of


def cached_mode() -> str:
    """The last mode read, if recent enough; otherwise sovereign."""
    if _cached is None or time.monotonic() - _cached_at > CACHE_SECONDS:
        return DEFAULT
    return _cached


# -----------------------------------------------------------------------------
# Store
# -----------------------------------------------------------------------------
async def read(pool) -> dict:
    """The stored row: mode, changed_by, changed_at. Raises if unreadable."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT mode, changed_by, changed_at FROM nettrades_operational_mode"
                " WHERE id = 1"
            )
            row = await cur.fetchone()
    if row is None:
        return {"mode": DEFAULT, "changed_by": "", "changed_at": None}
    row["mode"] = normalise(row["mode"])
    return row


async def refresh() -> str:
    """Read the mode from the database and remember it.

    Any failure (no pool yet, database down, table missing) gives
    sovereign, and sovereign is remembered, so nothing is sent out of the
    organisation while the mode cannot be confirmed.
    """
    started = time.monotonic()
    if _pool is None:
        _remember(DEFAULT, started)
        return DEFAULT
    try:
        mode = (await read(_pool))["mode"]
    except Exception as e:  # fail closed on any read problem
        _logger.error("Operational mode unreadable, using 100%% Sovereign AI: %s", e)
        mode = DEFAULT
    _remember(mode, started)
    return _cached or DEFAULT


async def set_mode(
    pool, mode: str, *, changed_by: str, expected: Optional[str] = None
) -> dict:
    """Store a new mode and its change record in one transaction.

    Raises ValueError for an unknown mode, ModeChanged if ``expected`` is
    given and is not the mode in force, and psycopg.Error if the change could
    not be saved; in each case the previous mode stays in force.
    """
    if mode not in _ALLOWED:
        raise ValueError(f"unknown operational mode {mode!r}")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "SELECT mode FROM nettrades_operational_mode WHERE id = 1 FOR UPDATE"
                )
                prev = await cur.fetchone()
                before = prev["mode"] if prev else DEFAULT
                if expected is not None and expected != before:
                    raise ModeChanged(before)
                await cur.execute(
                    "INSERT INTO nettrades_operational_mode (id, mode, changed_by, changed_at)"
                    " VALUES (1, %s, %s, now())"
                    " ON CONFLICT (id) DO UPDATE SET mode = EXCLUDED.mode,"
                    " changed_by = EXCLUDED.changed_by, changed_at = EXCLUDED.changed_at"
                    " RETURNING mode, changed_by, changed_at",
                    (mode, changed_by),
                )
                row = await cur.fetchone()
                await cur.execute(
                    "INSERT INTO nettrades_operational_mode_change"
                    " (previous_mode, mode, changed_by) VALUES (%s, %s, %s)",
                    (before, mode, changed_by),
                )
                if (prev["mode"] if prev else DEFAULT) != mode:
                    # Admins and operators learn of the change (#266), in
                    # the same transaction as the change itself.
                    await notifications.notify(
                        cur,
                        kind="mode_changed",
                        severity="warning",
                        title=f"Operational mode changed to {DISPLAY[mode]}",
                        body=f"Changed by {changed_by}.",
                        link="/operational-mode",
                        roles=notifications.OPERATORS,
                    )
    _remember(row["mode"])
    _logger.warning(
        "Operational mode changed to %s by %s", DISPLAY[row["mode"]], changed_by
    )
    return row
