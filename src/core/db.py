# =============================================================================
# FILE: src/core/db.py
# PURPOSE:
#   Connection pools for the Coordinator's own databases (issue #23, ADR-020).
#
#     nettrades_infra  platform state: nodes, clusters, sessions, sagas,
#                      audit (schema applied by infra-migrate, ADR-041)
#     checkpoints      LangGraph conversation state (AsyncPostgresSaver)
#
#   Both are psycopg AsyncConnectionPools and need nothing from Odoo, so the
#   control plane starts and serves with Odoo stopped. Odoo is reached only
#   through odoo-proxy over HTTP (ADR-021, ADR-027), never through a direct
#   database connection: there is no Odoo pool on purpose.
#
#   Before this, the control plane shared ONE AsyncConnection between every
#   request. A psycopg connection runs one command at a time, so concurrent
#   requests queued behind each other and a broken connection broke them all.
#
#   Environment:
#     INFRA_DATABASE_URL, CHECKPOINT_DATABASE_URL   connection strings,
#                                    REQUIRED: there is no default (a built-in
#                                    URL would carry a guessable password)
#     NETTRADES_DB_PASSWORD_FILE     file holding the password of the role
#                                    in those URLs (nettrades_app, #262); the
#                                    URLs then carry no password
#     NETTRADES_DB_CHECK_TIMEOUT     seconds /ready waits per database
#                                    (default 5)
#     NETTRADES_DB_POOL_MAX          connections per pool (default 10)
#     NETTRADES_DB_CONNECT_TIMEOUT   seconds to wait at startup (default 30);
#                                    startup fails loudly after that
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import zlib
from dataclasses import dataclass

from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

logger = logging.getLogger(__name__)

DEFAULT_CHECK_TIMEOUT = 5.0


def _required_url(name: str) -> str:
    """The connection string in `name`, or a clear error if it is unset."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"{name} is not set: the control plane needs it to reach its database "
            "(docker-compose.yaml sets it from POSTGRES_PASSWORD)"
        )
    return value


def with_password(url: str) -> str:
    """``url`` with the password from NETTRADES_DB_PASSWORD_FILE, if set.

    The password never goes into an environment variable or a log.
    """
    path = os.environ.get("NETTRADES_DB_PASSWORD_FILE", "").strip()
    if not path:
        return url
    try:
        with open(path) as f:
            password = f.read().strip()
    except OSError as e:
        raise RuntimeError(
            f"NETTRADES_DB_PASSWORD_FILE can't be read: {e.strerror}"
        ) from None
    if not password:
        raise RuntimeError("NETTRADES_DB_PASSWORD_FILE is empty")
    return make_conninfo(url, password=password)


def check_timeout() -> float:
    """Seconds /ready waits for each database (NETTRADES_DB_CHECK_TIMEOUT)."""
    try:
        value = float(
            os.environ.get("NETTRADES_DB_CHECK_TIMEOUT", DEFAULT_CHECK_TIMEOUT)
        )
    except ValueError:
        return DEFAULT_CHECK_TIMEOUT
    return value if value > 0 else DEFAULT_CHECK_TIMEOUT


@dataclass
class Pools:
    infra: AsyncConnectionPool
    checkpoints: AsyncConnectionPool

    def named(self) -> dict:
        return {"nettrades_infra": self.infra, "checkpoints": self.checkpoints}


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


async def open_pools() -> Pools:
    """Open both pools, waiting for each to have a working connection.

    Raises if a database cannot be reached within NETTRADES_DB_CONNECT_TIMEOUT:
    the control plane must not serve without its state (fail loud, ADR-007).
    """
    infra_url = with_password(_required_url("INFRA_DATABASE_URL"))
    checkpoint_url = with_password(_required_url("CHECKPOINT_DATABASE_URL"))
    max_size = _int_env("NETTRADES_DB_POOL_MAX", 10)
    timeout = float(_int_env("NETTRADES_DB_CONNECT_TIMEOUT", 30))
    infra = AsyncConnectionPool(
        infra_url,
        min_size=1,
        max_size=max_size,
        open=False,
        name="nettrades_infra",
    )
    # LangGraph's AsyncPostgresSaver needs autocommit (its setup() runs
    # CREATE INDEX CONCURRENTLY), dict rows, and no prepared statements when
    # it shares connections from a pool.
    checkpoints = AsyncConnectionPool(
        checkpoint_url,
        min_size=1,
        max_size=max_size,
        open=False,
        name="checkpoints",
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    try:
        await infra.open(wait=True, timeout=timeout)
        await checkpoints.open(wait=True, timeout=timeout)
    except Exception:
        await asyncio.gather(infra.close(), checkpoints.close(), return_exceptions=True)
        raise
    logger.info(
        "Database pools open: nettrades_infra, checkpoints (max %d each)", max_size
    )
    return Pools(infra=infra, checkpoints=checkpoints)


@contextlib.asynccontextmanager
async def alone(pool: AsyncConnectionPool, what: str, *, within: float = 60.0):
    """Do ``what`` while no other replica does it. Raises TimeoutError when
    another one is still at it after ``within`` seconds.

    The lock belongs to a transaction of this connection, so it ends with it,
    also when this process is gone, and it works through PgBouncer. Take the
    pool of another database than the one the work is done in: a CREATE INDEX
    CONCURRENTLY waits for the transactions that are open in its own.
    """
    number = zlib.crc32(what.encode())  # the lock's name for PostgreSQL
    async with pool.connection() as conn, conn.transaction():
        async with asyncio.timeout(within):
            while True:
                cur = await conn.execute(
                    f"SELECT 1 AS mine WHERE pg_try_advisory_xact_lock({number})"
                )
                if await cur.fetchone():
                    break
                await asyncio.sleep(0.1)
        yield


async def close_pools(pools: Pools | None) -> None:
    if pools is None:
        return
    await asyncio.gather(
        pools.infra.close(), pools.checkpoints.close(), return_exceptions=True
    )


async def _check(pool: AsyncConnectionPool) -> bool:
    async def probe() -> None:
        async with pool.connection() as conn:
            await conn.execute("SELECT 1")

    try:
        await asyncio.wait_for(probe(), timeout=check_timeout())
        return True
    except Exception as e:  # reported as "unavailable"; detail only in the log
        logger.warning("Database check failed for %s: %s", pool.name, type(e).__name__)
        return False


async def check_pools(pools: Pools | None) -> dict:
    """{"nettrades_infra": "ok"|"unavailable", "checkpoints": ...}"""
    if pools is None:
        return {"nettrades_infra": "unavailable", "checkpoints": "unavailable"}
    names = list(pools.named())
    results = await asyncio.gather(*(_check(p) for p in pools.named().values()))
    return {n: ("ok" if ok else "unavailable") for n, ok in zip(names, results)}
