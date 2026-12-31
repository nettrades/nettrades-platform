"""A new migration doesn't hold up people's work (#875, ADR-041).

Reading the SQL is not enough to know that: `ADD COLUMN ... CHECK (...)` reads
the whole table, and `ADD COLUMN ... REFERENCES` doesn't. So these tests apply
the migrations to a real PostgreSQL, one after the other, and ask it what each
of them did to the tables that were there before.

What to do when one of them fails: deploy/docker/migrations/README.md, "Tables
that people use".
"""

from __future__ import annotations

import re

import pytest

import schema_migrate as sm
from test_schema_migrate import INFRA, write

# The migrations before this one were made before there was any installation
# with people on it. They can't be edited, and only ever ran on small tables.
FIRST = 65

# Tables that stay small in every installation, so reading one takes no time:
# a handful of rows that an administrator makes. "table": why.
SMALL: dict[str, str] = {}

# Columns and tables that a migration may remove, because the code stopped
# using them at least two minor releases before. "table" or "table.column":
# the release that stopped using it.
UNUSED: dict[str, str] = {}

# With one of these a statement reads a table and stops nobody:
#   AccessShare, RowShare   ordinary reading
#   ShareUpdateExclusive    VALIDATE CONSTRAINT, CREATE INDEX CONCURRENTLY
HARMLESS = {"AccessShareLock", "RowShareLock", "ShareUpdateExclusiveLock"}


def _tables(conn) -> dict[int, str]:
    return dict(
        conn.execute(
            "SELECT oid, relname FROM pg_class WHERE relkind IN ('r', 'p')"
            " AND relnamespace = 'public'::regnamespace"
        ).fetchall()
    )


def _columns(conn) -> dict[str, tuple[str, bool]]:
    """'table.column': (type, is a value required that has no default)."""
    return {
        name: (kind, required)
        for name, kind, required in conn.execute(
            "SELECT c.relname || '.' || a.attname, format_type(a.atttypid, a.atttypmod),"
            " a.attnotnull AND NOT a.atthasdef AND a.attidentity = ''"
            " FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid"
            " WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition AND a.attnum > 0"
            " AND NOT a.attisdropped AND c.relnamespace = 'public'::regnamespace"
        ).fetchall()
    }


def _scans(conn) -> dict[int, int]:
    """How often this session has read each table from beginning to end."""
    return dict(
        conn.execute("SELECT relid, seq_scan FROM pg_stat_xact_user_tables").fetchall()
    )


# A rule that is a list of allowed values, as PostgreSQL writes it down:
#   CHECK ((kind = ANY (ARRAY['a'::text, 'b'::text])))   or, for one value,
#   CHECK ((kind = 'a'::text))
_LIST = re.compile(r"CHECK \(\(\w+ = (ANY .*|'[^']*'::text)\)\)(?: NOT VALID)?")


def _lists(conn) -> dict[str, set[str]]:
    """'table.rule': the values that a rule with a list of them allows."""
    found = {}
    for name, rule in conn.execute(
        "SELECT c.relname || '.' || r.conname, pg_get_constraintdef(r.oid)"
        " FROM pg_constraint r JOIN pg_class c ON c.oid = r.conrelid"
        " WHERE r.contype = 'c' AND c.relnamespace = 'public'::regnamespace"
    ).fetchall():
        if is_list := _LIST.fullmatch(rule):
            found[name] = set(re.findall(r"'([^']*)'::", is_list[1]))
    return found


def problems(dsn: str, folder, first: int) -> list[str]:
    """Apply the migrations of `folder`; what is wrong with those from `first`."""
    import psycopg

    found = []
    migrations = sm.load_migrations(folder)
    sm.ensure_database(dsn)
    with psycopg.connect(dsn, autocommit=True) as conn:
        for m in migrations:
            where = m.path.name
            steps = sm.online_steps(m)
            tables, columns, lists = _tables(conn), _columns(conn), _lists(conn)
            if steps is not None:
                sm._online(conn, m, steps, lambda *_: None)
            else:
                with conn.transaction():
                    before = _scans(conn)
                    conn.execute(m.sql())
                    locks: dict[int, set[str]] = {}
                    for table, mode in conn.execute(
                        "SELECT relation, mode FROM pg_locks"
                        " WHERE pid = pg_backend_pid() AND relation IS NOT NULL"
                    ).fetchall():
                        locks.setdefault(table, set()).add(mode)
                    for table, times in _scans(conn).items():
                        name = tables.get(table)
                        if (
                            name
                            and name not in SMALL
                            and times > before.get(table, 0)
                            and locks.get(table, set()) - HARMLESS
                        ):
                            found.append(
                                f"{where}: reads all of {name} while others can't write"
                            )
            after, gone = _columns(conn), set(tables.values())
            gone -= set(_tables(conn).values())
            found += [
                f"{where}: removes or renames the table {t}"
                for t in sorted(gone - set(UNUSED))
            ]
            for name, (kind, required) in columns.items():
                table = name.split(".")[0]
                if table in gone or name in UNUSED:
                    continue
                if name not in after:
                    found.append(f"{where}: removes or renames the column {name}")
                elif after[name][0] != kind:
                    found.append(f"{where}: changes the type of {name}")
                elif after[name][1] and not required:
                    found.append(f"{where}: {name} now needs a value")
            # A longer list is written out in full, so two migrations that are
            # made at the same time can each leave out what the other one adds.
            found += [
                f"{where}: {name} no longer allows {', '.join(sorted(lost))}"
                for name, allowed in _lists(conn).items()
                if (lost := lists.get(name, set()) - allowed)
            ]
            old = {n.split(".")[0] for n in columns}
            found += [
                f"{where}: {name} needs a value that the version before doesn't give"
                for name, (_, required) in after.items()
                if required and name not in columns and name.split(".")[0] in old
            ]
    return [f for f in found if int(f[:4]) >= first]


def test_the_migrations_of_the_platform_hold_nobody_up(pg_database):
    assert problems(pg_database(), INFRA, FIRST) == []


# --- the check itself: what it finds, and what it leaves alone ---------------

BASE = """
CREATE TABLE person (id int PRIMARY KEY, name text NOT NULL, note text);
CREATE TABLE message (id int PRIMARY KEY, person int, body text,
    CONSTRAINT body_said CHECK (body IN ('a')));
"""


@pytest.mark.parametrize(
    "sql, says",
    [
        ("CREATE INDEX i ON message (person);", "reads all of message"),
        (
            "ALTER TABLE message ADD COLUMN k text CHECK (k <> '');",
            "reads all of message",
        ),
        (
            "ALTER TABLE message ADD FOREIGN KEY (person) REFERENCES person (id);",
            "reads all of message",
        ),
        ("UPDATE message SET body = 'a';", "reads all of message"),
        ("DO $$ BEGIN DELETE FROM message; END $$;", "reads all of message"),
        ("ALTER TABLE message ALTER person TYPE bigint;", "changes the type"),
        ("ALTER TABLE person ALTER note SET NOT NULL;", "person.note now needs"),
        ("ALTER TABLE person DROP COLUMN note;", "removes or renames the column"),
        ("ALTER TABLE person RENAME note TO n;", "removes or renames the column"),
        (
            "ALTER TABLE message DROP CONSTRAINT body_said,"
            " ADD CONSTRAINT body_said CHECK (body IN ('b', 'c')) NOT VALID;",
            "message.body_said no longer allows a",
        ),
        ("DROP TABLE message;", "removes or renames the table message"),
        ("ALTER TABLE person ALTER name DROP DEFAULT, ADD age int NOT NULL;", "age"),
    ],
)
def test_it_finds(pg_database, tmp_path, sql, says):
    folder = write(tmp_path, {"0001_base.sql": BASE, "0002_new.sql": sql})
    found = problems(pg_database(), folder, 2)
    assert found and all(f.startswith("0002_new.sql: ") for f in found)
    assert any(says in f for f in found), found


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE t (id int, person int REFERENCES person (id)); CREATE INDEX i ON t (id);",
        "ALTER TABLE message ADD COLUMN k text NOT NULL DEFAULT 'x';",
        "ALTER TABLE message ADD COLUMN author int REFERENCES person (id);",
        "ALTER TABLE message DROP CONSTRAINT body_said,"
        " ADD CONSTRAINT body_said CHECK (body IN ('a', 'b')) NOT VALID;",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS i ON message (person);",
        "ALTER TABLE message VALIDATE CONSTRAINT body_said;",
        "CREATE VIEW v AS SELECT name FROM person;",
    ],
)
def test_it_leaves_alone(pg_database, tmp_path, sql):
    folder = write(tmp_path, {"0001_base.sql": BASE, "0002_new.sql": sql})
    assert problems(pg_database(), folder, 2) == []


def test_it_counts_from_the_first_new_one(pg_database, tmp_path):
    folder = write(
        tmp_path,
        {
            "0001_base.sql": BASE,
            "0002_old.sql": "CREATE INDEX i ON message (person);",
            "0003_new.sql": "CREATE INDEX j ON message (body);",
        },
    )
    assert problems(pg_database(), folder, 3) == [
        "0003_new.sql: reads all of message while others can't write"
    ]
