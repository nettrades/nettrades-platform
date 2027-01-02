# =============================================================================
# FILE: nettrades-connectors/adapters/sql.py
# PURPOSE:
#   Questions to the views of an organisation's PostgreSQL database that an
#   administrator opened (#764).
#
#     - Nobody sends SQL. A question names a view, columns and operators; each
#       is looked up in what is open. Names are quoted by the driver, and every
#       value is bound.
#     - It only reads: one statement in a READ ONLY transaction. test() accepts
#       no account that could write.
#     - Always encrypted, with the certificate and the host name checked.
#     - Limits protect both sides: AT_ONCE questions at a time, seconds, rows,
#       and the size of an answer.
#
#   The limits are set in the transaction and not with the connection, so it
#   also works through a connection pooler such as PgBouncer.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import copy
import json
import math
import ssl
import tempfile
from contextlib import aclosing
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from gateway.capabilities import MAX_FIELD, MAX_ROWS
from gateway.errors import ConnectorError
from psycopg import sql
from psycopg.rows import dict_row

# -----------------------------------------------------------------------------
# The limits, and what a question can use
# -----------------------------------------------------------------------------
MAX_FILTERS = 20  # in one question
MAX_VALUES = 100  # in the list of one "in" filter
MAX_ANSWER = 256 * 1024  # bytes of JSON; what doesn't fit is left out
STATEMENT_TIMEOUT_MS = 10_000
# A network that is gone is noticed in about 15 seconds: no answer comes that
# the statement timeout could give.
_ALIVE = {
    "keepalives_idle": 5,
    "keepalives_interval": 5,
    "keepalives_count": 2,
    "tcp_user_timeout": 15_000,
}
AT_ONCE = 8  # questions of all people together, for one database
WAIT_FOR_A_TURN = 20  # seconds
# Everything that a question can say besides names and values. A word that isn't
# here never gets into a statement.
_OPERATORS = {"eq", "ne", "lt", "lte", "gt", "gte", "in", "is_null", "contains"}
_AGGREGATES = {
    "count": "COUNT",
    "sum": "SUM",
    "avg": "AVG",
    "min": "MIN",
    "max": "MAX",
}
# Roles of PostgreSQL itself that write, or reach the server's files.
_DANGEROUS_ROLES = {
    "pg_write_all_data",
    "pg_read_server_files",
    "pg_write_server_files",
    "pg_execute_server_program",
}

# What the account could do besides reading: itself, or as a role that it is a
# member of (SET ROLE gives it that role's rights). Schemas of PostgreSQL
# itself are left out.
_TOO_MUCH = """
    WITH roles AS (
        SELECT * FROM pg_roles WHERE pg_has_role(current_user, oid, 'MEMBER')
    ), schemas AS (
        SELECT oid FROM pg_namespace
         WHERE nspname NOT IN ('pg_catalog', 'information_schema')
           AND nspname NOT LIKE 'pg\\_toast%%' AND nspname NOT LIKE 'pg\\_temp\\_%%'
    ), things AS (
        SELECT oid, relkind FROM pg_class
         WHERE relnamespace IN (SELECT oid FROM schemas)
    ), tables AS (
        SELECT oid FROM things WHERE relkind IN ('r', 'p', 'v', 'm', 'f')
    )
    SELECT v.what
      FROM (SELECT * FROM roles ORDER BY rolsuper DESC) r
     CROSS JOIN LATERAL (VALUES
           (r.rolsuper, 'SUPERUSER'),
           (r.rolcreatedb, 'CREATEDB'),
           (r.rolcreaterole, 'CREATEROLE'),
           (r.rolreplication, 'REPLICATION'),
           (r.rolbypassrls, 'BYPASSRLS'),
           (r.rolname = ANY(%s), 'membership in ' || r.rolname),
           (has_database_privilege(r.oid, current_database(), 'CREATE'),
            'CREATE on the database')
     ) v (has, what)
     WHERE v.has
    UNION ALL
    SELECT 'CREATE on a schema' FROM roles r, schemas s
     WHERE has_schema_privilege(r.oid, s.oid, 'CREATE')
    UNION ALL
    SELECT p || ' on a table, a view or a column'
      FROM roles r, tables t, unnest(ARRAY['INSERT', 'UPDATE']) p
     WHERE has_any_column_privilege(r.oid, t.oid, p)
    UNION ALL
    SELECT p || ' on a table or a view'
      FROM roles r, tables t, unnest(ARRAY['DELETE', 'TRUNCATE']) p
     WHERE has_table_privilege(r.oid, t.oid, p)
    UNION ALL
    SELECT 'USAGE and UPDATE on a sequence' FROM roles r, things t
     WHERE t.relkind = 'S'
       AND has_sequence_privilege(r.oid, t.oid, 'USAGE, UPDATE')
     LIMIT 1
"""

# The columns of a view, and whether the account can read each one.
_COLUMNS = """
    SELECT a.attname,
           has_schema_privilege(n.oid, 'USAGE')
           AND has_column_privilege(c.oid, a.attnum, 'SELECT') AS readable
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_attribute a ON a.attrelid = c.oid
     WHERE n.nspname = %s AND c.relname = %s AND c.relkind IN ('v', 'm')
       AND a.attnum > 0 AND NOT a.attisdropped
"""

MAX_VIEWS = 200  # in one list to choose from
MAX_COLUMNS = 100  # of one view
# The views that the account can read, with what the database says about them.
# A name with a dot in it can't be opened.
_VIEWS = """
    SELECT n.nspname || '.' || c.relname AS view,
           coalesce(obj_description(c.oid, 'pg_class'), '') AS about,
           array_agg(a.attname::text ORDER BY a.attnum) AS names,
           array_agg(format_type(a.atttypid, NULL) ORDER BY a.attnum) AS types
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_attribute a ON a.attrelid = c.oid
     WHERE c.relkind IN ('v', 'm') AND a.attnum > 0 AND NOT a.attisdropped
       AND n.nspname NOT IN ('pg_catalog', 'information_schema')
       AND position('.' IN n.nspname || c.relname) = 0
       AND (%(names)s::text[] IS NULL
            OR n.nspname || '.' || c.relname = ANY(%(names)s::text[]))
       AND n.nspname || '.' || c.relname ILIKE %(like)s
       AND has_schema_privilege(n.oid, 'USAGE')
       AND has_column_privilege(c.oid, a.attnum, 'SELECT')
     GROUP BY c.oid, n.nspname, c.relname
     ORDER BY n.nspname, c.relname
     LIMIT %(most)s
"""


# -----------------------------------------------------------------------------
# Errors, names and values
# -----------------------------------------------------------------------------
# Every message is safe to show: it never has the text of the driver, which can
# hold an address or a value.
def _invalid(message: str) -> ConnectorError:
    """The question is wrong; the model can ask it in another way."""
    return ConnectorError("invalid", message)


def _unreachable(step: str = "") -> ConnectorError:
    return ConnectorError(
        "unreachable", "the PostgreSQL database can't be reached", step=step
    )


# The driver says where opening a connection ended in a text only. It is looked
# at for these words, and goes nowhere.
_STEPS = (
    ("failed to resolve host", "name"),
    ("could not translate host name", "name"),
    ("Connection refused", "port"),
    ("does not support SSL", "encryption"),
    ("response to SSL negotiation", "encryption"),
    ("SSL error", "encryption"),
    ("server closed the connection", "answer"),
)


def _step(e: Exception) -> str:
    said = str(e)
    return next((step for words, step in _STEPS if words in said), "address")


def _not_allowed(message: str) -> ConnectorError:
    """The question is right, and nobody opened what it asks for."""
    return ConnectorError("not_allowed", message)


def _view_name(name: Any) -> tuple[str, str]:
    """(schema, view) of "schema.view". 63 bytes is as long as PostgreSQL has a
    name; it would cut a longer one, and then mean another view."""
    if not isinstance(name, str) or name.count(".") != 1:
        raise _invalid("view must be a schema and view name")
    schema, view = name.split(".")
    if (
        not schema
        or not view
        or "\0" in name
        or len(schema.encode("utf-8")) > 63
        or len(view.encode("utf-8")) > 63
    ):
        raise _invalid("view must be a schema and view name")
    return schema, view


def _containing(text: str) -> str:
    """The pattern for ILIKE that finds this text as it is."""
    for special in "\\%_":
        text = text.replace(special, "\\" + special)
    return f"%{text}%"


def _text(value: Any) -> str:
    """What "contains" looks for."""
    if isinstance(value, str):
        if len(value) > MAX_FIELD * 2 or "\0" in value:
            raise _invalid("a filter value is too long")
        return value
    raise _invalid("contains needs a text value")


def _scalar(value: Any) -> bool:
    """One simple value that can be bound. type() and not isinstance(): in
    Python, True is a whole number too."""
    if value is None or type(value) in (int, bool):
        return True
    if isinstance(value, str):
        return len(value) <= MAX_FIELD * 2 and "\0" not in value
    return type(value) is float and math.isfinite(value)


def _json_value(value: Any) -> Any:
    """A value of the database as JSON has it. Numbers with exact decimals,
    dates, times, identifiers and the like become text, so nothing is
    rounded."""
    if value is None or type(value) in (bool, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value[:MAX_FIELD].hex()[:MAX_FIELD]
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    return str(value)[:MAX_FIELD]


def _name(*parts: str) -> sql.Composable:
    """A quoted name. The driver reads % as the place of a value, so one that
    belongs to the name is doubled."""
    return sql.SQL(sql.Identifier(*parts).as_string(None).replace("%", "%%"))


class Sql:
    """PostgreSQL adapter. ``views`` maps schema-qualified views to open columns."""

    def __init__(self, access: dict, views=None, *, transport=None, connect=None):
        """transport: for the systems that speak HTTP; not used here."""
        self._open_views({} if views is None else views)

        if not isinstance(access, dict):
            raise _invalid("database access must be an object")
        self._access = access
        endpoint = access.get("endpoint")
        try:
            parsed = urlsplit(endpoint) if isinstance(endpoint, str) else None
            port = parsed.port if parsed else None
        except ValueError:
            parsed, port = None, None
        if (
            parsed is None
            or parsed.scheme != "postgresql"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise _invalid("endpoint must be a PostgreSQL address without credentials")
        for key in ("database", "user", "api_key"):
            if (
                not isinstance(access.get(key), str)
                or not access[key]
                or "\0" in access[key]
            ):
                raise _invalid(f"{key} is required")
        ca = access.get("ca", "")
        if not isinstance(ca, str) or len(ca) > 20_000:
            raise _invalid("ca must be a certificate in PEM")
        if ca:
            try:
                ssl.create_default_context(cadata=ca)
            except (ssl.SSLError, ValueError):
                raise _invalid("ca must be a certificate in PEM") from None

        if port is not None and not 1 <= port <= 65535:
            raise _invalid("endpoint port must be between 1 and 65535")
        self._host = parsed.hostname
        self._port = port or 5432
        self._ca = ca
        self._connect = connect or psycopg.AsyncConnection.connect
        self._turns = asyncio.Semaphore(AT_ONCE)
        self._described: dict[str, dict] = {}

    def _open_views(self, views: Any) -> None:
        """Keep the views that are open and their columns. Nothing else can be
        asked for, so a mistake in them is refused here."""
        if not isinstance(views, dict):
            raise _invalid("opened views must be an object")
        if len(views) > 100:
            raise _invalid("at most 100 views may be opened")
        self._views: dict[str, frozenset[str]] = {}
        for name, columns in views.items():
            _view_name(name)
            if (
                not isinstance(columns, list)
                or len(columns) > 100
                or any(
                    not isinstance(c, str)
                    or not c
                    or "\0" in c
                    or len(c.encode("utf-8")) > 63
                    for c in columns
                )
                or len(columns) != len(set(columns))
            ):
                raise _invalid("each opened view needs a list of distinct columns")
            self._views[name] = frozenset(columns)

    def under(self, rules: dict) -> "Sql":
        """This database with the views that the rules open. A copy: a question
        that runs keeps its own, and all share the turns."""
        views = rules.get("views") or {}
        found = copy.copy(self)
        found._open_views({name: list(v["columns"]) for name, v in views.items()})
        found._described = views
        return found

    async def close(self) -> None:
        return None

    # -- the connection -------------------------------------------------------
    def _system_ca(self) -> str:
        """The file with the authorities that this system trusts."""
        found = ssl.get_default_verify_paths().cafile
        if found and Path(found).is_file():
            return found
        raise ConnectorError(
            "unavailable", "the system certificate authorities are unavailable"
        )

    async def _open(self):
        """A new, encrypted connection. Whoever runs the database reads in its
        logs that it is ours, by application_name."""
        with tempfile.NamedTemporaryFile("w", suffix=".pem") as authority:
            # The driver reads authorities from a file only. /tmp is in memory.
            if self._ca:
                authority.write(self._ca)
                authority.flush()
            try:
                return await self._connect(
                    host=self._host,
                    port=self._port,
                    dbname=self._access["database"],
                    user=self._access["user"],
                    password=self._access["api_key"],
                    sslmode="verify-full",
                    sslrootcert=authority.name if self._ca else self._system_ca(),
                    connect_timeout=5,
                    application_name="nettrades-connectors",
                    row_factory=dict_row,
                    **_ALIVE,
                )
            except psycopg.OperationalError as e:
                if (e.sqlstate or "").startswith("28") or "authentication" in str(e):
                    raise ConnectorError(
                        "refused",
                        "PostgreSQL refuses this account; check its name and password",
                        step="sign_in",
                    ) from None
                if "certificate" in str(e):
                    raise ConnectorError(
                        "unreachable",
                        "the certificate of the database isn't trusted",
                        step="certificate",
                    ) from None
                raise _unreachable(_step(e)) from None
            except (psycopg.Error, OSError):
                raise _unreachable() from None

    async def _read_only(self, conn, work):
        """Do the work in one transaction that can't write, and say in our own
        words what went wrong."""
        try:
            await conn.set_read_only(True)
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (str(STATEMENT_TIMEOUT_MS),),
                )
                return await work(conn)
        except psycopg.errors.QueryCanceled:
            raise ConnectorError(
                "unreachable",
                "the PostgreSQL database didn't answer in time",
                step="answer",
            ) from None
        except psycopg.errors.InsufficientPrivilege:
            raise ConnectorError(
                "refused", "the PostgreSQL account can't read this view", step="rights"
            ) from None
        except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
            raise ConnectorError(
                "not_there", "the view, or one of its columns, isn't there any more"
            ) from None
        except (psycopg.OperationalError, psycopg.InterfaceError, OSError):
            raise _unreachable() from None
        except (psycopg.DataError, psycopg.ProgrammingError) as e:
            if e.sqlstate:
                raise _invalid(
                    "a filter or an aggregate doesn't fit the type of its column"
                ) from None
            raise ConnectorError(
                "bad_answer", "the answer has a value that can't be read"
            ) from None
        except psycopg.Error:
            raise ConnectorError(
                "bad_answer", "the PostgreSQL database couldn't answer this question"
            ) from None

    async def _with_connection(self, work):
        """Do the work when it is its turn. The organisation's database has other
        work to do, so only AT_ONCE questions run at a time, and nobody waits
        for ever."""
        try:
            async with asyncio.timeout(WAIT_FOR_A_TURN):
                await self._turns.acquire()
        except TimeoutError:
            raise ConnectorError(
                "busy",
                "too many questions are waiting for this database",
                retry_after=5,
            ) from None
        try:
            async with await self._open() as conn:
                return await self._read_only(conn, work)
        finally:
            self._turns.release()

    # -- what the gateway calls -------------------------------------------------
    async def test(self) -> dict:
        """Before it is used, and when somebody asks: the account can only read,
        and every open view and column is there. What it says tells an
        administrator what to change."""

        async def check(conn):
            cursor = await conn.execute(_TOO_MUCH, (sorted(_DANGEROUS_ROLES),))
            right = await cursor.fetchone()
            if right:
                raise ConnectorError(
                    "refused",
                    f"the account must only be able to read: take away {right['what']}",
                    step="rights",
                )
            for name, columns in self._views.items():
                cursor = await conn.execute(_COLUMNS, _view_name(name))
                found = {c["attname"]: c["readable"] async for c in cursor}
                if not found:
                    raise ConnectorError("not_there", f"there is no view {name}")
                for column in sorted(columns):
                    if column not in found:
                        raise ConnectorError(
                            "not_there", f"{name} has no column {column}"
                        )
                    if not found[column]:
                        raise ConnectorError(
                            "refused",
                            f"the account can't read {column} of {name}: grant SELECT",
                            step="rights",
                        )
            version = conn.info.parameter_status("server_version")
            return {
                "version": f"PostgreSQL {version}",
                "capabilities": {"data.views.list": "", "data.views.query": ""},
            }

        return await self._with_connection(check)

    async def views(self, text: str = "", names: Any = None) -> dict:
        """For the administrator who opens views: those that the account can
        read, by a part of their name, or these by their names."""

        async def look(conn):
            cursor = await conn.execute(
                _VIEWS,
                {"names": names, "like": _containing(text), "most": MAX_VIEWS + 1},
            )
            found = await cursor.fetchall()
            return {
                "views": [
                    {
                        "view": v["view"],
                        "about": v["about"],
                        "columns": dict(
                            list(zip(v["names"], v["types"]))[:MAX_COLUMNS]
                        ),
                    }
                    for v in found[:MAX_VIEWS]
                ],
                "more": len(found) > MAX_VIEWS,
            }

        return await self._with_connection(look)

    def _list(self, args: dict) -> dict:
        """What is open. The database isn't asked for this."""
        text, limit = args.get("text", "").lower(), args["limit"]
        rows = [
            {"view": name, "about": v["about"], "columns": v["columns"]}
            for name, v in sorted(self._described.items())
            if text in f"{name} {v['about']} {' '.join(v['columns'])}".lower()
        ]
        return {"rows": rows[:limit], "more": len(rows) > limit}

    def _question(self, args: Any) -> tuple[sql.Composed, list, int]:
        """(statement, values, limit) of a question.

        A question comes from a model, so nothing in it is trusted. It goes part
        by part, and each part is checked in the same way: does it have the right
        form (if not: invalid), and is every name in it open (if not:
        not_allowed)? Only then it is put into the statement, a name quoted by
        the driver and a value bound beside it. Text of the question never
        becomes SQL."""
        if not isinstance(args, dict):
            raise _invalid("the question must be an object")
        allowed = {
            "view",
            "columns",
            "filters",
            "group_by",
            "aggregates",
            "sort",
            "limit",
        }
        if set(args) - allowed:
            raise _invalid("the question has an unknown field")
        # The view. "opened" is the set of columns that everything below is
        # looked up in.
        name = args.get("view")
        _view_name(name)
        opened = self._views.get(name)
        if opened is None:
            raise _not_allowed("this PostgreSQL view isn't open")

        # The columns to show.
        columns = args.get("columns", [])
        if (
            not isinstance(columns, list)
            or len(columns) > 100
            or any(not isinstance(c, str) for c in columns)
            or len(columns) != len(set(columns))
        ):
            raise _invalid("columns must be a list of distinct names")
        if any(column not in opened for column in columns):
            raise _not_allowed("a requested PostgreSQL column isn't open")

        # Sums, counts and the like: [{"function": "sum", "column": "amount"}].
        aggregates = args.get("aggregates", [])
        if (
            not isinstance(aggregates, list)
            or len(aggregates) > 20
            or any(
                not isinstance(aggregate, dict)
                or set(aggregate) != {"function", "column"}
                or not isinstance(aggregate.get("function"), str)
                or not isinstance(aggregate.get("column"), str)
                or aggregate.get("function") not in _AGGREGATES
                or aggregate.get("column") not in opened
                for aggregate in aggregates
            )
        ):
            # The most helpful reason first: a column that isn't open.
            if isinstance(aggregates, list) and any(
                isinstance(aggregate, dict)
                and isinstance(aggregate.get("column"), str)
                and aggregate.get("column") not in opened
                for aggregate in aggregates
            ):
                raise _not_allowed("an aggregate column isn't open")
            raise _invalid("aggregates must use an allowed function and column")
        if not columns and not aggregates:
            raise _invalid("select at least one column or aggregate")

        # One row for each value of these. As in SQL, a column that is shown
        # beside a sum must be one of them.
        group_by = args.get("group_by", [])
        if (
            not isinstance(group_by, list)
            or any(not isinstance(column, str) for column in group_by)
            or len(group_by) != len(set(group_by))
        ):
            raise _invalid("group_by must be a list of distinct column names")
        if any(column not in opened for column in group_by):
            raise _not_allowed("a grouped PostgreSQL column isn't open")
        if aggregates:
            if any(column not in group_by for column in columns):
                raise _invalid("every selected column must be included in group_by")
        elif group_by:
            raise _invalid("group_by requires an aggregate")

        # Which rows. Each filter gives a piece of the WHERE and its values;
        # all of them must be true.
        filters = args.get("filters", [])
        if not isinstance(filters, list) or len(filters) > MAX_FILTERS:
            raise _invalid(f"filters must be a list of at most {MAX_FILTERS} items")
        parameters: list[Any] = []
        predicates = []
        for item in filters:
            if (
                not isinstance(item, dict)
                or set(item) != {"column", "op", "value"}
                or not isinstance(item.get("column"), str)
            ):
                raise _invalid("each filter needs column, op and value")
            column, operator, value = item["column"], item["op"], item["value"]
            if column not in opened:
                raise _not_allowed("a filter column isn't open")
            if not isinstance(operator, str) or operator not in _OPERATORS:
                raise _invalid("a filter operator isn't allowed")
            identifier = _name(column)
            if operator == "is_null":
                if type(value) is not bool:
                    raise _invalid("is_null needs a boolean value")
                predicates.append(
                    sql.SQL("{} IS {}NULL").format(
                        identifier, sql.SQL("" if value else "NOT ")
                    )
                )
            elif operator == "in":
                if (
                    not isinstance(value, list)
                    or len(value) > MAX_VALUES
                    or any(v is None or not _scalar(v) for v in value)
                    or len({type(v) for v in value}) > 1
                ):
                    raise _invalid(
                        f"in needs at most {MAX_VALUES} simple values of one kind"
                    )
                predicates.append(sql.SQL("{} = ANY(%s)").format(identifier))
                parameters.append(value)
            elif operator == "contains":
                predicates.append(sql.SQL("{} ILIKE %s").format(identifier))
                parameters.append(_containing(_text(value)))
            else:
                if not _scalar(value) or value is None:
                    raise _invalid("a comparison filter needs one simple value")
                comparator = {
                    "eq": "=",
                    "ne": "<>",
                    "lt": "<",
                    "lte": "<=",
                    "gt": ">",
                    "gte": ">=",
                }[operator]
                predicates.append(
                    sql.SQL("{} {} %s").format(identifier, sql.SQL(comparator))
                )
                parameters.append(value)

        # The statement so far. The sums are called aggregate_0, aggregate_1 and
        # so on, in the order of the question: "sort" names them by the number.
        select = [_name(column) for column in columns] + [
            sql.SQL("{}({}) AS {}").format(
                sql.SQL(_AGGREGATES[aggregate["function"]]),
                _name(aggregate["column"]),
                _name(f"aggregate_{i}"),
            )
            for i, aggregate in enumerate(aggregates)
        ]
        statement = sql.SQL("SELECT {} FROM {}").format(
            sql.SQL(", ").join(select),
            _name(*_view_name(name)),
        )
        if predicates:
            statement += sql.SQL(" WHERE {}").format(sql.SQL(" AND ").join(predicates))
        if group_by:
            statement += sql.SQL(" GROUP BY {}").format(
                sql.SQL(", ").join(_name(column) for column in group_by)
            )

        # The order: by a column, or by one of the sums.
        sort = args.get("sort", [])
        if not isinstance(sort, list) or len(sort) > 20:
            raise _invalid("sort must be a list of at most 20 items")
        orders = []
        for item in sort:
            if (
                not isinstance(item, dict)
                or set(item)
                not in (
                    {"column", "descending"},
                    {"aggregate", "descending"},
                )
                or type(item.get("descending")) is not bool
            ):
                raise _invalid(
                    "each sort item needs a column or aggregate and descending"
                )
            if "column" in item:
                column = item["column"]
                if not isinstance(column, str):
                    raise _invalid("a sort column must be text")
                if column not in opened:
                    raise _not_allowed("a sort column isn't open")
                if aggregates and column not in group_by:
                    raise _invalid("a sort column must be grouped")
                target = _name(column)
            else:
                index = item["aggregate"]
                if type(index) is not int or not 0 <= index < len(aggregates):
                    raise _invalid(
                        "a sort aggregate must name an aggregate in the question"
                    )
                target = _name(f"aggregate_{index}")
            orders.append(
                sql.SQL("{} {}").format(
                    target,
                    sql.SQL("DESC" if item["descending"] else "ASC"),
                )
            )
        if orders:
            statement += sql.SQL(" ORDER BY {}").format(sql.SQL(", ").join(orders))

        # How many rows. One more is fetched, to know whether there are more.
        limit = args.get("limit", 20)
        if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
            raise _invalid(f"limit must be 1 to {MAX_ROWS}")
        statement += sql.SQL(" LIMIT %s")
        parameters.append(limit + 1)
        return statement, parameters, limit

    async def call(self, name: str, args: dict) -> dict:
        """One question: {"rows": [...], "more": whether there are others}."""
        if name == "data.views.list":
            return self._list(args)
        if name != "data.views.query":
            raise ConnectorError("not_there", "PostgreSQL doesn't have this question")
        statement, parameters, limit = self._question(args)

        async def ask(conn):
            # Row by row: what doesn't fit into the answer isn't fetched.
            rows, size = [], len('{"rows":[],"more":false}')
            answer = conn.cursor().stream(statement, parameters)
            async with aclosing(answer):
                async for found in answer:
                    row = {key: _json_value(value) for key, value in found.items()}
                    size += len(json.dumps(row, ensure_ascii=False).encode()) + 1
                    if len(rows) == limit or size > MAX_ANSWER:
                        if not rows:
                            raise ConnectorError(
                                "bad_answer", "one row is larger than an answer may be"
                            )
                        return {"rows": rows, "more": True}
                    rows.append(row)
            return {"rows": rows, "more": False}

        return await self._with_connection(ask)
