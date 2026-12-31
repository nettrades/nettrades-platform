# =============================================================================
# FILE: nettrades-connectors/adapters/odoo.py
# PURPOSE:
#   Odoo as a business system. An organisation connects its own Odoo; NETTRADES
#   needs none.
#
#   TWO WAYS TO ASK. Odoo 19 and later: JSON-2 (POST /json/2/<model>/<method>
#   with an API key). Odoo 18 and older: JSON-RPC, with a user name as well. It
#   goes away in Odoo 22. Which one is used follows from the version that the
#   server names.
#
#   WHAT IS ASKED. Only what TABLES names: a model, its fields, and search_read.
#   The rights are those of the user whose key it is, so that should be a user
#   of its own that may read what agents need and nothing else.
#
#   WHAT IS CHANGED (#293). Only what WRITES names, one record at a time: create,
#   or write. Odoo makes each of these requests completely or not at all. It
#   has no way to recognise a request that comes twice, so none is ever sent
#   again, and when its answer gets lost the error is "unknown".
#
#   Fields come and go between versions and with the apps that are installed.
#   So the adapter asks Odoo which ones it has, and leaves out the others.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import html
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Optional

from gateway.capabilities import CAPABILITIES, CHANGES, row
from gateway.errors import ConnectorError
from gateway.web import Web, unknown

FIRST_JSON2 = 19
REMEMBER = 600.0  # the version and the fields, in seconds


@dataclass(frozen=True)
class Table:
    model: str
    app: str  # what an administrator installs in Odoo to have it
    # The field of the capability: the fields of Odoo, the first that is set
    fields: dict[str, tuple[str, ...]]
    words: tuple[str, ...] = ()  # where "text" is looked for
    order: str = "id desc"
    # What an argument adds to the search
    when: dict[str, Any] = field(default_factory=dict)


TABLES = {
    "crm.leads.search": Table(
        "crm.lead",
        "CRM",
        {
            "name": ("name",),
            "company": ("partner_name", "partner_id"),
            "stage": ("stage_id",),
            "expected_revenue": ("expected_revenue",),
            "probability": ("probability",),
            "deadline": ("date_deadline",),
            "created": ("create_date",),
        },
        words=("name", "partner_name", "contact_name"),
        order="create_date desc, id desc",
        when={"open_only": lambda yes: [["stage_id.is_won", "=", False]] * yes},
    ),
    "contacts.search": Table(
        "res.partner",
        "Contacts",
        {
            "name": ("name",),
            "is_company": ("is_company",),
            "city": ("city",),
            "country": ("country_id",),
            "website": ("website",),
        },
        words=("name", "city"),
        order="name, id",
        when={"companies_only": lambda yes: [["is_company", "=", True]] * yes},
    ),
    "jobs.search": Table(
        "hr.job",
        "Recruitment",
        {
            "name": ("name",),
            "department": ("department_id",),
            "description": ("description",),
            "to_hire": ("no_of_recruitment",),
        },
        words=("name",),
        order="name, id",
        when={"id": lambda n: [["id", "=", n]]},
    ),
    "applicants.search": Table(
        "hr.applicant",
        "Recruitment",
        {
            "job": ("job_id",),
            "stage": ("stage_id",),
            "skills": ("skill_ids",),
            "degree": ("type_id",),
            "applied": ("create_date",),
        },
        order="create_date desc, id desc",
        when={"job_id": lambda n: [["job_id", "=", n]]},
    ),
    "projects.search": Table(
        "project.project",
        "Project",
        {
            "name": ("name",),
            "customer": ("partner_id",),
            "description": ("description",),
            "start": ("date_start",),
            "end": ("date",),
        },
        words=("name",),
        order="name, id",
        when={"id": lambda n: [["id", "=", n]]},
    ),
}


@dataclass(frozen=True)
class Write:
    model: str
    app: str
    fields: dict[str, str]  # an argument: the field of Odoo that it goes into
    # The record that a new one belongs to: the argument with its ID, the field,
    # and its model. The person sees its name.
    into: Optional[tuple[str, str, str]] = None


WRITES = {
    "crm.leads.create": Write(
        "crm.lead",
        "CRM",
        {
            "name": "name",
            "company": "partner_name",
            "contact": "contact_name",
            "email": "email_from",
            "phone": "phone",
            "description": "description",
        },
    ),
    "crm.leads.update": Write(
        "crm.lead",
        "CRM",
        {
            "name": "name",
            "expected_revenue": "expected_revenue",
            "deadline": "date_deadline",
        },
    ),
    "projects.tasks.create": Write(
        "project.task",
        "Project",
        {"name": "name", "description": "description", "deadline": "date_deadline"},
        into=("project_id", "project_id", "project.project"),
    ),
}
# Lists of other records: whose names say what they are
LISTS = {"skill_ids": "hr.skill"}


class _Text(HTMLParser):
    """The text of an HTML field."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._hidden += 1
        elif tag in ("p", "br", "li", "div", "tr", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._hidden:
            self._hidden -= 1

    def handle_data(self, data):
        if not self._hidden:
            self.parts.append(data)


def text_of(html: str) -> str:
    reader = _Text()
    reader.feed(html)
    reader.close()
    lines = (" ".join(line.split()) for line in "".join(reader.parts).splitlines())
    return "\n".join(line for line in lines if line)


def _no_right(app: str) -> ConnectorError:
    return ConnectorError("refused", f"the Odoo user may not read {app}")


def _may_not_change(app: str) -> ConnectorError:
    return ConnectorError("refused", f"the Odoo user may not change {app}")


def _wrong_key() -> ConnectorError:
    return ConnectorError("refused", "Odoo refuses the API key; it may have ended")


def _not_accepted() -> ConnectorError:
    return ConnectorError(
        "refused", "Odoo doesn't accept these values, so nothing was changed"
    )


def _no_database() -> ConnectorError:
    return ConnectorError("refused", "Odoo doesn't know the database; give its name")


class Odoo:
    def __init__(self, access: dict, *, transport=None, clock=time.monotonic):
        self._web = Web(access["endpoint"], ca=access.get("ca"), transport=transport)
        self._key = access["api_key"]
        self._database = access.get("database") or ""
        self._user = access.get("user") or ""
        self._clock = clock
        self._known: dict[str, tuple[float, Any]] = {}

    async def close(self) -> None:
        await self._web.close()

    async def _remembered(self, what: str, ask) -> Any:
        found = self._known.get(what)
        if found is None or self._clock() - found[0] > REMEMBER:
            found = (self._clock(), await ask())
            self._known[what] = found
        return found[1]

    # -- the two ways --------------------------------------------------------
    async def _version(self) -> tuple[int, str]:
        async def ask():
            status, answer = await self._web.post(
                "/web/webclient/version_info",
                {"jsonrpc": "2.0", "method": "call", "params": {}, "id": 1},
                {},
            )
            try:
                info = answer["result"]
                # 19, or on Odoo Online "saas~19" or "saas~19.1"
                first = str(info["server_version_info"][0]).rpartition("~")[2]
                number = int(first.partition(".")[0])
                return number, str(info["server_serie"])[:20]
            except (TypeError, KeyError, IndexError, ValueError):
                raise ConnectorError(
                    "bad_answer", "there is no Odoo at this address"
                ) from None

        return await self._remembered("version", ask)

    async def _json2(
        self, model: str, method: str, arguments: dict, *, once: bool = False
    ) -> Any:
        headers = {"Authorization": f"bearer {self._key}"}
        if self._database:
            headers["X-Odoo-Database"] = self._database
        status, answer = await self._web.post(
            f"/json/2/{model}/{method}", arguments, headers, once=once
        )
        if status == 200:
            return answer
        if once and not isinstance(answer, dict):
            raise unknown()  # not a word of Odoo's own
        if status == 401:
            raise _wrong_key()
        if status == 403:
            raise ConnectorError("refused", "")
        if status == 404 and isinstance(answer, dict):
            if self._database or model != "res.users":
                raise ConnectorError("not_there", "")
        if status == 404:
            raise _no_database()
        if status in (502, 503, 504):
            raise ConnectorError("unreachable", "Odoo isn't ready")
        if status == 422 and once:
            raise _not_accepted()
        raise ConnectorError("bad_answer", f"Odoo reports an error (HTTP {status})")

    async def _rpc(self, service: str, method: str, *args, once: bool = False) -> Any:
        status, answer = await self._web.post(
            "/jsonrpc",
            {
                "jsonrpc": "2.0",
                "method": "call",
                "params": {"service": service, "method": method, "args": args},
                "id": 1,
            },
            {},
            once=once,
        )
        if once and (status != 200 or not isinstance(answer, dict)):
            raise unknown()
        if status in (502, 503, 504):
            raise ConnectorError("unreachable", "Odoo isn't ready")
        if status != 200 or not isinstance(answer, dict):
            raise ConnectorError("bad_answer", f"Odoo reports an error (HTTP {status})")
        error = answer.get("error")
        if error is None:
            return answer.get("result")
        data = error.get("data") if isinstance(error, dict) else None
        data = data if isinstance(data, dict) else {}
        name = str(data.get("name", ""))
        if name.endswith("AccessDenied"):
            raise _wrong_key()
        if name.endswith("AccessError"):
            raise ConnectorError("refused", "")
        if service == "common" and name.endswith("OperationalError"):
            raise _no_database()
        if once and name.endswith(("UserError", "ValidationError")):
            raise _not_accepted()
        if "doesn't exist" in str(data.get("message", "")):
            raise ConnectorError("not_there", "")
        raise ConnectorError("bad_answer", "Odoo reports an error")

    async def _ask(
        self, model: str, method: str, arguments: dict, *, once: bool = False
    ) -> Any:
        """once: it changes something, so its answer matters (web.py)."""
        number, _ = await self._version()
        if number >= FIRST_JSON2:
            return await self._json2(model, method, arguments, once=once)
        if not self._user or not self._database:
            raise ConnectorError(
                "refused",
                "this version of Odoo needs the database and the user name as well",
            )

        async def sign_in():
            uid = await self._rpc(
                "common", "authenticate", self._database, self._user, self._key, {}
            )
            if not uid:
                raise _wrong_key()
            return uid

        uid = await self._remembered("uid", sign_in)
        arguments = dict(arguments)
        # These two are given by their place, and the others by name.
        first = [arguments.pop(k) for k in ("ids", "vals_list") if k in arguments]
        who = (self._database, uid, self._key)
        return await self._rpc(
            "object", "execute_kw", *who, model, method, first, arguments, once=once
        )

    # -- what the gateway asks -----------------------------------------------
    async def _fields(self, table: Table | Write) -> dict:
        async def ask():
            try:
                return await self._ask(
                    table.model, "fields_get", {"attributes": ["type"]}
                )
            except ConnectorError as e:
                raise self._about(e, table) from None

        known = await self._remembered(table.model, ask)
        if not isinstance(known, dict):
            raise ConnectorError("bad_answer", "Odoo sent no list of fields")
        return known

    @staticmethod
    def _about(e: ConnectorError, table: Table | Write) -> ConnectorError:
        if str(e):
            return e
        if e.kind == "not_there":
            return ConnectorError(
                "not_there", f"the app {table.app} isn't installed in this Odoo"
            )
        return _no_right(table.app)

    async def _rows(self, table: Table, domain: list, limit: int) -> list[dict]:
        known = await self._fields(table)
        wanted = [f for fs in table.fields.values() for f in fs if f in known]
        try:
            rows = await self._ask(
                table.model,
                "search_read",
                {
                    "domain": domain,
                    "fields": wanted,
                    "limit": limit,
                    "order": table.order,
                },
            )
        except ConnectorError as e:
            raise self._about(e, table) from None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ConnectorError("bad_answer", "Odoo sent no list of records")
        for r in rows:
            for f in wanted:
                if known[f]["type"] == "html" and isinstance(r.get(f), str):
                    r[f] = text_of(r[f])
        return rows

    async def _names(self, rows: list[dict]) -> None:
        """The names in place of the IDs in lists of other records."""
        for f, model in LISTS.items():
            ids = sorted({i for r in rows for i in r.get(f) or []})
            if not ids:
                continue
            found = await self._ask(
                model, "read", {"ids": ids, "fields": ["display_name"]}
            )
            names = {n["id"]: n["display_name"] for n in found}
            for r in rows:
                r[f] = [names[i] for i in r.get(f) or [] if i in names]

    @staticmethod
    def _value(found: dict, sources: tuple[str, ...]) -> Any:
        for f in sources:
            value = found.get(f)
            # Odoo has False for "nothing", except in a yes/no field.
            if value is False and f != "is_company":
                continue
            if value is None or value == "":
                continue
            if isinstance(value, list) and len(value) == 2 and f.endswith("_id"):
                return value[1]
            return value
        return None

    async def call(self, name: str, args: dict) -> dict:
        table = TABLES.get(name)
        if table is None:
            raise ConnectorError("not_there", "Odoo doesn't have this")
        known = await self._fields(table)
        domain: list = []
        for key, make in table.when.items():
            if key in args:
                domain += make(args[key])
        if args.get("text"):
            words = [f for f in table.words if f in known]
            domain += ["|"] * (len(words) - 1)
            domain += [[f, "ilike", args["text"]] for f in words]
        limit = args["limit"]
        rows = await self._rows(table, domain, limit + 1)
        more, rows = len(rows) > limit, rows[:limit]
        await self._names(rows)
        return {
            "rows": [
                row(
                    name,
                    {"id": r.get("id")}
                    | {k: self._value(r, fs) for k, fs in table.fields.items()},
                )
                for r in rows
            ],
            "more": more,
        }

    # -- changes -------------------------------------------------------------
    async def _one(self, model: str, record: int, fields: list[str], app: str) -> dict:
        try:
            rows = await self._ask(
                model,
                "search_read",
                {"domain": [["id", "=", record]], "fields": fields, "limit": 1},
            )
        except ConnectorError as e:
            raise self._about(e, WRITES[app]) from None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ConnectorError("bad_answer", "Odoo sent no list of records")
        if not rows:
            raise ConnectorError("invalid", f"there is no record {record} to use")
        return rows[0]

    async def look(self, name: str, args: dict) -> dict:
        """What the change would do: {"record": {"id", "name"} or None for a new
        one, "fields": [{"name", "old", "new"}]}."""
        write = WRITES.get(name)
        if write is None:
            raise ConnectorError("not_there", "Odoo doesn't have this")
        known = await self._fields(write)
        for key in args:
            if key in write.fields and write.fields[key] not in known:
                raise ConnectorError("not_there", f"this Odoo has no field for {key}")
        if not await self._may(name):
            raise _may_not_change(write.app)
        record, old, fields = None, {}, []
        if "id" in args:
            names = [write.fields[k] for k in args if k in write.fields]
            wanted = ["display_name", *names]
            old = await self._one(write.model, args["id"], wanted, name)
            record = {"id": args["id"], "name": str(old.get("display_name"))[:300]}
        if write.into is not None:
            key, _, model = write.into
            found = await self._one(model, args[key], ["display_name"], name)
            to = f"{found['display_name']} ({args[key]})"
            fields.append({"name": key.removesuffix("_id"), "old": None, "new": to})
        for key, to in write.fields.items():
            if key not in args:
                continue
            was = self._value(old, (to,))
            if known[to]["type"] == "datetime" and isinstance(was, str):
                was = was[:10]
            if was != args[key]:
                fields.append({"name": key, "old": was, "new": args[key]})
        if not fields:
            raise ConnectorError("invalid", "it is like that already")
        return {"record": record, "fields": fields}

    def _sent(self, value: Any, kind: str) -> Any:
        """A value as a field of this type takes it."""
        if kind == "html":
            lines = html.escape(value, quote=False).splitlines()
            return f"<p>{'<br/>'.join(lines)}</p>"
        # Odoo keeps UTC. Noon is the same day nearly everywhere.
        return f"{value} 12:00:00" if kind == "datetime" else value

    async def change(self, name: str, args: dict) -> dict:
        """Do it: {"id", "name"} of the record. Only after look()."""
        write = WRITES[name]
        known = await self._fields(write)
        vals = {
            to: self._sent(args[key], known[to]["type"])
            for key, to in write.fields.items()
            if key in args
        }
        if write.into is not None:
            vals[write.into[1]] = args[write.into[0]]
        try:
            if "id" in args:
                made = {"ids": [args["id"]], "vals": vals}
                if await self._ask(write.model, "write", made, once=True) is not True:
                    raise unknown()
                record = args["id"]
            else:
                made = {"vals_list": [vals]}
                answer = await self._ask(write.model, "create", made, once=True)
                if not isinstance(answer, list) or type(answer[0]) is not int:
                    raise unknown()
                record = answer[0]
        except ConnectorError as e:
            if e.kind == "not_there" and not str(e):
                raise ConnectorError(
                    "changed", "the record isn't there any more, so nothing was done"
                ) from None
            if str(e) or e.kind != "refused":
                raise self._about(e, write) from None
            raise _may_not_change(write.app) from None
        return {"id": record, "name": args.get("name")}

    async def _may(self, name: str) -> bool:
        """Whether this user may make such a change at all. Odoo's rules for
        single records count as well, when it is made."""
        method = "write" if name.endswith(".update") else "create"
        asked = {"ids": [], "operation": method}
        return await self._ask(WRITES[name].model, "has_access", asked) is True

    async def can_change(self) -> dict[str, str]:
        """Each change: "" when this user may make it, or why not."""
        can = {}
        for name in CHANGES:
            write = WRITES[name]
            try:
                await self._fields(write)
                may = await self._may(name)
                can[name] = "" if may else str(_may_not_change(write.app))
            except ConnectorError as e:
                e = self._about(e, write)
                if e.kind not in ("not_there", "refused"):
                    raise
                can[name] = str(e)
        return can

    async def test(self) -> dict:
        self._known.clear()  # an app may have been installed since
        number, version = await self._version()
        # A wrong key is a wrong key, whatever the apps are.
        await self._ask("res.users", "context_get", {})
        can = {}
        for name in CAPABILITIES:
            table: Optional[Table] = TABLES.get(name)
            try:
                if table is None:
                    raise ConnectorError("not_there", "Odoo doesn't have this")
                await self._rows(table, [], 1)
                can[name] = ""
            except ConnectorError as e:
                if e.kind not in ("not_there", "refused"):
                    raise
                can[name] = str(e)
        return {"version": version, "capabilities": can}
