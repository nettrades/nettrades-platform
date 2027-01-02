# =============================================================================
# FILE: src/core/connections.py
# PURPOSE:
#   The organisation's business systems, such as its ERP or CRM, as the
#   platform sees them (#267, ADR-043). They are asked through the Connector
#   Gateway (nettrades-connectors/), a service of its own; nothing here speaks
#   to such a system or knows a vendor's name.
#
#       found = await connections.ask(pool, "crm.leads.search",
#                                     {"text": "office"}, workspace_id=...,
#                                     asked_by=...)
#       found["answers"]   [{"connection", "title", "rows", "more"}]
#       found["failed"]    [{"connection", "title", "kind", "message"}]
#
#   WHERE THINGS ARE. The address, what may be asked and by which workspaces:
#   in nettrades_connection (migration 0037). The credential: in OpenBao. This
#   service can write it there and can't read it again, so it can't lose it
#   either. Address and credential are changed together or not at all.
#
#   WHO MAY ASK. A connection answers only when it is switched on, for the
#   capabilities that an administrator has ticked, and for the workspaces it is
#   for. In 100% Sovereign AI only systems in the organisation's own place are
#   asked. The gateway checks the first two again.
#
#   WITH WHOSE RIGHTS (#844). A connection asks with one credential for
#   everybody, or as each person: then everybody gives one of their own
#   (own_access.py), and what they may see there is what they get. Without it
#   nothing is asked. It never falls back to the credential of the connection,
#   and the gateway refuses that too.
#
#   A DATABASE (#764) answers from the views that an administrator opened, and
#   only from their open columns. They are part of the rules, so the gateway
#   has them as well. The types of the columns come from the database.
#
#   QUESTIONS HERE. ask() only reads. Changes are capabilities too, ticked in
#   the same way, but each one waits for a person's yes: connected_changes.py
#   (#293). changes() says which is which, and offered() leaves them out.
#
#   A system that is away makes one answer fail, and nothing else: no start, no
#   health check and no route waits for it.
#
#   ORDER. OpenBao is written before the database, and never while a transaction
#   is open. A question has to pass the rules in both, so whatever stops in
#   between, nothing is open that shouldn't be. test() writes the rules again.
#
#   Every question is recorded in nettrades_egress_audit: who, when, which kind
#   of question and how it went. Never the question or the answer.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import secrets
import ssl
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import agent_stop
import connection_steps
import egress
import inference_providers
import jobs
import notifications
import operational_mode
import settings

_logger = logging.getLogger(__name__)

CHECK_JOB = "connections.check"
TESTS_AT_ONCE = 5
ASKS_AS = ("one", "each")  # with one credential for all, or that of each person
PLACES = ("own", "cloud")  # the organisation's own computers, or a provider's
# The gateway gives an answer or a reason within its own limits (20 seconds for
# its turn, 20 for the answer); this is the end of all patience.
TIMEOUT = httpx.Timeout(60.0, connect=3.0)
AT_ONCE = 5  # systems asked at the same time for one question
MAX_VIEWS = 100  # open in one database, with this many columns together:
MAX_COLUMNS = 2_000
_QUERY = "data.views.query"
# The kinds of system that have no web address, with the usual port.
_PORTS = {"postgresql": 5432}
WARN_DAYS = (14, 3)  # before a credential ends
MAX_CONNECTIONS = 100
_NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
WEB = "web-"  # a kind that searches the web, and no business system (web_search.py)
WEB_SEARCH = "web.search"
WEB_ALLOWED = "web.search"  # the setting
_CAPABILITY = re.compile(r"[a-z]+(\.[a-z_]+){1,3}")
OWN = "own-"  # the credential of one person (own_access.py)
_CHECK = "check-"  # the credential of a connection that is being tried
_PLATFORM = "nettrades-"  # what the platform itself uses, such as the mail server
# A change looks at the record and then changes it: two turns and two answers,
# and the answers before them. Whoever hears nothing has to say "unknown".
CHANGING = httpx.Timeout(150.0, connect=3.0)
# The last words of the capabilities that only read. Another one changes
# something, also when this Coordinator has never heard of it.
_READS = ("search", "query", "list")
NOT_YOURS = (
    "you haven't connected your own access to it yet. The page with your API keys"
    " has the way"
)
SENDING = httpx.Timeout(200.0, connect=3.0)  # longer than the gateway may take


class ConnectionProblem(Exception):
    """Base class; the message is safe to show."""


class Invalid(ConnectionProblem):
    """A value is not valid (422)."""


class Refused(ConnectionProblem):
    """The system, or the mode, doesn't allow it (422)."""


class Exists(ConnectionProblem):
    """The name is taken (409)."""


class NotFound(ConnectionProblem):
    """There is no such connection (404)."""


class Unavailable(ConnectionProblem):
    """The gateway or OpenBao can't be reached (503)."""


class NoAnswer(Unavailable):
    """The gateway got the request and nobody knows what became of it."""


class NotConnected(ConnectionProblem):
    """No connection answers this kind of question for this workspace."""


class _Failed(Exception):
    """What the gateway says about one system."""

    def __init__(self, kind: str, message: str, step: object = ""):
        super().__init__(message)
        self.kind = kind
        self.step = connection_steps.known(step)  # how far the connection came


# -----------------------------------------------------------------------------
# OpenBao: written, never read
# -----------------------------------------------------------------------------
class Store(inference_providers.OpenBaoCredentialStore):
    """secret/nettrades-connections/<name>/access and /rules."""

    async def put(self, name: str, part: str, data: dict, *, new: bool = False):
        """new: nothing may be there yet (check-and-set 0)."""
        r = await self._call(
            "POST",
            f"/v1/{self._mount}/data/nettrades-connections/{name}/{part}",
            json={"data": data} | ({"options": {"cas": 0}} if new else {}),
        )
        if new and r.status_code == 400 and "check-and-set" in r.text:
            raise Exists(f"there is a credential for {name!r} already")
        if r.status_code not in (200, 204):
            raise Unavailable(f"OpenBao refused the write (HTTP {r.status_code})")

    async def forget(self, name: str) -> None:
        for part in ("rules", "access"):
            r = await self._call(
                "DELETE",
                f"/v1/{self._mount}/metadata/nettrades-connections/{name}/{part}",
            )
            if r.status_code not in (200, 204, 404):
                raise Unavailable(f"OpenBao refused the delete (HTTP {r.status_code})")

    async def _call(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            return await super()._call(method, path, **kw)
        except inference_providers.CredentialStoreError as e:
            raise Unavailable(str(e)) from None


# -----------------------------------------------------------------------------
# The gateway
# -----------------------------------------------------------------------------
class Gateway:
    def __init__(self, url: str, key_file: str, *, transport=None):
        self._key_file = Path(key_file) if key_file else None
        self._client = egress.Client(
            installation=True,
            base_url=url,
            transport=transport,
            timeout=TIMEOUT,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _ask(
        self, method: str, path: str, body: Optional[dict] = None, timeout=TIMEOUT
    ) -> dict:
        try:
            key = self._key_file.read_text().strip() if self._key_file else ""
        except OSError:
            key = ""
        if not key:
            raise Unavailable("the Connector Gateway isn't set up")
        try:
            r = await self._client.request(
                method,
                path,
                json=body,
                headers={"Authorization": f"Bearer {key}"},
                timeout=timeout,
            )
            answer = r.json()
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise Unavailable("the Connector Gateway can't be reached") from None
        except (httpx.HTTPError, ValueError):
            raise NoAnswer("the Connector Gateway doesn't answer") from None
        if r.status_code == 200:
            return answer
        error = answer.get("error") if isinstance(answer, dict) else None
        if r.status_code == 401 or not isinstance(error, dict):
            raise Unavailable("the Connector Gateway refuses the Coordinator")
        if error.get("kind") == "unavailable":
            raise Unavailable(str(error.get("message")))
        raise _Failed(
            str(error.get("kind")), str(error.get("message")), error.get("step")
        )

    async def capabilities(self) -> dict:
        return await self._ask("GET", "/v1/capabilities")

    async def test(self, name: str, own: Optional[str] = None) -> dict:
        body = {"own": own} if own else None
        return await self._ask("POST", f"/v1/connections/{name}/test", body)

    async def call(
        self, name: str, capability: str, arguments: dict, own: Optional[str] = None
    ) -> dict:
        body = {"capability": capability, "arguments": arguments}
        body |= {"own": own} if own else {}
        return await self._ask("POST", f"/v1/connections/{name}/call", body)

    async def change(
        self,
        name: str,
        capability: str,
        arguments: dict,
        own: Optional[str],
        seen: Optional[dict],
    ) -> dict:
        """What it would do. With seen, that answer again: do it."""
        body = {"capability": capability, "arguments": arguments, "seen": seen}
        body |= {"own": own} if own else {}
        return await self._ask("POST", f"/v1/connections/{name}/change", body, CHANGING)

    async def views(self, name: str, **which) -> dict:
        return await self._ask("POST", f"/v1/connections/{name}/views", which)

    async def send(self, name: str, mails: list[dict]) -> dict:
        body = {"mails": mails}
        path = f"/v1/connections/{name}/send"
        return (await self._ask("POST", path, body, SENDING))["mails"]


_store: Optional[Store] = None
_gateway: Optional[Gateway] = None


def configure(store: Optional[Store], gateway: Optional[Gateway]) -> None:
    global _store, _gateway
    _store, _gateway = store, gateway


def configure_from(env) -> None:
    configure(
        Store.from_env(env),
        Gateway(
            env.get("NETTRADES_GATEWAY_URL") or "http://connector-gateway:8080",
            env.get("NETTRADES_GATEWAY_KEY_FILE", ""),
        ),
    )


async def close() -> None:
    if _gateway is not None:
        await _gateway.close()
    configure(None, None)


def _ready() -> tuple[Store, Gateway]:
    if _store is None or _gateway is None:
        raise Unavailable("connections aren't set up on this server")
    return _store, _gateway


# -----------------------------------------------------------------------------
# What an administrator gives
# -----------------------------------------------------------------------------
def _text(value: Any, what: str, most: int, *, empty: bool = False) -> str:
    text = value.strip() if isinstance(value, str) else None
    if text is None or len(text) > most or not (text or empty):
        raise Invalid(f"{what} must be a text of up to {most} characters")
    if any(ord(c) < 32 for c in text):
        raise Invalid(f"{what} must be one line")
    return text


def certificate(ca: Any) -> str:
    """The organisation's own authority, or ""."""
    if not ca:
        return ""
    if not isinstance(ca, str) or len(ca) > 20_000:
        raise Invalid("ca must be a certificate in PEM")
    try:
        ssl.create_default_context(cadata=ca)
    except (ssl.SSLError, ValueError):
        raise Invalid("ca must be a certificate in PEM") from None
    return ca


def credential(key: Any) -> str:
    if not isinstance(key, str) or not 8 <= len(key) <= 4096 or key != key.strip():
        raise Invalid("api_key must be 8 to 4096 characters, without spaces around it")
    return key


def _database(endpoint: Any, scheme: str) -> str:
    """scheme://host:port, and nothing else in it."""
    try:
        u = urlsplit(endpoint.strip() if isinstance(endpoint, str) else "")
        host, port = u.hostname, u.port
    except ValueError:
        host = None
    if not host or len(endpoint) > 300 or u.scheme != scheme:
        raise Invalid(f"endpoint must be an address such as {scheme}://db.example.org")
    if "@" in u.netloc or u.path.strip("/") or u.query or u.fragment:
        raise Invalid(
            "endpoint must hold only the host and the port; the database, the user"
            " name and the password have fields of their own"
        )
    return f"{scheme}://{f'[{host}]' if ':' in host else host}" + (
        f":{port}" if port else ""
    )


def _access(spec: dict) -> dict:
    """The address with the credential, checked."""
    kind = _text(spec.get("kind"), "kind", 40)
    try:
        endpoint = (
            _database(spec.get("endpoint"), kind)
            if kind in _PORTS
            else inference_providers.normalise_endpoint(spec.get("endpoint"))
        )
    except inference_providers.Invalid as e:
        raise Invalid(str(e)) from None
    return {
        "kind": kind,
        "endpoint": endpoint,
        "database": _text(spec.get("database") or "", "database", 100, empty=True),
        "user": _text(spec.get("user") or "", "user", 200, empty=True),
        # A web search that the organisation runs itself may need none. The gateway
        # says so when one is missing.
        "api_key": (
            ""
            if kind.startswith(WEB) and not spec.get("api_key")
            else credential(spec.get("api_key"))
        ),
        "ca": certificate(spec.get("ca")),
    }


def _day(value: Any) -> Optional[dt.date]:
    if value in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise Invalid("key_ends_on must be a date, such as 2027-03-31") from None


def _views(value: Any) -> dict[str, dict]:
    """What an administrator wants to open: {view: {"about", "columns"}}."""
    if not isinstance(value, dict) or len(value) > MAX_VIEWS:
        raise Invalid(f"views must be an object with up to {MAX_VIEWS} views")
    wanted = {}
    for name, v in value.items():
        columns = v.get("columns") if isinstance(v, dict) else None
        if (
            not isinstance(columns, list)
            or not 1 <= len(columns) <= 100
            or not all(isinstance(c, str) for c in columns)
            or len(set(columns)) < len(columns)
        ):
            raise Invalid(f"{str(name)[:130]}: open 1 to 100 distinct columns")
        about = _text(v.get("about") or "", "about", 300, empty=True)
        wanted[name] = {"about": about, "columns": columns}
    if sum(len(v["columns"]) for v in wanted.values()) > MAX_COLUMNS:
        raise Invalid(f"open up to {MAX_COLUMNS} columns in all views together")
    return wanted


async def _use_of(cur, spec: dict) -> dict:
    """Who may ask what: capabilities, workspaces, enabled."""
    capabilities = spec.get("capabilities")
    if (
        not isinstance(capabilities, list)
        or len(capabilities) > 100
        or not all(
            isinstance(c, str) and _CAPABILITY.fullmatch(c) for c in capabilities
        )
    ):
        raise Invalid("capabilities must be a list of names")
    workspaces = spec.get("workspaces")
    if workspaces is not None:
        if (
            not isinstance(workspaces, list)
            or not 1 <= len(workspaces) <= 1000
            or not all(isinstance(w, str) for w in workspaces)
        ):
            raise Invalid("workspaces must be a list of IDs, or null for all")
        workspaces = sorted(set(workspaces))
        await cur.execute(
            "SELECT count(*) AS n FROM nettrades_workspace WHERE workspace_id = ANY(%s)",
            (workspaces,),
        )
        if (await cur.fetchone())["n"] != len(workspaces):
            raise Invalid("one of the workspaces doesn't exist")
    if not isinstance(spec.get("enabled"), bool):
        raise Invalid("enabled must be true or false")
    if spec.get("asks_as") not in (None, *ASKS_AS):
        raise Invalid(f"asks_as must be one of {', '.join(ASKS_AS)}")
    return {
        "title": _text(spec.get("title"), "title", 100),
        "capabilities": sorted(set(capabilities)),
        "workspaces": workspaces,
        "enabled": spec["enabled"],
        "asks_as": spec.get("asks_as"),
        "views": None if spec.get("views") is None else _views(spec["views"]),
    }


# -----------------------------------------------------------------------------
# Database
# -----------------------------------------------------------------------------
_COLUMNS = (
    "name, title, kind, endpoint, place, capabilities, workspaces, enabled, asks_as,"
    " views, available,"
    " version, status, last_test_at, last_test_error, last_test_step, key_ends_on, created_by,"
    " created_at, changed_by, changed_at"
)


async def _record(cur, action: str, name: str, detail: dict, changed_by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_connection_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, name, Jsonb(detail), changed_by),
    )


async def listed(pool) -> list[dict]:
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"SELECT {_COLUMNS} FROM nettrades_connection ORDER BY title, name"
        )
        return await cur.fetchall()


async def _get(cur, name: str) -> dict:
    await cur.execute(
        f"SELECT {_COLUMNS} FROM nettrades_connection WHERE name = %s FOR UPDATE",
        (name,),
    )
    found = await cur.fetchone()
    if found is None:
        raise NotFound("there is no such connection")
    return found


async def _put_rules(store: Store, name: str, row: dict) -> None:
    rules = {k: row[k] for k in ("enabled", "capabilities", "views")}
    rules["each"] = row["asks_as"] == "each"
    await store.put(name, "rules", rules)


async def _forget(store: Store, name: str) -> None:
    try:
        await store.forget(name)
    except Unavailable:
        _logger.error("the credential of the connection %s was not removed", name)


def searches_the_web(connection: dict) -> bool:
    return connection.get("kind", "").startswith(WEB)


async def _allowed_place(pool, place: str, kind: str = "") -> None:
    """100% Sovereign AI: nothing leaves the organisation's own computers. What
    searches the web has a setting of its own instead, in every mode: the words
    of a search leave wherever the service runs."""
    if kind.startswith(WEB):
        if not await settings.value(pool, WEB_ALLOWED):
            raise Refused(
                "searching the web is switched off. An administrator can allow it"
                " under Settings"
            )
        return
    mode = operational_mode.normalise((await operational_mode.read(pool))["mode"])
    if place != "own" and mode == operational_mode.SOVEREIGN:
        raise Refused(
            "in the mode 100% Sovereign AI only systems on the organisation's own"
            " computers are asked"
        )


def to_system(
    pool, there: dict, purpose: str, by: str, workspace_id: Optional[str] = None
):
    """Around each question to the gateway that makes it contact a system
    (egress.leaving). ``there`` is a connection: its name, endpoint and place."""
    u = urlsplit(there["endpoint"])
    own = there["place"] == "own" and not searches_the_web(there)
    why = egress.Reason(purpose, by=by, workspace_id=workspace_id, own=own)
    return egress.leaving(
        pool,
        u.hostname or "",
        u.port or _PORTS.get(u.scheme, 443),
        u.scheme,
        why,
        connection=there["name"],
    )


async def _tried(
    pool,
    store: Store,
    gateway: Gateway,
    access: dict,
    place: str,
    by: str,
    views: Optional[dict] = None,
) -> dict:
    """What the system answers with this credential, before anything that is in
    use changes. views: what is open, which it has to be able to read. Raises
    Refused with the reason."""
    name = _CHECK + secrets.token_hex(12)
    there = {"name": "", "place": place} | {k: access[k] for k in ("kind", "endpoint")}
    try:
        await store.put(name, "access", access)
        if views:
            await store.put(name, "rules", {"enabled": False, "views": views})
        async with to_system(pool, there, "connection.test", by):
            return await gateway.test(name)
    except _Failed as e:
        raise Refused(connection_steps.explained(str(e), e.step)) from None
    finally:
        await _forget(store, name)


async def add(pool, spec: Any, *, changed_by: str) -> dict:
    """Connect a system. Its credential is tried first."""
    store, gateway = _ready()
    if not isinstance(spec, dict):
        raise Invalid("the connection must be an object")
    name = spec.get("name")
    if (
        not isinstance(name, str)
        or not _NAME.fullmatch(name)
        or name.startswith((_CHECK, _PLATFORM, OWN))
    ):
        raise Invalid(
            "name: lower-case letters, digits and '-', up to 63 characters, and not"
            f" beginning with {_CHECK}, {_PLATFORM} or {OWN}"
        )
    if spec.get("place") not in PLACES:
        raise Invalid(f"place must be one of {', '.join(PLACES)}")
    title = _text(spec.get("title"), "title", 100)
    access, ends = _access(spec), _day(spec.get("key_ends_on"))
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT count(*) AS n, count(*) FILTER (WHERE name = %s) AS taken"
            " FROM nettrades_connection",
            (name,),
        )
        there = await cur.fetchone()
    if there["taken"]:
        raise Exists(f"there is a connection named {name!r} already")
    if there["n"] >= MAX_CONNECTIONS:
        raise Refused(f"there are {MAX_CONNECTIONS} connections already")
    await _allowed_place(pool, spec["place"], access["kind"])
    found = await _tried(pool, store, gateway, access, spec["place"], changed_by)
    await store.put(name, "access", access, new=True)
    try:
        async with pool.connection() as conn, conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(
                "INSERT INTO nettrades_connection (name, title, kind, endpoint, place,"
                " available, version, last_test_at, key_ends_on, created_by, changed_by)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s, %s, %s)"
                f" RETURNING {_COLUMNS}",
                (name, title, access["kind"], access["endpoint"], spec["place"])
                + (Jsonb(found["capabilities"]), found["version"], ends)
                + (changed_by, changed_by),
            )
            row = await cur.fetchone()
            detail = {k: access[k] for k in ("kind", "endpoint")}
            await _record(
                cur, "connect", name, detail | {"place": spec["place"]}, changed_by
            )
    except Exception as e:
        await _forget(store, name)
        if isinstance(e, UniqueViolation):
            raise Exists(f"there is a connection named {name!r} already") from None
        raise
    return row


async def views(pool, name: str, text: Any, *, by: str) -> dict:
    """The views of a database that an administrator could open: {"views":
    [{"view", "about", "columns": {name: type}}], "more"}."""
    _, gateway = _ready()
    text = _text(text, "q", 100, empty=True)
    async with pool.connection() as conn:
        there = await _get(conn.cursor(row_factory=dict_row), name)
    return await _look(pool, gateway, there, by, text=text)


async def _look(pool, gateway: Gateway, there: dict, by: str, **which) -> dict:
    await _allowed_place(pool, there["place"])
    try:
        async with to_system(pool, there, "connection.views", by):
            return await gateway.views(there["name"], **which)
    except _Failed as e:
        raise Refused(str(e)) from None


async def _opened(pool, gateway: Gateway, there: dict, wanted: dict, by: str) -> dict:
    """The views that are open from now on, with the types of their columns. The
    database is asked only for what wasn't open before, so that a view can be
    closed while it is away."""
    types = {name: v["columns"] for name, v in there["views"].items()}
    new = [n for n, v in wanted.items() if set(v["columns"]) - set(types.get(n, ()))]
    if new:
        found = await _look(pool, gateway, there, by, names=new)
        types |= {v["view"]: v["columns"] for v in found["views"]}
    for name, v in wanted.items():
        for column in v["columns"]:
            if column not in types.get(name, ()):
                raise Refused(f"the account can't read {column} of {name}")
    return {
        name: v | {"columns": {c: types[name][c] for c in v["columns"]}}
        for name, v in wanted.items()
    }


async def change(pool, name: str, spec: Any, *, changed_by: str) -> dict:
    """What may be asked, by which workspaces, and whether it is on."""
    store, gateway = _ready()
    if not isinstance(spec, dict):
        raise Invalid("the change must be an object")
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        old = await _get(cur, name)
        new = await _use_of(cur, spec)
        # Left out by a caller that doesn't know it: as it was, never looser.
        new["asks_as"] = new["asks_as"] or old["asks_as"]
    if searches_the_web(old) and new["asks_as"] != "one":
        raise Invalid("the web is searched with one key for everybody")
    cannot = [c for c in new["capabilities"] if old["available"].get(c) != ""]
    if cannot:
        reason = old["available"].get(cannot[0]) or "this system doesn't have it"
        raise Refused(f"{cannot[0]}: {reason}")
    if new["views"] is None:
        new["views"] = old["views"]
    elif new["views"]:
        if _QUERY not in old["available"]:
            raise Refused("this kind of system has no views")
        new["views"] = await _opened(pool, gateway, old, new["views"], changed_by)
    if _QUERY in new["capabilities"] and not new["views"]:
        raise Invalid("open at least one view")
    await _put_rules(store, name, new)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        old = await _get(cur, name)
        await cur.execute(
            "UPDATE nettrades_connection SET title = %s, capabilities = %s,"
            " workspaces = %s, enabled = %s, asks_as = %s, views = %s, changed_by = %s,"
            " changed_at = now()"
            f" WHERE name = %s RETURNING {_COLUMNS}",
            (new["title"], new["capabilities"], new["workspaces"], new["enabled"])
            + (new["asks_as"], Jsonb(new["views"]), changed_by, name),
        )
        row = await cur.fetchone()
        differs = {k: v for k, v in new.items() if old[k] != v}
        if differs:
            await _record(cur, "change", name, differs, changed_by)
    return row


async def renew(pool, name: str, spec: Any, *, changed_by: str) -> dict:
    """Another credential, with the address it is for. The old one goes on
    being used when the new one doesn't work."""
    store, gateway = _ready()
    if not isinstance(spec, dict):
        raise Invalid("the credential must be an object")
    access, ends = _access(spec), _day(spec.get("key_ends_on"))
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        old = await _get(cur, name)
    if access["kind"] != old["kind"]:
        raise Invalid("a connection keeps its kind; add another one instead")
    await _allowed_place(pool, old["place"], old["kind"])
    found = await _tried(
        pool, store, gateway, access, old["place"], changed_by, old["views"]
    )
    await store.put(name, "access", access)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await _get(cur, name)
        await cur.execute(
            "UPDATE nettrades_connection SET endpoint = %s, available = %s, version = %s,"
            " status = 'ok', last_test_error = '', last_test_step = '',"
            " last_test_at = now(),"
            " key_ends_on = %s, changed_by = %s, changed_at = now()"
            f" WHERE name = %s RETURNING {_COLUMNS}",
            (access["endpoint"], Jsonb(found["capabilities"]), found["version"], ends)
            + (changed_by, name),
        )
        row = await cur.fetchone()
        await _record(
            cur, "new_credential", name, {"endpoint": access["endpoint"]}, changed_by
        )
    return row


async def remove(pool, name: str, *, changed_by: str) -> None:
    """Forget the credential and the connection."""
    store, _ = _ready()
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await _get(cur, name)
        await cur.execute("DELETE FROM nettrades_connection WHERE name = %s", (name,))
        await _record(cur, "remove", name, {}, changed_by)
    await _forget(store, name)


async def test(pool, name: str) -> dict:
    """Ask the system now whether it answers, and keep the result."""
    store, gateway = _ready()
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        old = await _get(cur, name)
    await _allowed_place(pool, old["place"], old["kind"])
    await _put_rules(store, name, old)
    try:
        async with to_system(pool, old, "connection.test", "system"):
            found, error, step = await gateway.test(name), "", ""
    except _Failed as e:
        found, error, step = None, str(e), e.step
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "UPDATE nettrades_connection SET status = %s, last_test_error = %s,"
            " last_test_step = %s, last_test_at = now(), available = coalesce(%s, available),"
            " version = coalesce(%s, version)"
            f" WHERE name = %s RETURNING {_COLUMNS}",
            ("failed" if error else "ok", error, step)
            + (
                (Jsonb(found["capabilities"]), found["version"])
                if found
                else (None,) * 2
            )
            + (name,),
        )
        row = await cur.fetchone()
        if row is None:
            raise NotFound("there is no such connection")
        if error and old["status"] == "ok" and row["enabled"]:
            await notifications.notify(
                cur,
                kind="connection",
                severity="warning",
                title=f"{row['title']} doesn't answer",
                body=error,
                link="/admin?tab=connections",
                roles=["admin"],
            )
    return row


# -----------------------------------------------------------------------------
# Asking
# -----------------------------------------------------------------------------
async def _fitting(
    pool, capability: Optional[str], workspace_id: Optional[str], view: str = ""
) -> tuple[list[dict], bool]:
    """The business systems that may be asked for this capability (None: for
    any), and whether the mode excludes others. has_view: this view is open
    there. What searches the web is never among them (web_to_ask)."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT name, title, kind, endpoint, place, capabilities, asks_as,"
            " views ? %s AS has_view"
            " FROM nettrades_connection"
            " WHERE enabled AND (%s::text IS NULL OR %s = ANY(capabilities))"
            " AND (workspaces IS NULL OR %s = ANY(workspaces)) ORDER BY name",
            (view, capability, capability, workspace_id or ""),
        )
        found = [c for c in await cur.fetchall() if not searches_the_web(c)]
    if any(c["place"] != "own" for c in found):
        try:
            await _allowed_place(pool, "cloud")
        except Refused:
            return [c for c in found if c["place"] == "own"], True
    return found, False


async def web_to_ask(pool, workspace_id: Optional[str]) -> Optional[dict]:
    """The service that searches the web for this workspace, or None: one only,
    so that the words go to one place. Of several, the first by name that
    answered its last test."""
    if _gateway is None or not await settings.value(pool, WEB_ALLOWED):
        return None
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT name, title, kind, endpoint, place FROM nettrades_connection"
            " WHERE enabled AND kind LIKE %s AND %s = ANY(capabilities)"
            " AND (workspaces IS NULL OR %s = ANY(workspaces))"
            " ORDER BY status <> 'ok', name LIMIT 1",
            (f"{WEB}%", WEB_SEARCH, workspace_id or ""),
        )
        return await cur.fetchone()


async def search_web(
    pool, service: dict, words: str, limit: int, *, workspace_id: str, asked_by: str
) -> list[dict]:
    """What the service (web_to_ask) finds for these words, which leave the
    organisation. Raises Unavailable when it finds nothing out."""
    _, gateway = _ready()
    async with to_system(pool, service, WEB_SEARCH, asked_by, workspace_id) as left:
        try:
            answer = await gateway.call(
                service["name"], WEB_SEARCH, {"text": words, "limit": limit}, None
            )
        except _Failed as e:
            left.result = e.kind
            raise Unavailable(str(e)) from None
        except Unavailable:
            left.result = "unavailable"
            raise
        left.records = len(answer["rows"])
        return answer["rows"]


async def what_can_be_asked() -> tuple[dict, str]:
    """The capabilities and the kinds of system that the gateway has, and what
    is wrong with it."""
    try:
        _, gateway = _ready()
        return await gateway.capabilities(), ""
    except (Unavailable, _Failed) as e:
        return {"kinds": [], "capabilities": {}}, str(e)


async def connected(pool, capability: str, *, workspace_id: Optional[str]) -> bool:
    """Whether there is a system to ask."""
    return _gateway is not None and bool(
        (await _fitting(pool, capability, workspace_id))[0]
    )


async def own_accesses(pool, names: list[str], person: Optional[str]) -> dict:
    """Connection -> the name of this person's credential in the vault. None of
    somebody whose account is closed."""
    if not person:
        return {}
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT a.connection, a.vault_name FROM nettrades_connection_access a"
            " JOIN nettrades_principal p USING (principal_id)"
            " WHERE a.principal_id = %s AND a.connection = ANY(%s)"
            " AND p.disabled_at IS NULL",
            (person, names),
        )
        return dict(await cur.fetchall())


def changes(capability: str) -> bool:
    """Whether it changes something in the system, rather than only reads."""
    return capability.rpartition(".")[2] not in _READS


async def offered(
    pool, *, workspace_id: Optional[str], to_change: bool = False
) -> dict[str, list[str]]:
    """What may be asked in this workspace now, or with to_change what may be
    changed: each capability with the titles of the systems that have it."""
    found: dict[str, list[str]] = {}
    for c in (await _fitting(pool, None, workspace_id))[0]:
        for capability in c["capabilities"]:
            if changes(capability) == to_change:
                found.setdefault(capability, []).append(c["title"])
    return found


async def ask(
    pool,
    capability: str,
    arguments: dict,
    *,
    workspace_id: Optional[str],
    asked_by: str,
    person: Optional[str] = None,
    connection: Optional[str] = None,
) -> dict:
    """Ask every system that may answer this, or only the one named: an ID that
    came from a system means something only there. person: the principal ID of
    somebody who is signed in, for the systems that are asked as each person.
    Raises NotConnected when there is none, Unavailable when the gateway is
    away, and agent_stop.Stopped while an administrator has stopped the
    agents."""
    if await agent_stop.in_force(pool):
        raise agent_stop.Stopped()
    view = arguments.get("view") if isinstance(arguments, dict) else None
    view = view if isinstance(view, str) and "\0" not in view else ""
    fitting, others = await _fitting(pool, capability, workspace_id, view)
    # A question about a view is for the databases that have it. When none has,
    # they all refuse it, and the record says so.
    fitting = [c for c in fitting if c["has_view"]] or fitting
    if connection is not None:
        fitting = [c for c in fitting if c["name"] == connection]
    if not fitting:
        raise NotConnected(
            "the connected system isn't on the organisation's own computers, so it"
            " isn't asked in the mode 100% Sovereign AI"
            if others
            else "no business system is connected for this"
        )
    _, gateway = _ready()
    turns = asyncio.Semaphore(AT_ONCE)
    each = [c["name"] for c in fitting if c["asks_as"] == "each"]
    theirs = await own_accesses(pool, each, person) if each else {}

    async def one(connection: dict) -> dict:
        async with turns:
            named = {"connection": connection["name"], "title": connection["title"]}
            own = theirs.get(connection["name"])
            if own is None and connection["asks_as"] == "each":
                return named | {
                    "kind": "not_yours",
                    "message": (
                        NOT_YOURS
                        if person
                        else "it answers only a person who is signed in"
                    ),
                }
            async with to_system(
                pool, connection, capability, asked_by, workspace_id
            ) as left:
                try:
                    answer = await gateway.call(
                        connection["name"], capability, arguments, own
                    )
                except _Failed as e:
                    left.result = e.kind
                    return named | {"kind": e.kind, "message": str(e)}
                except Unavailable:
                    left.result = "unavailable"
                    raise
                left.records = len(answer["rows"])
                return named | {"rows": answer["rows"], "more": bool(answer["more"])}

    said = await asyncio.gather(*(one(c) for c in fitting), return_exceptions=True)
    for s in said:
        if isinstance(s, BaseException):
            raise s
    return {
        "answers": [s for s in said if "rows" in s],
        "failed": [s for s in said if "rows" not in s],
    }


# -----------------------------------------------------------------------------
# Every day
# -----------------------------------------------------------------------------
async def _tell_of_ending_keys(pool) -> None:
    from own_access import tell_of_ending_keys  # it uses this file

    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT name, title, key_ends_on, key_ends_on - current_date AS days"
            " FROM nettrades_connection WHERE enabled"
            " AND key_ends_on - current_date = ANY(%s)",
            (list(WARN_DAYS),),
        )
        for c in await cur.fetchall():
            await notifications.notify(
                cur,
                kind="connection",
                severity="warning",
                title=f"The credential of {c['title']} ends in {c['days']} days",
                body=f"It ends on {c['key_ends_on']}. Make a new one in that system"
                " and give it under Connections.",
                link="/admin?tab=connections",
                roles=["admin"],
            )
        await tell_of_ending_keys(cur)


@jobs.job(
    "connections.ending_keys",
    "Tells when the credential of a connected business system ends",
    every=24 * 3600,
)
async def _ending_keys(work: jobs.Work) -> None:
    await _tell_of_ending_keys(work.pool)


# Apart from the one above, because an administrator can start it at any time
# (diagnosis.py), and nobody should hear of the same key twice a day.
@jobs.job(
    CHECK_JOB,
    "Tests the connected business systems",
    every=24 * 3600,
    timeout=3600,
)
async def _check_all(work: jobs.Work) -> None:
    """Several at a time, so that some that are away don't hold up the rest.
    The one that was tested longest ago comes first: a run that is broken off
    goes on where it was."""
    if _gateway is None:
        return
    async with work.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT name FROM nettrades_connection WHERE enabled"
            " ORDER BY last_test_at NULLS FIRST, name"
        )
        names = [name for name, in await cur.fetchall()]
    free = asyncio.Semaphore(TESTS_AT_ONCE)

    async def one(name: str) -> None:
        async with free:
            try:
                await test(work.pool, name)
            except (Refused, NotFound):
                pass  # not in this mode, or removed meanwhile

    try:
        async with asyncio.TaskGroup() as group:
            for name in names:
                group.create_task(one(name))
    except* Unavailable as away:  # the part that asks: no system is at fault
        raise jobs.JobFailed(str(away.exceptions[0])) from None
