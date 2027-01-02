# =============================================================================
# FILE: nettrades-connectors/gateway/access.py
# PURPOSE:
#   What the gateway knows of a connection. It is all in OpenBao, so the
#   gateway has no database and any number of replicas can run:
#
#     secret/nettrades-connections/<name>/access  the kind, the address, the
#                                                 credential
#     secret/nettrades-connections/<name>/rules   whether it is on, and what
#                                                 may be asked; of a database,
#                                                 the views that are open
#
#   The Coordinator writes both and can't read them. The gateway reads them and
#   can't write. So no service but this one ever has the credential of a
#   business system, and the address belongs to the credential: neither can be
#   changed without giving the other again.
#
#   A connection can ask as each person (#844, "each" in its rules). Then the
#   caller names the access of that person as well:
#
#     secret/nettrades-connections/own-<id>/access  the address that it is for,
#                                                   and that person's credential
#
#   Everything else comes from the connection. Such a connection is never asked
#   with its own credential, and a person's credential goes only to the address
#   that it was given for.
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
from typing import Any, Optional

import httpx
from adapters import ADAPTERS, OWN

from .errors import ConnectorError

NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
REMEMBER = 20.0
OWN_ACCESS = "own-"  # the access of a person
_NONE = "there is no such connection"
MOST = 200  # connections kept open


def _no_store() -> ConnectorError:
    return ConnectorError("unavailable", "the credential store can't be reached")


def _under(adapter, rules: dict):
    return adapter.under(rules) if hasattr(adapter, "under") else adapter


class Connection:
    """An adapter with the access and the rules as they were read."""

    def __init__(self, access: dict, version, adapter):
        self.access = access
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

    async def _refresh(self, name: str, of: Optional[Connection]) -> Connection:
        if of is None:
            (access, version), (rules, _) = await asyncio.gather(
                self._read(name, "access"), self._read(name, "rules")
            )
        else:
            access, version, rules = *await self._read(name, "access"), None
        if access is None:
            await self._forget(name)
            raise ConnectorError(
                "not_connected",
                "there is no access of this person" if of else _NONE,
            )
        if of is not None:
            if access.get("endpoint") != of.access["endpoint"]:
                await self._forget(name)
                raise ConnectorError(
                    "not_connected",
                    "the address of this system has changed, so this person has to"
                    " connect again",
                )
            mine = {k: access.get(k) for k in ("api_key", "user")}
            access, version = of.access | mine, (of.access_version, version)
        found = self._open.get(name)
        if found is None or found.access_version != version:
            await self._forget(name)
            kind = access.get("kind")
            adapter = (ADAPTERS | OWN).get(kind)
            # A mail server may know this computer without a password, and a web
            # search that the organisation runs itself needs none.
            keyless = kind in OWN or str(kind).startswith("web-")
            needed = ("endpoint",) if keyless else ("endpoint", "api_key")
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

    async def get(
        self, name: str, *, fresh: bool = False, of: Optional[Connection] = None
    ) -> Connection:
        """of: the connection that this access of a person is for."""
        if not NAME.fullmatch(name):
            raise ConnectorError("not_connected", _NONE)
        found = self._open.get(name)
        if found and not fresh and self._clock() - found.read_at < REMEMBER:
            return found
        async with self._locks.setdefault(name, asyncio.Lock()):
            found = self._open.get(name)
            if found and not fresh and self._clock() - found.read_at < REMEMBER:
                return found  # another request has just read it
            return await self._refresh(name, of)

    async def _use(self, found: Connection, work):
        found.busy += 1
        try:
            return await work
        finally:
            found.busy -= 1
            if found.gone and not found.busy:
                await found.adapter.close()

    async def _own(self, found: Connection, own: str, *, fresh=False) -> Connection:
        if not own.startswith(OWN_ACCESS):
            raise ConnectorError("invalid", "this isn't the access of a person")
        return await self.get(own, fresh=fresh, of=found)

    async def _allowed(
        self, name: str, capability: str, own: Optional[str], *, fresh: bool = False
    ) -> tuple[Connection, Any]:
        """The connection, or this person's access to it, when the rules let it
        be asked for this, and the adapter that keeps to these rules."""
        found = await self.get(name, fresh=fresh)
        if found.rules.get("enabled") is not True:
            raise ConnectorError("not_allowed", "this connection is switched off")
        if capability not in (found.rules.get("capabilities") or []):
            raise ConnectorError(
                "not_allowed", f"{capability} isn't switched on for this connection"
            )
        if (found.rules.get("each") is True) != (own is not None):
            raise ConnectorError(
                "not_allowed",
                (
                    "this connection is asked with one credential for all"
                    if own is not None
                    else "this connection is asked with the credential of each person"
                ),
            )
        rules = found.rules
        if own is not None:
            found = await self._own(found, own)
        # A person's access has no rules of its own: those of the connection count.
        return found, _under(found.adapter, rules)

    async def call(
        self, name: str, capability: str, arguments: dict, own: Optional[str] = None
    ) -> dict:
        found, adapter = await self._allowed(name, capability, own)
        return await self._use(found, adapter.call(capability, arguments))

    async def change(
        self,
        name: str,
        capability: str,
        arguments: dict,
        own: Optional[str] = None,
        seen: Optional[dict] = None,
    ) -> dict:
        """What a change would do, for a person to see: the record and each
        field, before and after. With what they have seen, it is made; when it
        would do something else by now, it isn't. The rules are read again for
        it, so what was switched off is off at once."""
        found, adapter = await self._allowed(name, capability, own, fresh=True)
        look = getattr(adapter, "look", None)
        if look is None:
            raise ConnectorError("not_there", "this system can only be read")

        async def work():
            now = await look(capability, arguments)
            if seen is None:
                return now
            if now != seen:
                raise ConnectorError(
                    "changed",
                    "somebody has changed it in the system meanwhile, so nothing was"
                    " done",
                )
            return await adapter.change(capability, arguments)

        return await self._use(found, work())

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

    async def test(self, name: str, own: Optional[str] = None) -> dict:
        found = await self.get(name, fresh=True)
        adapter = _under(found.adapter, found.rules)
        if own is not None:
            # Without the rules: a person may see less than is open for others.
            found = await self._own(found, own, fresh=True)
            adapter = found.adapter

        async def work():
            said = await adapter.test()
            can_change = getattr(adapter, "can_change", None)
            if can_change is not None:
                said["capabilities"] |= await can_change()
            return said

        return await self._use(found, work())

    async def views(self, name: str, text: str, names: Optional[list[str]]) -> dict:
        """What an administrator could open in this system."""
        found = await self.get(name)
        if not hasattr(found.adapter, "views"):
            raise ConnectorError("not_there", "this kind of system has no views")
        try:
            return await self._use(found, found.adapter.views(text, names))
        finally:
            # What is chosen from this list becomes a rule at once.
            found.read_at = float("-inf")
