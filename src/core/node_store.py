# =============================================================================
# FILE: src/core/node_store.py
# PURPOSE:
#   The Coordinator's own record of its nodes, in nettrades_infra
#   (nettrades_rpc_node, migration 0002; issue #24, ADR-020).
#
#   Before this, the node inventory lived only in Odoo (gpu.node) and
#   heartbeats only in memory: with Odoo stopped, or after a restart, the
#   control plane forgot its nodes. Now:
#
#     - upsert_inventory(): nodes copied from Odoo's gpu.node while Odoo is
#       reachable (READ-ONLY for Odoo: nothing is ever written back). NODEs
#       still register through Odoo until NODE enrolment moves (roadmap M2).
#     - record_heartbeat(): every heartbeat, saved; a node first seen
#       through a heartbeat is registered with source 'heartbeat'.
#     - legacy_address(): whether an operator registered a node, and its
#       address, for the shared-secret heartbeat (only source 'odoo').
#     - load_active(): what the health monitor is filled from, with or
#       without Odoo.
#
#   Odoo nodes that Odoo no longer lists as active are marked 'inactive', not
#   deleted, so their history stays. Nodes first seen through a heartbeat are
#   never touched by the Odoo copy.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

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


def _odoo_id(node_key: str) -> Optional[int]:
    return int(node_key) if str(node_key).isdigit() else None


async def upsert_inventory(pool, nodes: Iterable[dict]) -> int:
    """Save the nodes Odoo lists as active; mark other Odoo nodes inactive.

    Each node: node_key, hostname, role, endpoint, wg_ip, gpus (list),
    vram_total_mb, gpu_count, model_cached, rpc_backends (list).
    Returns the number of nodes saved. One transaction.
    """
    nodes = list(nodes)
    async with pool.connection() as conn:
        async with conn.transaction():
            for n in nodes:
                key = str(n["node_key"])
                await conn.execute(
                    """
                    INSERT INTO nettrades_rpc_node
                        (node_key, odoo_node_id, hostname, role, endpoint, wg_ip, gpus,
                         vram_total_mb, gpu_count, model_cached, rpc_backends,
                         state, source, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s::jsonb,
                            'active', 'odoo', now())
                    ON CONFLICT (node_key) DO UPDATE SET
                        odoo_node_id  = EXCLUDED.odoo_node_id,
                        hostname      = EXCLUDED.hostname,
                        role          = EXCLUDED.role,
                        endpoint      = EXCLUDED.endpoint,
                        wg_ip         = EXCLUDED.wg_ip,
                        gpus          = EXCLUDED.gpus,
                        vram_total_mb = EXCLUDED.vram_total_mb,
                        gpu_count     = EXCLUDED.gpu_count,
                        model_cached  = EXCLUDED.model_cached,
                        rpc_backends  = EXCLUDED.rpc_backends,
                        state         = 'active',
                        updated_at    = now()
                    """,
                    (
                        key,
                        _odoo_id(key),
                        n.get("hostname") or "",
                        n.get("role") or "rpc_worker",
                        n.get("endpoint") or "",
                        n.get("wg_ip") or "",
                        json.dumps(n.get("gpus") or []),
                        int(n.get("vram_total_mb") or 0),
                        int(n.get("gpu_count") or 0),
                        bool(n.get("model_cached")),
                        json.dumps(n.get("rpc_backends") or []),
                    ),
                )
            await conn.execute(
                """
                UPDATE nettrades_rpc_node
                   SET state = 'inactive', updated_at = now()
                 WHERE source = 'odoo' AND state = 'active'
                   AND NOT (node_key = ANY(%s))
                """,
                ([str(n["node_key"]) for n in nodes],),
            )
    return len(nodes)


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
                (node_key, odoo_node_id, hostname, vram_total_mb, gpu_count, model_cached,
                 rpc_backends, draining, last_metrics, last_heartbeat, state, source, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, now(), 'active',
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
                _odoo_id(key),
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


async def legacy_address(pool, node_key: str) -> Optional[str]:
    """The registered address of a node an operator registered, for the
    shared-secret heartbeat (app.py): its wg_ip, else the host of its
    endpoint, else "" (no address: no rpc_backends are kept). None when
    there is no active row with source 'odoo' for node_key: nodes first
    seen through a heartbeat, and enrolled NODEs, are not accepted there.
    """
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT endpoint, wg_ip FROM nettrades_rpc_node "
            "WHERE node_key = %s AND state = 'active' AND source = 'odoo'",
            (str(node_key),),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    if row["wg_ip"]:
        return str(row["wg_ip"]).strip()
    endpoint = str(row["endpoint"] or "").strip()
    if "://" in endpoint:
        endpoint = urlsplit(endpoint).hostname or ""
    elif endpoint.count(":") == 1:
        endpoint = endpoint.split(":", 1)[0]
    return endpoint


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
    (draining, cached model, backends, VRAM, GPU count), and otherwise at
    most one per `interval` seconds per node.
    """

    def __init__(self, interval: float = 60.0):
        self.interval = interval
        self._last: dict[str, tuple[float, tuple]] = {}

    @staticmethod
    def signature(
        vram_total_mb, gpu_count, model_cached, rpc_backends, draining
    ) -> tuple:
        return (
            int(vram_total_mb or 0),
            int(gpu_count or 0),
            bool(model_cached),
            tuple(rpc_backends) if rpc_backends is not None else None,
            bool(draining),
        )

    def due(self, node_key: str, now: float, sig: tuple) -> bool:
        prev = self._last.get(str(node_key))
        return prev is None or prev[1] != sig or now - prev[0] >= self.interval

    def saved(self, node_key: str, now: float, sig: tuple) -> None:
        self._last[str(node_key)] = (now, sig)
