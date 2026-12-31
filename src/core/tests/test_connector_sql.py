"""The PostgreSQL Connector Gateway adapter (#764).

Queries are constrained to administrator-opened views and columns, use bound
values, and run in a read-only transaction with finite resource limits.
"""

from __future__ import annotations

import asyncio
import json
import sys
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from gateway_world import ROOT

sys.path.insert(0, str(ROOT / "nettrades-connectors"))

from adapters.sql import Sql  # isort: skip
from gateway.capabilities import MAX_FIELD  # isort: skip
from gateway.errors import ConnectorError  # isort: skip
import psycopg  # isort: skip

OPEN_VIEWS = {
    "report.metrics": ["name", "amount", "category"],
    "report.snapshot": ["name", "amount", "category"],
    "report.large": ["text"],
}


@pytest.fixture
def database(pg_database):
    dsn = pg_database()
    parsed = urlsplit(dsn)
    user = f"nt_sql_{uuid4().hex[:12]}"
    password = uuid4().hex
    with psycopg.connect(dsn) as conn:
        conn.execute(
            psycopg.sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                psycopg.sql.Identifier(user), psycopg.sql.Literal(password)
            )
        )
        conn.execute("CREATE SCHEMA report")
        conn.execute(
            "CREATE TABLE report.source" " (name text, amount integer, category text)"
        )
        conn.execute(
            "INSERT INTO report.source VALUES"
            " ('alpha', 10, 'one'), ('beta', 20, 'one'), ('gamma', 30, 'two'),"
            " ('empty', NULL, 'none')"
        )
        conn.execute("CREATE VIEW report.metrics AS SELECT * FROM report.source")
        conn.execute(
            "CREATE MATERIALIZED VIEW report.snapshot AS SELECT * FROM report.source"
        )
        conn.execute(
            "CREATE VIEW report.large AS"
            " SELECT repeat('x', 10000) AS text FROM generate_series(1, 100)"
        )
        conn.execute(
            "CREATE VIEW report.slow AS"
            " SELECT name FROM report.source WHERE pg_sleep(20) IS NULL"
        )
        conn.execute(
            psycopg.sql.SQL("GRANT USAGE ON SCHEMA report TO {}").format(
                psycopg.sql.Identifier(user)
            )
        )
        conn.execute(
            psycopg.sql.SQL(
                "GRANT SELECT ON report.metrics, report.snapshot, report.large,"
                " report.slow TO {}"
            ).format(psycopg.sql.Identifier(user))
        )

    access = {
        "endpoint": f"postgresql://{parsed.hostname}:{parsed.port}",
        "database": parsed.path[1:],
        "user": user,
        "api_key": password,
        "ca": "",
    }

    async def connect(**kwargs):
        kwargs.update(
            host=parsed.hostname,
            port=parsed.port,
            dbname=parsed.path[1:],
            user=user,
            sslmode="disable",
        )
        return await psycopg.AsyncConnection.connect(**kwargs)

    yield access, connect, dsn, user
    with psycopg.connect(dsn) as conn:
        conn.execute(
            psycopg.sql.SQL("DROP OWNED BY {}").format(psycopg.sql.Identifier(user))
        )
    with psycopg.connect(f"{dsn.rpartition('/')[0]}/postgres", autocommit=True) as conn:
        conn.execute(
            psycopg.sql.SQL("DROP ROLE IF EXISTS {}").format(
                psycopg.sql.Identifier(user)
            )
        )


def run(work):
    return asyncio.run(work)


def adapter(database, views=OPEN_VIEWS):
    access, connect, _, _ = database
    return Sql(access, views, connect=connect)


def test_read_only_account_can_connect_and_read_open_views(database):
    async def main():
        system = adapter(database)
        try:
            found = await system.test()
            assert found["version"].startswith("PostgreSQL ")
            assert found["capabilities"] == {
                "data.views.list": "",
                "data.views.query": "",
            }
            materialized = await system.call(
                "data.views.query",
                {
                    "view": "report.snapshot",
                    "columns": ["name"],
                    "filters": [{"column": "name", "op": "eq", "value": "beta"}],
                },
            )
            assert materialized == {"rows": [{"name": "beta"}], "more": False}
        finally:
            await system.close()

    run(main())


def test_connection_check_rejects_an_open_table(database):
    access, connect, _, _ = database

    async def main():
        system = Sql(access, {"report.source": ["name"]}, connect=connect)
        try:
            with pytest.raises(ConnectorError) as e:
                await system.test()
            assert e.value.kind == "not_there"
        finally:
            await system.close()

    run(main())


def test_without_rules_no_view_is_open():
    from adapters import ADAPTERS, OWN

    assert ADAPTERS["postgresql"] is Sql and "postgresql" not in OWN
    access = {"endpoint": "postgresql://db.example.org", "database": "d"}
    system = Sql(access | {"user": "u", "api_key": "p"})
    question = {"view": "report.metrics", "columns": ["name"]}
    for rules in ({}, {"views": {}}, {"views": None}):
        with pytest.raises(ConnectorError) as e:
            run(system.under(rules).call("data.views.query", question))
        assert e.value.kind == "not_allowed"


def test_queries_only_open_views_and_columns(database):
    async def main():
        system = adapter(database)
        try:
            answer = await system.call(
                "data.views.query",
                {
                    "view": "report.metrics",
                    "columns": ["name", "amount"],
                    "filters": [{"column": "amount", "op": "gte", "value": 20}],
                    "group_by": [],
                    "aggregates": [],
                    "sort": [{"column": "amount", "descending": True}],
                    "limit": 2,
                },
            )
            assert answer == {
                "rows": [
                    {"name": "gamma", "amount": 30},
                    {"name": "beta", "amount": 20},
                ],
                "more": False,
            }
            with pytest.raises(ConnectorError) as e:
                await system.call(
                    "data.views.query",
                    {
                        "view": "report.metrics",
                        "columns": ["name", "secret"],
                    },
                )
            assert e.value.kind == "not_allowed"
            with pytest.raises(ConnectorError) as e:
                await system.call(
                    "data.views.query",
                    {"view": "report.source", "columns": ["name"]},
                )
            assert e.value.kind == "not_allowed"
        finally:
            await system.close()

    run(main())


def test_filters_are_bound_and_grouping_uses_checked_aggregates(database):
    async def main():
        system = adapter(database)
        try:
            answer = await system.call(
                "data.views.query",
                {
                    "view": "report.metrics",
                    "columns": ["category"],
                    "filters": [{"column": "category", "op": "eq", "value": "one"}],
                    "group_by": ["category"],
                    "aggregates": [{"function": "sum", "column": "amount"}],
                    "sort": [{"aggregate": 0, "descending": True}],
                },
            )
            assert answer == {
                "rows": [{"category": "one", "aggregate_0": 30}],
                "more": False,
            }
            escaped = await system.call(
                "data.views.query",
                {
                    "view": "report.metrics",
                    "columns": ["name"],
                    "filters": [
                        {"column": "name", "op": "contains", "value": "%' OR TRUE --"}
                    ],
                },
            )
            assert escaped == {"rows": [], "more": False}
        finally:
            await system.close()

    run(main())


def test_filter_operators_limits_and_answer_size(database):
    async def main():
        system = adapter(database)
        try:
            for operator, value, expected in (
                ("eq", 20, ["beta"]),
                ("ne", 20, ["alpha", "gamma"]),
                ("lt", 20, ["alpha"]),
                ("lte", 20, ["alpha", "beta"]),
                ("gt", 20, ["gamma"]),
                ("gte", 20, ["beta", "gamma"]),
                ("in", [10, 30], ["alpha", "gamma"]),
                ("contains", "ALP", ["alpha"]),
                ("is_null", True, ["empty"]),
                ("is_null", False, ["alpha", "beta", "gamma"]),
            ):
                answer = await system.call(
                    "data.views.query",
                    {
                        "view": "report.metrics",
                        "columns": ["name"],
                        "filters": [
                            {
                                "column": (
                                    "amount" if operator != "contains" else "name"
                                ),
                                "op": operator,
                                "value": value,
                            }
                        ],
                        "sort": [{"column": "name", "descending": False}],
                    },
                )
                assert [row["name"] for row in answer["rows"]] == expected, operator
                assert answer["more"] is False

            limited = await system.call(
                "data.views.query",
                {
                    "view": "report.metrics",
                    "columns": ["name"],
                    "filters": [{"column": "amount", "op": "gte", "value": 10}],
                    "sort": [{"column": "amount", "descending": True}],
                    "limit": 1,
                },
            )
            assert limited == {"rows": [{"name": "gamma"}], "more": True}

            large = await system.call(
                "data.views.query",
                {
                    "view": "report.large",
                    "columns": ["text"],
                    "limit": 100,
                },
            )
            assert large["more"] is True
            assert all(len(row["text"]) == MAX_FIELD for row in large["rows"])
            assert (
                len(
                    json.dumps(
                        large, ensure_ascii=False, separators=(",", ":")
                    ).encode()
                )
                <= 256 * 1024
            )
        finally:
            await system.close()

    run(main())


@pytest.mark.parametrize("inherits", ["INHERIT", "NOINHERIT"])
@pytest.mark.parametrize("right", ["CREATEDB", "INSERT"])
def test_the_rights_of_a_role_count_as_the_accounts_own(database, right, inherits):
    """An account can take on the rights of a role that it is a member of."""
    access, connect, dsn, user = database
    role, account = f"{user}_role", psycopg.sql.Identifier(user)
    name = psycopg.sql.Identifier(role)
    with psycopg.connect(dsn) as conn:
        conn.execute(psycopg.sql.SQL("CREATE ROLE {}").format(name))
        if right == "CREATEDB":
            conn.execute(psycopg.sql.SQL("ALTER ROLE {} CREATEDB").format(name))
        else:
            conn.execute(
                psycopg.sql.SQL("GRANT INSERT ON report.source TO {}").format(name)
            )
        conn.execute(
            psycopg.sql.SQL("ALTER ROLE {} " + inherits).format(account),
        )
        conn.execute(psycopg.sql.SQL("GRANT {} TO {}").format(name, account))
    try:
        with pytest.raises(ConnectorError, match=right) as e:
            run(Sql(access, OPEN_VIEWS, connect=connect).test())
        assert e.value.kind == "refused"
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute(psycopg.sql.SQL("DROP OWNED BY {}").format(name))
            conn.execute(psycopg.sql.SQL("DROP ROLE {}").format(name))


def test_the_check_names_a_view_or_column_that_is_missing_or_closed(database):
    access, connect, dsn, user = database
    with psycopg.connect(dsn) as conn:
        conn.execute("CREATE VIEW report.closed AS SELECT * FROM report.source")
    for views, kind, words in (
        ({"report.gone": ["name"]}, "not_there", "no view report.gone"),
        ({"report.metrics": ["wage"]}, "not_there", "no column wage"),
        ({"report.closed": ["name"]}, "refused", "can't read name of report.closed"),
    ):
        with pytest.raises(ConnectorError, match=words) as e:
            run(Sql(access, views, connect=connect).test())
        assert e.value.kind == kind


def ask(database, views, question):
    return run(adapter(database, views).call("data.views.query", question))


def test_names_with_unusual_letters_are_names_and_nothing_else(database):
    _, _, dsn, user = database
    columns = ["50% off", "%s", 'a"b', "Größe"]
    with psycopg.connect(dsn) as conn:
        conn.execute(
            'CREATE VIEW report."Odd %s" AS SELECT 1 AS "50% off", 2 AS "%s",'
            ' 3 AS "a""b", 4 AS "Größe"'
        )
        conn.execute(
            psycopg.sql.SQL('GRANT SELECT ON report."Odd %s" TO {}').format(
                psycopg.sql.Identifier(user)
            )
        )
    view = "report.Odd %s"
    question = {
        "view": view,
        "columns": columns,
        "filters": [{"column": "50% off", "op": "eq", "value": 1}],
        "sort": [{"column": "%s", "descending": False}],
    }
    assert ask(database, {view: columns}, question)["rows"] == [
        dict(zip(columns, (1, 2, 3, 4)))
    ]


def test_every_kind_of_value_becomes_json(database):
    _, _, dsn, user = database
    values = {
        "exact": ("12.50::numeric", "12.50"),
        "day": ("'2026-12-30'::date", "2026-12-30"),
        "hour": ("'08:30'::time", "08:30:00"),
        "span": ("'90 minutes'::interval", "1:30:00"),
        "address": ("'192.0.2.1'::inet", "192.0.2.1"),
        "nothing": ("'NaN'::float8", "nan"),
        "bytes": ("'\\x0aff'::bytea", "0aff"),
        "list": ("ARRAY[1, 2]", [1, 2]),
        "object": ("""'{"a": 1.5}'::jsonb""", {"a": 1.5}),
    }
    with psycopg.connect(dsn) as conn:
        chosen = ", ".join(f"{v[0]} AS {k}" for k, v in values.items())
        conn.execute(f"CREATE VIEW report.kinds AS SELECT {chosen}")
        conn.execute(
            psycopg.sql.SQL("GRANT SELECT ON report.kinds TO {}").format(
                psycopg.sql.Identifier(user)
            )
        )
    answer = ask(
        database,
        {"report.kinds": list(values)},
        {
            "view": "report.kinds",
            "columns": list(values),
            "filters": [
                {"column": "day", "op": "in", "value": ["2026-12-30", "2026-12-31"]}
            ],
        },
    )
    assert answer["rows"] == [{k: v[1] for k, v in values.items()}]


@pytest.mark.parametrize(
    "part",
    [
        {"filters": [{"column": "amount", "op": "eq", "value": "many"}]},
        {"filters": [{"column": "amount", "op": "contains", "value": "1"}]},
        {"filters": [{"column": "name", "op": "in", "value": ["a", 1]}]},
        {"aggregates": [{"function": "sum", "column": "name"}], "columns": []},
    ],
)
def test_a_question_that_does_not_fit_its_column_is_the_askers_to_correct(
    database, part
):
    question = {"view": "report.metrics", "columns": ["name"], **part}
    with pytest.raises(ConnectorError) as e:
        ask(database, OPEN_VIEWS, question)
    assert e.value.kind == "invalid"


def test_a_view_that_was_removed_later_is_not_there(database):
    _, _, dsn, _ = database
    with psycopg.connect(dsn) as conn:
        conn.execute("DROP VIEW report.metrics")
    with pytest.raises(ConnectorError) as e:
        ask(database, OPEN_VIEWS, {"view": "report.metrics", "columns": ["name"]})
    assert e.value.kind == "not_there"


@pytest.mark.parametrize(
    "question",
    [
        {"view": "report.metrics; DROP TABLE report.source", "columns": ["name"]},
        {
            "view": "report.metrics",
            "columns": ["name"],
            "filters": [{"column": "name", "op": "exec", "value": "x"}],
        },
        {"view": "report.metrics", "columns": ["name"], "limit": True},
        {"view": "report.metrics", "columns": ["name", []]},
        {"view": "report.metrics", "columns": ["name"], "group_by": ["amount"]},
        {
            "view": "report.metrics",
            "columns": ["name"],
            "filters": [{"column": "name", "op": "eq", "value": "x", "sql": "true"}],
        },
    ],
)
def test_invalid_questions_are_rejected(database, question):
    async def main():
        system = adapter(database)
        try:
            with pytest.raises(ConnectorError) as e:
                await system.call("data.views.query", question)
            assert e.value.kind in {"invalid", "not_allowed"}
        finally:
            await system.close()

    run(main())


def test_connection_must_not_be_able_to_write(database):
    access, connect, dsn, user = database
    with psycopg.connect(dsn) as conn:
        conn.execute(
            psycopg.sql.SQL("GRANT INSERT ON report.source TO {}").format(
                psycopg.sql.Identifier(user)
            )
        )

    async def main():
        system = Sql(access, OPEN_VIEWS, connect=connect)
        try:
            with pytest.raises(ConnectorError, match="INSERT") as e:
                await system.test()
            assert e.value.kind == "refused"
        finally:
            await system.close()

    run(main())


@pytest.mark.parametrize(
    "kind,privilege,message",
    [
        ("role", "SUPERUSER", "SUPERUSER"),
        ("role", "CREATEDB", "CREATEDB"),
        ("role", "CREATEROLE", "CREATEROLE"),
        ("role", "REPLICATION", "REPLICATION"),
        ("role", "BYPASSRLS", "BYPASSRLS"),
        ("database", "CREATE", "CREATE on the database"),
        ("schema", "CREATE", "CREATE on a schema"),
        ("table", "UPDATE", "UPDATE on a table"),
        ("column", "UPDATE", "UPDATE on a table, a view or a column"),
        ("table", "DELETE", "DELETE on a table or a view"),
        ("table", "TRUNCATE", "TRUNCATE on a table or a view"),
        ("sequence", "USAGE", "USAGE and UPDATE on a sequence"),
        ("membership", "pg_write_all_data", "pg_write_all_data"),
        ("membership", "pg_read_server_files", "pg_read_server_files"),
        ("membership", "pg_write_server_files", "pg_write_server_files"),
        ("membership", "pg_execute_server_program", "pg_execute_server_program"),
    ],
)
def test_refuses_database_write_and_server_access_rights(
    database, kind, privilege, message
):
    access, connect, dsn, user = database
    database_name = dsn.rpartition("/")[2]
    with psycopg.connect(dsn) as conn:
        if kind == "role":
            statement = psycopg.sql.SQL("ALTER ROLE {} " + privilege).format(
                psycopg.sql.Identifier(user)
            )
            conn.execute(statement)
        elif kind == "database":
            conn.execute(
                psycopg.sql.SQL("GRANT CREATE ON DATABASE {} TO {}").format(
                    psycopg.sql.Identifier(database_name),
                    psycopg.sql.Identifier(user),
                )
            )
        elif kind == "schema":
            conn.execute(
                psycopg.sql.SQL("GRANT CREATE ON SCHEMA report TO {}").format(
                    psycopg.sql.Identifier(user)
                )
            )
        elif kind in {"table", "column"}:
            scope = " (name)" if kind == "column" else ""
            conn.execute(
                psycopg.sql.SQL(
                    f"GRANT {privilege}{scope} ON report.source TO {{}}"
                ).format(psycopg.sql.Identifier(user))
            )
        elif kind == "sequence":
            conn.execute("CREATE SEQUENCE report.sequence_for_test")
            conn.execute(
                psycopg.sql.SQL(
                    "GRANT USAGE ON SEQUENCE report.sequence_for_test TO {}"
                ).format(psycopg.sql.Identifier(user))
            )
        else:
            conn.execute(
                psycopg.sql.SQL("GRANT {} TO {}").format(
                    psycopg.sql.Identifier(privilege), psycopg.sql.Identifier(user)
                )
            )

    async def main():
        system = Sql(access, OPEN_VIEWS, connect=connect)
        try:
            with pytest.raises(ConnectorError, match=message) as e:
                await system.test()
            assert e.value.kind == "refused"
        finally:
            await system.close()

    run(main())


def test_query_timeout_leaves_no_statement_running(database):
    access, connect, dsn, user = database

    async def main():
        system = Sql(access, {"report.slow": ["name"]}, connect=connect)
        try:
            with pytest.raises(ConnectorError) as e:
                await system.call(
                    "data.views.query",
                    {"view": "report.slow", "columns": ["name"], "limit": 1},
                )
            assert e.value.kind == "unreachable"
        finally:
            await system.close()

    run(main())
    with psycopg.connect(dsn) as conn:
        active = conn.execute(
            "SELECT count(*) FROM pg_stat_activity"
            " WHERE usename = %s AND state = 'active' AND query ILIKE '%%slow%%'",
            (user,),
        ).fetchone()[0]
    assert active == 0


def test_cancelling_the_question_stops_its_server_statement(database):
    access, connect, dsn, user = database

    async def main():
        system = Sql(access, {"report.slow": ["name"]}, connect=connect)
        try:
            task = asyncio.create_task(
                system.call(
                    "data.views.query",
                    {"view": "report.slow", "columns": ["name"], "limit": 1},
                )
            )
            await asyncio.sleep(0.5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            await system.close()

    run(main())
    with psycopg.connect(dsn) as conn:
        active = conn.execute(
            "SELECT count(*) FROM pg_stat_activity"
            " WHERE usename = %s AND state = 'active' AND query ILIKE '%%slow%%'",
            (user,),
        ).fetchone()[0]
    assert active == 0


def test_default_connection_requires_full_certificate_verification(monkeypatch):
    from adapters import sql

    captured = {}

    async def connect(**kwargs):
        captured.update(kwargs)
        raise RuntimeError("stop after capturing connection settings")

    monkeypatch.setattr(sql.psycopg.AsyncConnection, "connect", connect)

    async def main():
        system = Sql(
            {
                "endpoint": "postgresql://db.example.org:5432",
                "database": "metrics",
                "user": "reader",
                "api_key": uuid4().hex,
                "ca": "",
            },
            OPEN_VIEWS,
        )
        try:
            with pytest.raises(RuntimeError, match="stop after"):
                await system.test()
        finally:
            await system.close()

    run(main())
    assert captured["sslmode"] == "verify-full"
