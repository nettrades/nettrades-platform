"""#764: questions to the views of a database that an administrator opened.

From the API of the Coordinator through the real code of the gateway to a real
PostgreSQL:

  - an administrator sees what the account can read, and opens views and
    columns of them; the types come from the database;
  - nothing else can be asked for, and what is refused is recorded;
  - a view can be closed while the database is away;
  - a new credential has to be able to read what is open;
  - a model gets the list of the views, and a tool that says how to ask."""

from __future__ import annotations

import functools

import psycopg
import pytest

import connections
import settings
from test_application_keys import execute, rows, run, sign_in
from test_connected_tools import ask as ask_tool
from test_connections import World, base_coordinator, coordinator, infra, world
from test_connector_sql import database

from adapters import ADAPTERS  # isort: skip
from adapters.sql import Sql  # isort: skip

__all__ = ["base_coordinator", "coordinator", "database", "infra", "world"]

LIST, QUERY = "data.views.list", "data.views.query"
METRICS = {"about": "Sales", "columns": ["name", "amount"]}
TYPES = {"name": "text", "amount": "integer"}


@pytest.fixture
def figures(coordinator, database, monkeypatch):
    """A connected database. The one of the tests has no encryption, so how to
    connect is given to the adapter; test_connector_sql.py checks the usual
    way."""
    client, dsn, ada, _ = coordinator
    access, connect, theirs, user = database
    state = {"up": True}

    async def there(**kwargs):
        if not state["up"]:
            raise OSError
        return await connect(**kwargs)

    monkeypatch.setitem(ADAPTERS, "postgresql", functools.partial(Sql, connect=there))
    with psycopg.connect(theirs) as conn:
        conn.execute("COMMENT ON VIEW report.metrics IS 'Sales of each shop'")
        conn.execute("CREATE VIEW report.wages AS SELECT 1 AS wage")
    new = {k: access[k] for k in ("endpoint", "database", "user", "api_key")}
    new |= {"name": "dwh", "title": "Figures", "kind": "postgresql", "place": "own"}
    r = client.post("/connections", headers=ada, json=new)
    assert r.status_code == 201, r.text
    assert r.json()["available"] == {LIST: "", QUERY: ""} and r.json()["views"] == {}
    return client, dsn, ada, state, new, theirs


def use(client, headers, **more):
    body = {"title": "Figures", "capabilities": [LIST, QUERY], "workspaces": None}
    body |= {"enabled": True, "views": {"report.metrics": METRICS}} | more
    return client.put("/connections/dwh", headers=headers, json=body)


def ask(dsn, capability, arguments, **more):
    return run(
        dsn,
        lambda p: connections.ask(
            p, capability, arguments, workspace_id=None, asked_by="prn_x", **more
        ),
        max_size=8,
    )


def recorded(dsn):
    return rows(
        dsn,
        "SELECT purpose, result, records FROM nettrades_egress_audit"
        " WHERE purpose LIKE 'data.%%' ORDER BY id",
    )


def test_an_administrator_opens_a_view_and_it_is_asked(figures):
    client, dsn, ada, _, _, _ = figures
    found = client.get("/connections/dwh/views?q=METR", headers=ada).json()
    assert found == {
        "views": [
            {
                "view": "report.metrics",
                "about": "Sales of each shop",
                "columns": TYPES | {"category": "text"},
            }
        ],
        "more": False,
    }
    # What the account can't read isn't in the list, and % is a letter.
    every = client.get("/connections/dwh/views", headers=ada).json()["views"]
    names = [v["view"] for v in every]
    assert "report.wages" not in names and "report.snapshot" in names
    assert client.get("/connections/dwh/views?q=%25", headers=ada).json() == {
        "views": [],
        "more": False,
    }
    assert client.get("/connections/dwh/views?q=%00", headers=ada).status_code == 422

    r = use(client, ada)
    assert r.status_code == 200, r.text
    assert r.json()["views"] == {"report.metrics": METRICS | {"columns": TYPES}}
    listed = ask(dsn, LIST, {"text": "sales"})["answers"][0]
    assert listed["rows"] == [
        {"view": "report.metrics", "about": "Sales", "columns": TYPES}
    ]
    assert not ask(dsn, LIST, {"text": "wages"})["answers"][0]["rows"]
    total = {
        "view": "report.metrics",
        "aggregates": [{"function": "sum", "column": "amount"}],
    }
    assert ask(dsn, QUERY, total)["answers"][0]["rows"] == [{"aggregate_0": 60}]
    changed = rows(
        dsn,
        "SELECT detail->'views' FROM nettrades_connection_change WHERE action = 'change'",
    )
    assert changed == [(r.json()["views"],)]


def test_what_is_not_open_is_refused_and_recorded(figures):
    client, dsn, ada, _, _, _ = figures
    assert use(client, ada).status_code == 200
    for view, column in (("report.metrics", "category"), ("report.snapshot", "name")):
        said = ask(dsn, QUERY, {"view": view, "columns": [column]})
        assert not said["answers"] and said["failed"][0]["kind"] == "not_allowed"
    assert recorded(dsn) == [(QUERY, "not_allowed", None)] * 2
    said = ask(dsn, QUERY, {"view": "report.metrics", "columns": "name; DROP"})
    assert said["failed"][0]["kind"] == "invalid"


@pytest.mark.parametrize(
    "views, status, words",
    [
        ({}, 422, "open at least one view"),
        ({"report.wages": {"columns": ["wage"]}}, 422, "can't read wage"),
        ({"report.metrics": {"columns": ["salary"]}}, 422, "can't read salary"),
        ({"report.metrics": {"columns": []}}, 422, ""),
        ({"report.metrics": {"columns": ["name", "name"]}}, 422, "distinct"),
        ({"report.metrics": METRICS | {"about": "x" * 301}}, 422, ""),
        ({"report.metrics": METRICS | {"about": "two\nlines"}}, 422, "one line"),
        ({"report.\0": METRICS}, 422, ""),
    ],
)
def test_what_can_not_be_opened(figures, views, status, words):
    client, dsn, ada, _, _, _ = figures
    r = use(client, ada, views=views)
    assert r.status_code == status and words in r.text, r.text
    assert rows(dsn, "SELECT views, enabled FROM nettrades_connection") == [({}, False)]


def test_a_view_is_closed_while_the_database_is_away(figures):
    client, dsn, ada, state, _, _ = figures
    both = {"report.metrics": METRICS, "report.snapshot": {"columns": ["name"]}}
    assert use(client, ada, views=both).status_code == 200
    # Left out by a program of before: as it was.
    r = use(client, ada, views=None)
    assert r.status_code == 200 and list(r.json()["views"]) == list(both)
    state["up"] = False
    less = {"report.metrics": {"about": "", "columns": ["name"]}}
    r = use(client, ada, views=less)
    assert r.status_code == 200, r.text
    assert r.json()["views"]["report.metrics"]["columns"] == {"name": "text"}
    assert "reached" in use(client, ada, views=both).text  # to open needs it
    assert client.get("/connections/dwh/views", headers=ada).status_code == 422
    state["up"] = True
    r = client.post("/connections/dwh/test", headers=ada).json()
    assert r["status"] == "ok"


def test_the_test_and_a_new_credential_know_the_open_views(figures):
    client, dsn, ada, _, new, theirs = figures
    assert use(client, ada).status_code == 200
    renewed = {k: v for k, v in new.items() if k not in ("name", "title", "place")}
    r = client.put("/connections/dwh/access", headers=ada, json=renewed)
    assert r.status_code == 200, r.text
    with psycopg.connect(theirs) as conn:
        conn.execute("ALTER VIEW report.metrics RENAME TO sales")
    r = client.put("/connections/dwh/access", headers=ada, json=renewed)
    assert r.status_code == 422 and "no view report.metrics" in r.text
    r = client.post("/connections/dwh/test", headers=ada).json()
    assert r["status"] == "failed" and "report.metrics" in r["last_test_error"]


def test_of_two_databases_the_one_with_the_view_is_asked(figures):
    client, dsn, ada, _, new, _ = figures
    assert use(client, ada).status_code == 200
    r = client.post("/connections", headers=ada, json=new | {"name": "b", "title": "B"})
    assert r.status_code == 201, r.text
    other = {"report.snapshot": {"columns": ["name"]}}
    body = {"title": "B", "capabilities": [LIST, QUERY], "workspaces": None}
    body |= {"enabled": True, "views": other}
    assert client.put("/connections/b", headers=ada, json=body).status_code == 200
    said = ask(dsn, QUERY, {"view": "report.snapshot", "columns": ["name"]})
    assert [a["title"] for a in said["answers"]] == ["B"] and not said["failed"]
    assert len(ask(dsn, LIST, {})["answers"]) == 2


@pytest.mark.parametrize(
    "change, words",
    [
        ({"endpoint": "https://db.example.org"}, "postgresql://"),
        ({"endpoint": "postgresql://u:secret00@db.example.org"}, "only the host"),
        ({"endpoint": "postgresql://db.example.org/sales"}, "only the host"),
        ({"endpoint": "postgresql://db.example.org:99999"}, "address"),
        ({"endpoint": "postgresql://"}, "address"),
        ({"endpoint": None}, "address"),
        ({"database": ""}, "database is required"),
        ({"user": ""}, "user is required"),
        ({"kind": "odoo"}, "https"),
    ],
)
def test_the_address_of_a_database(figures, change, words):
    client, _, ada, _, new, _ = figures
    r = client.post("/connections", headers=ada, json=new | {"name": "c"} | change)
    assert r.status_code == 422 and words in r.text, r.text
    assert "secret00" not in r.text and new["api_key"] not in r.text


def test_only_an_administrator_sees_what_could_be_opened(figures):
    client, dsn, ada, _, _, _ = figures
    for sub, role in (("ops", "operator"), ("aud", "auditor"), ("mia", "member")):
        headers, _ = sign_in(client, dsn, sub, role)
        r = client.get("/connections/dwh/views", headers=headers)
        assert r.status_code == 403
    assert client.get("/connections/none/views", headers=ada).status_code == 404
    execute(dsn, "UPDATE nettrades_connection SET place = 'cloud'")
    execute(dsn, "UPDATE nettrades_operational_mode SET mode = 'sovereign'")
    r = client.get("/connections/dwh/views", headers=ada)
    assert r.status_code == 422 and "Sovereign" in r.text


def test_a_model_gets_the_views_and_how_to_ask(figures):
    client, dsn, ada, _, _, _ = figures
    assert use(client, ada).status_code == 200
    run(
        dsn,
        lambda p: settings.change(p, "connections.on_computers", 1, changed_by="t"),
    )
    mia, _ = sign_in(client, dsn, "mia", "member")
    r = client.get("/connected-tools", headers=mia)
    assert r.status_code == 200, r.text
    tools = {t["name"]: t for t in r.json()["tools"]}
    takes = tools["data_views_query"]["parameters"]["properties"]
    assert takes["filters"]["items"]["properties"]["op"]["enum"][0] == "eq"
    assert "columns that you ask for" in tools["data_views_query"]["description"]
    r = ask_tool(client, mia, tool="data_views_list", arguments={})
    assert '"amount": "integer"' in r.json()["text"], r.text
    question = {"view": "report.metrics", "columns": ["name"], "limit": 1}
    r = ask_tool(client, mia, tool="data_views_query", arguments=question)
    assert r.json()["records"] == 1 and "more than these" in r.json()["text"], r.text
