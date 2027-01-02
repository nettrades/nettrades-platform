# =============================================================================
# FILE: src/core/node_store.py
# PURPOSE:
#   The Coordinator's own record of its nodes, in nettrades_infra
#   (nettrades_rpc_node, migration 0002; issue #24, ADR-020).
#
#   NODEs and GPU workers enrol with the Coordinator and send it signed
#   heartbeats (ADR-047).
#
#     - record_heartbeat(): every heartbeat, saved; a node first seen
#       through a heartbeat is registered with source 'heartbeat'.
#     - load_active(): what the health monitor is filled from, also after a
#       restart.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
from typing import Any, Optional

from psycopg.rows import dict_row

COLUMNS = (
    "node_key",
    "hostname",
    "role",
    "endpoint",
    "wg_ip",
    "gpus",
    "vram_total_mb",
    "gpu_count",
    "model_cached",
    "rpc_backends",
    "draining",
    "state",
    "source",
    "last_heartbeat",
)


async def record_heartbeat(
    pool,
    node_key: str,
    *,
    vram_total_mb: int = 0,
    gpu_count: int = 0,
    model_cached: bool = False,
    rpc_backends: Optional[list] = None,
    draining: bool = False,
    metrics: Optional[dict] = None,
) -> None:
    """Save a heartbeat. A node seen for the first time is registered."""
    key = str(node_key)
    async with pool.connection() as conn:
        await conn.execute(
            """
            INSERT INTO nettrades_rpc_node
                (node_key, hostname, vram_total_mb, gpu_count, model_cached,
                 rpc_backends, draining, last_metrics, last_heartbeat, state, source, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, now(), 'active',
                    'heartbeat', now())
            ON CONFLICT (node_key) DO UPDATE SET
                vram_total_mb  = CASE WHEN EXCLUDED.vram_total_mb > 0
                                      THEN EXCLUDED.vram_total_mb
                                      ELSE nettrades_rpc_node.vram_total_mb END,
                gpu_count      = CASE WHEN EXCLUDED.gpu_count > 0
                                      THEN EXCLUDED.gpu_count
                                      ELSE nettrades_rpc_node.gpu_count END,
                model_cached   = EXCLUDED.model_cached,
                rpc_backends   = CASE WHEN %s THEN EXCLUDED.rpc_backends
                                      ELSE nettrades_rpc_node.rpc_backends END,
                draining       = EXCLUDED.draining,
                last_metrics   = EXCLUDED.last_metrics,
                last_heartbeat = now(),
                updated_at     = now()
            """,
            (
                key,
                key,
                int(vram_total_mb or 0),
                int(gpu_count or 0),
                bool(model_cached),
                json.dumps(rpc_backends or []),
                bool(draining),
                json.dumps(metrics or {}),
                rpc_backends is not None,
            ),
        )


async def load_active(pool) -> list[dict[str, Any]]:
    """Every active node, as dicts with the COLUMNS above."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"SELECT {', '.join(COLUMNS)} FROM nettrades_rpc_node "
            "WHERE state = 'active' AND node_key IS NOT NULL ORDER BY node_key"
        )
        return await cur.fetchall()


class HeartbeatThrottle:
    """Decide which heartbeats to save (architecture: write load at scale).

    A NODE sends a heartbeat every ~10 s; saving each one would be 100
    writes/s for 1,000 NODEs and adds nothing. The health monitor still sees
    every heartbeat in memory; the database gets the first one, any change
    (draining, cached model, backends, VRAM, GPU count, the model kept ready), and otherwise at
    most one per `interval` seconds per node.
    """

    def __init__(self, interval: float = 60.0):
        self.interval = interval
        self._last: dict[str, tuple[float, tuple]] = {}

    @staticmethod
    def signature(
        vram_total_mb, gpu_count, model_cached, rpc_backends, draining, standby=""
    ) -> tuple:
        return (
            int(vram_total_mb or 0),
            int(gpu_count or 0),
            bool(model_cached),
            tuple(rpc_backends) if rpc_backends is not None else None,
            bool(draining),
            standby,
        )

    def due(self, node_key: str, now: float, sig: tuple) -> bool:
        prev = self._last.get(str(node_key))
        return prev is None or prev[1] != sig or now - prev[0] >= self.interval

    def saved(self, node_key: str, now: float, sig: tuple) -> None:
        self._last[str(node_key)] = (now, sig)
