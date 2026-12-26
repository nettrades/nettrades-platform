# =============================================================================
# FILE: src/core/changes.py
# PURPOSE:
#   Changes reach every replica of the Coordinator at once (#275).
#
#   A replica keeps some settings in memory, so that no request waits for the
#   database: the operational mode, the inference providers, the routing
#   policy, the rules for the models, and the NODEs' credentials. The database
#   announces a change of them on the channel nettrades_changes when its
#   transaction commits (triggers of migration 0024), and each replica has one
#   Listener that reads them again.
#
#   This makes changes quick; nothing depends on it. Each setting still has a
#   time after which it is read again or no longer trusted, so a replica whose
#   listener is away is only slower to notice.
#
#   The connection is the listener's own and stays open: LISTEN belongs to a
#   connection, so it can't come from a pool, nor go through PgBouncer in
#   transaction mode. After a break the listener connects again, at growing
#   intervals, and then reads everything again, because what was announced
#   meanwhile is gone.
#
#   Several changes in a row are one reading. NOTIFY is only for what
#   administrators change, never for what happens with every request: it makes
#   commits in the database wait for each other for a moment.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import logging
import random
from typing import Awaitable, Callable, Optional

import psycopg

_logger = logging.getLogger(__name__)

CHANNEL = "nettrades_changes"

# The connection is tried this often while it is quiet, so that one that is
# gone without a word is noticed.
QUIET_SECONDS = 20.0
ANSWER_WITHIN_SECONDS = 5.0
# Between two attempts to connect: doubled each time, up to the second value.
AGAIN_AFTER_SECONDS = (0.5, 30.0)

# What to do about changes: gets what was announced ("operational_mode",
# "node:nd-..."), or None for "anything may have changed".
Apply = Callable[[Optional[set[str]]], Awaitable[None]]


class Listener:
    """Hears of changes and applies them in this process, until stop()."""

    def __init__(self, conninfo: str, apply: Apply, *, quiet: float = QUIET_SECONDS):
        self._conninfo, self._apply, self._quiet = conninfo, apply, quiet
        self._announced: Optional[set[str]] = set()
        self._news = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._connection: Optional[psycopg.AsyncConnection] = None
        self.listening = False

    async def start(self) -> None:
        """Begin to listen, then return: what the caller reads after this can't
        miss a change. When the database can't be reached now, the listener
        goes on trying, and has everything read once it is."""
        try:
            self._connection = await self._connect()
            self.listening = True
        except Exception as e:
            _logger.warning("not hearing of changes yet: %s", type(e).__name__)
        self._tasks = [
            asyncio.create_task(self._listen_always()),
            asyncio.create_task(self._apply_always()),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        if self._connection is not None:
            await self._connection.close()

    def _note(self, what: Optional[str]) -> None:
        if what is None:
            self._announced = None
        elif self._announced is not None:
            self._announced.add(what)
        self._news.set()

    async def _apply_always(self) -> None:
        while True:
            await self._news.wait()
            self._news.clear()
            announced, self._announced = self._announced, set()
            try:
                await self._apply(announced)
            except Exception as e:
                _logger.error("a change was not applied: %s", type(e).__name__)

    async def _listen_always(self) -> None:
        first, longest = AGAIN_AFTER_SECONDS
        wait = first
        while True:
            try:
                await self._listen()
            except Exception as e:
                # Only the kind: the text can name the database's address.
                if self.listening or wait == first:
                    _logger.warning(
                        "not hearing of changes, trying again: %s", type(e).__name__
                    )
            if self.listening:
                self.listening, wait = False, first
            # Not all replicas at the same moment.
            await asyncio.sleep(wait * random.uniform(0.5, 1.0))
            wait = min(wait * 2, longest)

    async def _connect(self) -> psycopg.AsyncConnection:
        connection = await psycopg.AsyncConnection.connect(
            self._conninfo,
            autocommit=True,
            connect_timeout=int(ANSWER_WITHIN_SECONDS),
            application_name="nettrades-changes",
        )
        try:
            await connection.execute(f"LISTEN {CHANNEL}")
        except BaseException:
            await connection.close()
            raise
        return connection

    async def _listen(self) -> None:
        connection, self._connection = self._connection, None
        if connection is None:
            connection = await self._connect()
            self.listening = True
            self._note(None)
        async with connection:
            while True:
                async for notice in connection.notifies(timeout=self._quiet):
                    self._note(notice.payload)
                async with asyncio.timeout(ANSWER_WITHIN_SECONDS):
                    await connection.execute("SELECT 1")
