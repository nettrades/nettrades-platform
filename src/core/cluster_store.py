# =============================================================================
# FILE: src/core/cluster_store.py
# PURPOSE:
#   The Coordinator's RPC clusters, in nettrades_infra (nettrades_rpc_cluster,
#   migrations 0001, 0012 and 0018; issues #24 and #480, ADR-024, ADR-043).
#
#   An RPC cluster splits one model across GPU workers. An administrator
#   creates it, chooses its model and its failover settings, names its
#   workers, and starts and stops it, all through the Coordinator API
#   (/rpc-clusters in app.py). The scheduler (rpc_scheduler.py) and the
#   supervisor (supervisor.py) read it here, so a cluster starts, fails over
#   and restarts with Odoo stopped or removed.
#
#   The model is a file below the Coordinator's models folder
#   (cluster_models.py) and the name it answers to. The name is the file's
#   unless the administrator gives another one, such as "acme-assistant@v3"
#   for a model trained on the organisation's own data. A new file brings its
#   own name, so that one name never stands for two models by accident.
#
#   Writes:
#     create(), update(), set_members(), delete()  administrator changes
#     set_running()                                 start and stop; at most
#                                                   one cluster runs
#     save_assignment()                             the scheduler's last
#                                                   layer assignment
#   Each write and its nettrades_rpc_cluster_change row are one transaction.
#
#   Reads:
#     list_clusters(), get()              the API's view
#     running_cluster()                   the cluster that should run
#     workers()                           a cluster's workers
#     failover_policy()                   the running cluster's id and its
#                                         failover settings, for the
#                                         supervisor; else the first one's
#     active_vram_mb()                    total VRAM of active nodes in a role
#
#   The failover settings are choices, not permissions: the operational mode
#   (operational_mode.py) is still the outer limit on each one, and in 100%
#   Sovereign AI no setting here sends work off this Coordinator.
#
#   A worker is a row in nettrades_rpc_node (node_store.py) with role
#   rpc_worker. It belongs to at most one cluster (its cluster_id). Removing
#   a cluster clears that column; the worker's row stays. Whether it is online,
#   and what memory it offers now, the health monitor knows (node_health.py):
#   heartbeats reach the database only about once a minute.
#
#   The module keeps the pool the app's lifespan gives it (configure()), so
#   the scheduler and the supervisor, which have no request, can read.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
from datetime import timezone
from typing import Any, Iterable, Optional

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row

import cluster_models
from router_policy import MODEL_NAME

# The failover settings, in the order the supervisor tries them (ADR-007).
FALLBACK_FLAGS = (
    "allow_dynamo_fallback",
    "allow_rpc_partial_fallback",
    "allow_marketplace_fallback",
    "allow_external_api_fallback",
)
SETTINGS = FALLBACK_FLAGS + (
    "external_api_provider",
    "external_api_model",
    "wireguard_mesh_subnet",
)
CLUSTER_COLUMNS = (
    (
        "id",
        "name",
        "model",
        "model_file",
        "running",
        "layer_assignment",
    )
    + SETTINGS
    + ("created_by", "changed_by", "created_at", "updated_at")
)

NAME_MAX = 100
# A provider or model name: letters, digits and . _ : / - only, so it can't
# carry markup or a URL with credentials into a log line or a page.
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
WORKER_ROLE = "rpc_worker"

_pool = None


class Invalid(ValueError):
    """The request is not a valid cluster or change (422)."""


class NotFound(LookupError):
    """No such cluster or node (404)."""


class Conflict(Exception):
    """The name is taken, a node is in another cluster, or the cluster's
    state doesn't allow the change (409)."""


class Unavailable(RuntimeError):
    """nettrades_infra is not open yet (503)."""


# -----------------------------------------------------------------------------
# The pool
# -----------------------------------------------------------------------------
def configure(pool) -> None:
    """Give the module the nettrades_infra pool (app lifespan), or None."""
    global _pool
    _pool = pool


def pool():
    """The configured pool, or Unavailable."""
    if _pool is None:
        raise Unavailable("nettrades_infra is not available yet")
    return _pool


# -----------------------------------------------------------------------------
# Validation
# -----------------------------------------------------------------------------
def _name(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Invalid("name is required")
    value = value.strip()
    if len(value) > NAME_MAX:
        raise Invalid(f"name is longer than {NAME_MAX} characters")
    if any(ord(ch) < 32 for ch in value):
        raise Invalid("name has a control character")
    return value


def _subnet(value) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise Invalid("wireguard_mesh_subnet must be a string")
    try:
        return str(ipaddress.ip_network(value.strip(), strict=True))
    except ValueError:
        raise Invalid(
            "wireguard_mesh_subnet must be a network such as 10.100.0.0/24"
        ) from None


def _label(field: str, value) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not _LABEL.match(value):
        raise Invalid(f"{field} may hold letters, digits and . _ : / - only")
    return value


def _model_name(value) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not MODEL_NAME.fullmatch(value):
        raise Invalid(
            "model may hold letters, digits and . _ : / @ + - only, and at most"
            " 200 of them"
        )
    return value


def validate(spec: dict, *, partial: bool) -> dict:
    """The cleaned fields of a create (partial=False) or a change
    (partial=True). Unknown fields are refused, so a misspelt setting is an
    error rather than silently ignored."""
    if not isinstance(spec, dict):
        raise Invalid("the body must be a JSON object")
    unknown = set(spec) - {"name", "model", "model_file", *SETTINGS}
    if unknown:
        raise Invalid(f"unknown field(s): {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {}
    if "name" in spec or not partial:
        out["name"] = _name(spec.get("name"))
    if "model" in spec:
        out["model"] = _model_name(spec["model"])
    if "model_file" in spec:
        if spec["model_file"] is not None and not isinstance(spec["model_file"], str):
            raise Invalid("model_file must be the name of a file")
        out["model_file"] = spec["model_file"] or ""
    for flag in FALLBACK_FLAGS:
        if flag in spec:
            if not isinstance(spec[flag], bool):
                raise Invalid(f"{flag} must be true or false")
            out[flag] = spec[flag]
    for field in ("external_api_provider", "external_api_model"):
        if field in spec:
            out[field] = _label(field, spec[field])
    if "wireguard_mesh_subnet" in spec:
        out["wireguard_mesh_subnet"] = _subnet(spec["wireguard_mesh_subnet"])
    return out


def _check_external(row: dict) -> None:
    """The external API failover names the provider and model it would use,
    so the choice is explicit, never a built-in default."""
    if row.get("allow_external_api_fallback") and not (
        row.get("external_api_provider") and row.get("external_api_model")
    ):
        raise Invalid(
            "allow_external_api_fallback needs external_api_provider and "
            "external_api_model"
        )


async def _with_model(fields: dict, current: dict) -> dict:
    """``fields`` with both model fields, when one of them is there. The file
    is read, so a cluster never gets a model it can't run."""
    if "model" not in fields and "model_file" not in fields:
        return fields
    file = fields.get("model_file", current["model_file"])
    if not file:
        if fields.get("model"):
            raise Invalid("choose the model's file (model_file) with its name")
        if current["running"]:
            raise Conflict("stop the cluster before you take its model away")
        return {**fields, "model_file": "", "model": ""}
    try:
        found = await asyncio.to_thread(cluster_models.read, file)
    except cluster_models.BadFile as e:
        raise Invalid(f"model_file {file}: {e.message}") from None
    if "model" not in fields and file == current["model_file"]:
        name = current["model"]
    else:
        name = fields.get("model") or found.name
    return {**fields, "model_file": file, "model": name}


# -----------------------------------------------------------------------------
# Shapes
# -----------------------------------------------------------------------------
def _iso(ts) -> Optional[str]:
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _public(row: dict, members: list[str]) -> dict:
    out = {k: row[k] for k in CLUSTER_COLUMNS if k in row}
    out["created_at"] = _iso(row.get("created_at"))
    out["updated_at"] = _iso(row.get("updated_at"))
    out["layer_assignment"] = row.get("layer_assignment") or {}
    out["members"] = members
    return out


# -----------------------------------------------------------------------------
# Reads
# -----------------------------------------------------------------------------
async def _members(cur, cluster_ids: Iterable[int]) -> dict[int, list[str]]:
    ids = list(cluster_ids)
    out: dict[int, list[str]] = {i: [] for i in ids}
    if not ids:
        return out
    await cur.execute(
        "SELECT cluster_id, node_key FROM nettrades_rpc_node "
        "WHERE cluster_id = ANY(%s) ORDER BY node_key",
        (ids,),
    )
    for r in await cur.fetchall():
        out[r["cluster_id"]].append(r["node_key"])
    return out


async def list_clusters(pool) -> list[dict]:
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"SELECT {', '.join(CLUSTER_COLUMNS)} FROM nettrades_rpc_cluster ORDER BY id"
        )
        rows = await cur.fetchall()
        members = await _members(cur, [r["id"] for r in rows])
    return [_public(r, members[r["id"]]) for r in rows]


async def get(pool, cluster_id: int) -> dict:
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        row = await _get_row(cur, cluster_id)
        members = await _members(cur, [cluster_id])
    return _public(row, members[cluster_id])


async def _get_row(cur, cluster_id, *, lock: bool = False) -> dict:
    if not isinstance(cluster_id, int) or isinstance(cluster_id, bool):
        raise NotFound("no such cluster")
    await cur.execute(
        f"SELECT {', '.join(CLUSTER_COLUMNS)} FROM nettrades_rpc_cluster "
        f"WHERE id = %s{' FOR UPDATE' if lock else ''}",
        (cluster_id,),
    )
    row = await cur.fetchone()
    if row is None:
        raise NotFound("no such cluster")
    return row


async def running_cluster(pool) -> Optional[dict]:
    """The cluster that the administrator has started, or None."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"SELECT {', '.join(CLUSTER_COLUMNS)} FROM nettrades_rpc_cluster "
            "WHERE running"
        )
        row = await cur.fetchone()
        if row is None:
            return None
        members = await _members(cur, [row["id"]])
    return _public(row, members[row["id"]])


async def workers(pool, cluster_id: int) -> list[dict]:
    """The cluster's active workers: node_key, name, and vram_total_mb, the
    memory it has offered last."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT node_key, COALESCE(NULLIF(hostname, ''), node_key) AS name,"
            " vram_total_mb FROM nettrades_rpc_node"
            " WHERE cluster_id = %s AND role = %s AND state = 'active'"
            " ORDER BY node_key",
            (cluster_id, WORKER_ROLE),
        )
        return await cur.fetchall()


async def failover_policy(pool) -> tuple[Optional[int], dict]:
    """The running cluster's id and its failover settings, for the
    supervisor; the first cluster's when none runs. With no cluster: (None,
    every setting off)."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"SELECT id, {', '.join(SETTINGS)} FROM nettrades_rpc_cluster "
            "ORDER BY running DESC, id LIMIT 1"
        )
        row = await cur.fetchone()
    if row is None:
        return None, off_policy()
    return row["id"], {k: row[k] for k in SETTINGS if k != "wireguard_mesh_subnet"}


def off_policy() -> dict:
    """Every failover setting off: what applies when no cluster is read."""
    return {
        **{flag: False for flag in FALLBACK_FLAGS},
        "external_api_provider": "",
        "external_api_model": "",
    }


async def active_vram_mb(pool, role: str) -> int:
    """Total reported VRAM of the active nodes in ``role``."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT COALESCE(SUM(vram_total_mb), 0) FROM nettrades_rpc_node "
            "WHERE role = %s AND state = 'active'",
            (role,),
        )
        (total,) = await cur.fetchone()
    return int(total or 0)


# -----------------------------------------------------------------------------
# Writes
# -----------------------------------------------------------------------------
async def _log(cur, cluster_id: int, action: str, detail: dict, changed_by: str):
    await cur.execute(
        "INSERT INTO nettrades_rpc_cluster_change (cluster_id, action, detail, changed_by) "
        "VALUES (%s, %s, %s, %s)",
        (cluster_id, action, json.dumps(detail), changed_by),
    )


async def _name_free(cur, name: str, except_id: Optional[int] = None) -> None:
    await cur.execute(
        "SELECT id FROM nettrades_rpc_cluster WHERE lower(name) = lower(%s)",
        (name,),
    )
    row = await cur.fetchone()
    if row is not None and row["id"] != except_id:
        raise Conflict("a cluster with this name exists")


_NO_MODEL = {"model": "", "model_file": "", "running": False}


async def create(pool, spec: dict, *, changed_by: str) -> dict:
    fields = await _with_model(validate(spec, partial=False), _NO_MODEL)
    row = {**off_policy(), "wireguard_mesh_subnet": "", **_NO_MODEL, **fields}
    _check_external(row)
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            await _name_free(cur, row["name"])
            cols = ("name", "model", "model_file") + SETTINGS
            await cur.execute(
                f"INSERT INTO nettrades_rpc_cluster ({', '.join(cols)}, created_by, changed_by) "
                f"VALUES ({', '.join(['%s'] * len(cols))}, %s, %s) RETURNING id",
                tuple(row[c] for c in cols) + (changed_by, changed_by),
            )
            cluster_id = (await cur.fetchone())["id"]
            await _log(cur, cluster_id, "create", fields, changed_by)
    return await get(pool, cluster_id)


async def update(pool, cluster_id: int, spec: dict, *, changed_by: str) -> dict:
    fields = validate(spec, partial=True)
    if not fields:
        raise Invalid("nothing to change")
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            current = await _get_row(cur, cluster_id, lock=True)
            fields = await _with_model(fields, current)
            _check_external({**current, **fields})
            if "name" in fields:
                await _name_free(cur, fields["name"], except_id=cluster_id)
            sets = ", ".join(f"{k} = %s" for k in fields)
            await cur.execute(
                f"UPDATE nettrades_rpc_cluster SET {sets}, changed_by = %s, "
                "updated_at = now() WHERE id = %s",
                tuple(fields.values()) + (changed_by, cluster_id),
            )
            await _log(cur, cluster_id, "update", fields, changed_by)
    return await get(pool, cluster_id)


async def set_running(pool, cluster_id: int, running: bool, *, changed_by: str) -> dict:
    """Whether the cluster should run. One that starts needs a model, and no
    other one may run: there is one engine."""
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                cur = conn.cursor(row_factory=dict_row)
                row = await _get_row(cur, cluster_id, lock=True)
                if running and not row["model_file"]:
                    raise Conflict("choose the cluster's model first")
                if running:
                    await cur.execute(
                        "SELECT name FROM nettrades_rpc_cluster "
                        "WHERE running AND id <> %s",
                        (cluster_id,),
                    )
                    other = await cur.fetchone()
                    if other is not None:
                        raise Conflict(
                            f"the cluster {other['name']} is running: stop it first"
                        )
                await cur.execute(
                    "UPDATE nettrades_rpc_cluster SET running = %s, changed_by = %s, "
                    "updated_at = now() WHERE id = %s",
                    (running, changed_by, cluster_id),
                )
                await _log(
                    cur,
                    cluster_id,
                    "start" if running else "stop",
                    {"model": row["model"]},
                    changed_by,
                )
    except UniqueViolation:  # two were started at the same moment
        raise Conflict("another cluster was started at this moment") from None
    return await get(pool, cluster_id)


async def set_members(pool, cluster_id: int, node_keys, *, changed_by: str) -> dict:
    """Make ``node_keys`` the cluster's workers: listed nodes join, the
    cluster's other workers leave. Each must be an active rpc_worker that is
    in no other cluster; nothing changes unless all of them qualify."""
    if not isinstance(node_keys, list) or not all(
        isinstance(k, str) and k for k in node_keys
    ):
        raise Invalid("node_keys must be a list of node keys")
    wanted = sorted(set(node_keys))
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            await _get_row(cur, cluster_id, lock=True)
            await cur.execute(
                "SELECT node_key, role, state, cluster_id FROM nettrades_rpc_node "
                "WHERE node_key = ANY(%s) FOR UPDATE",
                (wanted,),
            )
            found = {r["node_key"]: r for r in await cur.fetchall()}
            missing = [k for k in wanted if k not in found]
            if missing:
                raise NotFound(f"no such node: {', '.join(missing)}")
            for k in wanted:
                r = found[k]
                if r["role"] != WORKER_ROLE or r["state"] != "active":
                    raise Invalid(f"node {k} is not an active GPU worker")
                if r["cluster_id"] not in (None, cluster_id):
                    raise Conflict(f"node {k} is in another cluster")
            await cur.execute(
                "UPDATE nettrades_rpc_node SET cluster_id = NULL, updated_at = now() "
                "WHERE cluster_id = %s AND NOT (node_key = ANY(%s))",
                (cluster_id, wanted),
            )
            await cur.execute(
                "UPDATE nettrades_rpc_node SET cluster_id = %s, updated_at = now() "
                "WHERE node_key = ANY(%s)",
                (cluster_id, wanted),
            )
            await cur.execute(
                "UPDATE nettrades_rpc_cluster SET changed_by = %s, updated_at = now() "
                "WHERE id = %s",
                (changed_by, cluster_id),
            )
            await _log(cur, cluster_id, "members", {"node_keys": wanted}, changed_by)
    return await get(pool, cluster_id)


async def delete(pool, cluster_id: int, *, changed_by: str) -> dict:
    """Remove the cluster. Its workers stay, in no cluster."""
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            row = await _get_row(cur, cluster_id, lock=True)
            await cur.execute(
                "UPDATE nettrades_rpc_node SET cluster_id = NULL, updated_at = now() "
                "WHERE cluster_id = %s",
                (cluster_id,),
            )
            await cur.execute(
                "DELETE FROM nettrades_rpc_cluster WHERE id = %s", (cluster_id,)
            )
            await _log(cur, cluster_id, "delete", {"name": row["name"]}, changed_by)
    return {"id": cluster_id, "deleted": True}


async def save_assignment(
    pool, cluster_id: int, assignment: dict, *, changed_by: str = "scheduler"
) -> None:
    """Keep the layer assignment the scheduler last launched, so the
    operator can see the topology that was running."""
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            await _get_row(cur, cluster_id, lock=True)
            await cur.execute(
                "UPDATE nettrades_rpc_cluster SET layer_assignment = %s, "
                "updated_at = now() WHERE id = %s",
                (json.dumps(assignment), cluster_id),
            )
            await _log(
                cur,
                cluster_id,
                "assignment",
                {"backends": sorted(assignment)},
                changed_by,
            )
