# =============================================================================
# FILE: nettrades-connectors/gateway/access.py
# PURPOSE:
#   What the gateway knows of a connection. It is all in OpenBao, so the
#   gateway has no database and any number of replicas can run:
#
#     secret/nettrades-connections/<name>/access  the kind, the address, the
#                                                 credential
#     secret/nettrades-connections/<name>/rules   whether it is on, and what
#                                                 may be asked
#
#   The Coordinator writes both and can't read them. The gateway reads them and
#   can't write. So no service but this one ever has the credential of a
#   business system, and the address belongs to the credential: neither can be
#   changed without giving the other again.
#
#   What was read counts for REMEMBER seconds. A connection that was switched
#   off is refused by the Coordinator at once, and by the gateway after that.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import Optional

import httpx
from adapters import ADAPTERS, OWN

from .errors import ConnectorError

NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
REMEMBER = 20.0
MOST = 200  # connections kept open


def _no_store() -> ConnectorError:
    return ConnectorError("unavailable", "the credential store can't be reached")


class Connection:
    """An adapter with the access and the rules as they were read."""

    def __init__(self, access: dict, version: int, adapter):
        self.access_version = version
        self.kind = access["kind"]
        self.adapter = adapter
        self.rules: dict = {}
        self.read_at = 0.0
        self.busy = 0
        self.gone = False


class Connections:
    def __init__(
        self,
        addr: str,
        token_file,
        *,
        mount: str = "secret",
        transport=None,
        systems=None,
        clock=time.monotonic,
    ):
        self._token_file = Path(token_file)
        self._mount = mount
        self._systems = systems  # in tests: the transport to business systems
        self._clock = clock
        self._store = httpx.AsyncClient(
            base_url=addr, transport=transport, timeout=5.0, follow_redirects=False
        )
        self._open: dict[str, Connection] = {}
        self._locks: dict[str, asyncio.Lock] = {}  # one for each name

    async def close(self) -> None:
        for name in list(self._open):
            await self._forget(name)
        await self._store.aclose()

    async def _read(self, name: str, part: str) -> tuple[Optional[dict], int]:
        try:
            token = self._token_file.read_text().strip()
            r = await self._store.get(
                f"/v1/{self._mount}/data/nettrades-connections/{name}/{part}",
                headers={"X-Vault-Token": token},
            )
            if r.status_code == 404:
                return None, 0
            if r.status_code != 200:
                raise _no_store()
            found = r.json()["data"]
            if not isinstance(found["data"], dict):
                return None, 0
            return found["data"], int(found["metadata"]["version"])
        except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError):
            raise _no_store() from None

    async def _forget(self, name: str) -> None:
        old = self._open.pop(name, None)
        if old is not None:
            old.gone = True
            if not old.busy:
                await old.adapter.close()

    async def _refresh(self, name: str) -> Connection:
        (access, version), (rules, _) = await asyncio.gather(
            self._read(name, "access"), self._read(name, "rules")
        )
        if access is None:
            await self._forget(name)
            raise ConnectorError("not_connected", "there is no such connection")
        found = self._open.get(name)
        if found is None or found.access_version != version:
            await self._forget(name)
            kind = access.get("kind")
            adapter = (ADAPTERS | OWN).get(kind)
            # A mail server may know this computer without a password.
            needed = ("endpoint",) if kind in OWN else ("endpoint", "api_key")
            if adapter is None or not all(
                isinstance(access.get(k), str) and access[k] for k in needed
            ):
                raise ConnectorError("not_connected", "this connection isn't complete")
            found = Connection(
                access, version, adapter(access, transport=self._systems)
            )
            while len(self._open) >= MOST:
                await self._forget(next(iter(self._open)))
            self._open[name] = found
        found.rules = rules or {}
        found.read_at = self._clock()
        return found

    async def get(self, name: str, *, fresh: bool = False) -> Connection:
        if not NAME.fullmatch(name):
            raise ConnectorError("not_connected", "there is no such connection")
        found = self._open.get(name)
        if found and not fresh and self._clock() - found.read_at < REMEMBER:
            return found
        async with self._locks.setdefault(name, asyncio.Lock()):
            found = self._open.get(name)
            if found and not fresh and self._clock() - found.read_at < REMEMBER:
                return found  # another request has just read it
            return await self._refresh(name)

    async def _use(self, found: Connection, work):
        found.busy += 1
        try:
            return await work
        finally:
            found.busy -= 1
            if found.gone and not found.busy:
                await found.adapter.close()

    async def call(self, name: str, capability: str, arguments: dict) -> dict:
        found = await self.get(name)
        if found.rules.get("enabled") is not True:
            raise ConnectorError("not_allowed", "this connection is switched off")
        if capability not in (found.rules.get("capabilities") or []):
            raise ConnectorError(
                "not_allowed", f"{capability} isn't switched on for this connection"
            )
        return await self._use(found, found.adapter.call(capability, arguments))

    async def send(self, name: str, mails: list) -> dict:
        """Mails, through a connection that is a mail server. The sender is the
        one of the rules: a caller can't choose another."""
        found = await self.get(name)
        if found.kind not in OWN:
            raise ConnectorError("not_connected", "this isn't a mail server")
        if found.rules.get("enabled") is not True:
            raise ConnectorError("not_allowed", "the mail server is switched off")
        sender = found.rules.get("sender"), found.rules.get("sender_name") or ""
        return await self._use(found, found.adapter.send(mails, *sender))

    async def test(self, name: str) -> dict:
        found = await self.get(name, fresh=True)
        return await self._use(found, found.adapter.test())
