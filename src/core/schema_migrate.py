# =============================================================================
# FILE: src/core/schema_migrate.py
# PURPOSE:
#   Apply the Coordinator's database migrations automatically, so an upgrade
#   never needs a person to run SQL (ADR-041).
#
#   Before this, nettrades_infra's schema was one idempotent SQL file that an
#   installer script applied once. A table or column added in a later
#   release never reached an existing installation.
#
#   The runner:
#     * reads NNNN_name.sql files from one folder, numbered from 0001 with
#       no gaps;
#     * creates the database if it is missing;
#     * holds a Postgres advisory lock, so two starting containers never
#       apply the same migration twice;
#     * applies each pending file in its own transaction, together with its
#       row in nettrades_schema_migrations (version, name, SHA-256), so a
#       failed file changes nothing;
#     * never makes people wait for long. A statement that changes a table has
#       to wait until nobody uses the table, and everybody who comes later
#       queues behind it. So it waits BRIEF at most, gives way, and tries again;
#     * builds an index on a table that exists already while people read and
#       write (an "online" file, see online_steps). That can't be in a
#       transaction. When it is interrupted, the next start goes on with it;
#     * refuses to continue if a file that was already applied has changed
#       (a shipped migration must never be edited);
#     * accepts a database that is AHEAD of this release's files. That is a
#       rollback to the previous images, which expand/contract migrations
#       make safe.
#
#   Usage (the infra-migrate Compose service runs the first form):
#     python schema_migrate.py --dir <folder>             # apply pending
#     python schema_migrate.py --dir <folder> --status    # report only
#   The connection string comes from MIGRATIONS_DATABASE_URL. It is never
#   printed, because it contains the password.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import argparse
import hashlib
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

TABLE = "nettrades_schema_migrations"
# Any fixed 64-bit key; it only has to be the same for every runner.
LOCK_KEY = 0x4E54_4D49_4752_0001  # "NTMIGR" 1
FILE_RE = re.compile(r"^(\d{4})_([a-z0-9][a-z0-9_]*)\.sql$")

# How long one statement may wait for a table, in milliseconds. Everybody else
# who needs the table waits as long, so it is short. It is longer than
# PostgreSQL's deadlock_timeout (1 s), after which its own clean-up of a table
# (autovacuum) steps aside for whoever waits.
BRIEF_MS = 2_000
# How long a file is tried again before the update gives up, in seconds.
KEEP_TRYING = 300
# The longest pause between two tries, in seconds.
LONGEST_PAUSE = 15
# How long the building of an index may wait for transactions that were open
# before it, in milliseconds. Nobody waits for it meanwhile.
BUILD_WAIT_MS = 15 * 60_000
# How long to wait for another container that applies the migrations, in
# seconds: longer than the updater gives a version to start.
OTHER_RUNNER = 40 * 60


class MigrationError(Exception):
    """A problem that must stop the upgrade (the control plane does not start)."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path
    checksum: str

    def sql(self) -> str:
        return self.path.read_text(encoding="utf-8")


def checksum(data: bytes) -> str:
    # Line endings are normalised so a Windows checkout of the same file
    # (core.autocrlf) does not look like an edited migration.
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def load_migrations(folder: Path) -> list[Migration]:
    """Read and validate the migration files in `folder`, in order."""
    if not folder.is_dir():
        raise MigrationError(f"migrations folder not found: {folder}")
    found: dict[int, Migration] = {}
    for p in sorted(folder.iterdir()):
        if p.suffix != ".sql":
            continue  # README.md, editor and OS side files
        m = FILE_RE.match(p.name)
        if not m:
            raise MigrationError(
                f"bad migration file name {p.name!r}: expected NNNN_name.sql"
            )
        version = int(m.group(1))
        if version in found:
            raise MigrationError(
                f"two migrations numbered {version:04d}: {found[version].path.name}, {p.name}"
            )
        found[version] = Migration(version, m.group(2), p, checksum(p.read_bytes()))
    versions = sorted(found)
    if versions != list(range(1, len(versions) + 1)):
        raise MigrationError(
            f"migrations must be numbered 0001, 0002, ... with no gaps; found {versions}"
        )
    return [found[v] for v in versions]


# --- what is in a file -------------------------------------------------------

# One token of SQL in which a ";" doesn't end a statement: a comment, a text,
# a name in quotes, or a body between $$ and $$ (or $name$ and $name$).
_TOKEN = re.compile(
    r"""--[^\n]*
      | /\*.*?\*/
      | '(?:[^']|'')*'
      | "(?:[^"]|"")*"
      | \$(?P<tag>\w*)\$.*?\$(?P=tag)\$
      | ;
    """,
    re.S | re.X,
)
_NAME = r"[a-z_][a-z0-9_]*"
# "rest" starts with the columns: "(a, b) WHERE ..." or "USING gin (a)".
_BUILD = re.compile(
    rf"CREATE (?P<unique>UNIQUE )?INDEX CONCURRENTLY IF NOT EXISTS (?P<index>{_NAME})"
    rf" ON (?P<table>{_NAME}) ?(?P<rest>(?:\(|USING ).+)",
    re.I,
)
_REMOVE = re.compile(rf"DROP INDEX CONCURRENTLY IF EXISTS (?P<index>{_NAME})", re.I)
_VALIDATE = re.compile(
    rf"ALTER TABLE (?P<table>{_NAME}) VALIDATE CONSTRAINT (?P<rule>{_NAME})", re.I
)


def statements(sql: str) -> list[str]:
    """The statements of a file, without comments, each on one line.

    Texts and function bodies stay exactly as they are."""
    found, now, at = [], [], 0

    def plain(text: str) -> None:
        now.append(re.sub(r"\s+", " ", text))

    for m in _TOKEN.finditer(sql):
        plain(sql[at : m.start()])
        at = m.end()
        token = m.group()
        if token == ";":
            found.append("".join(now).strip())
            now = []
        elif token.startswith(("--", "/*")):
            now.append(" ")
        else:
            now.append(token)
    plain(sql[at:])
    found.append("".join(now).strip())
    return [re.sub(r"^ +| +$", "", s) for s in found if s]


def online_steps(m: Migration) -> list[re.Match] | None:
    """The steps of an "online" file, or None when `m` is an ordinary one.

    A file with CONCURRENTLY is applied step by step while people work. A
    failure in the middle can't be undone, so every step must be one that can
    be done again, and the file may contain nothing else."""
    parts = statements(m.sql())
    if not any(
        re.match(r"(CREATE|DROP|REINDEX)\b.*\bCONCURRENTLY\b", p, re.I) for p in parts
    ):
        return None
    steps = []
    for p in parts:
        step = next(
            (f for k in (_BUILD, _REMOVE, _VALIDATE) if (f := k.fullmatch(p))), None
        )
        if step is None:
            raise MigrationError(
                f"{m.path.name}: {p[:80]!r} can't be in a file with CONCURRENTLY. "
                "Only CREATE INDEX CONCURRENTLY IF NOT EXISTS name ON table (...), "
                "DROP INDEX CONCURRENTLY IF EXISTS name and ALTER TABLE name "
                "VALIDATE CONSTRAINT name can; put the rest into a file before it"
            )
        steps.append(step)
    return steps


def plan(
    migrations: list[Migration], applied: dict[int, str]
) -> tuple[list[Migration], list[int]]:
    """Return (pending migrations, versions applied but unknown to this release).

    `applied` maps version -> recorded checksum. Raises MigrationError when an
    applied file has changed, or when the database has a gap this release
    would fill out of order.
    """
    known = {m.version: m for m in migrations}
    for v, recorded in sorted(applied.items()):
        m = known.get(v)
        if m is not None and m.checksum != recorded:
            raise MigrationError(
                f"migration {v:04d}_{m.name} was changed after it was applied "
                f"(recorded sha256 {recorded[:12]}, file {m.checksum[:12]}); "
                "shipped migrations must never be edited: add a new one instead"
            )
    ahead = sorted(v for v in applied if v not in known)
    pending = [m for m in migrations if m.version not in applied]
    if ahead and pending:
        raise MigrationError(
            f"database has migrations {ahead} that this release does not know, "
            f"and is missing {[m.version for m in pending]}: refusing to apply out of order"
        )
    return pending, ahead


# --- database side -----------------------------------------------------------


def _connect(dsn: str, **kw):
    import psycopg  # deferred so the pure functions above import without it

    return psycopg.connect(dsn, **kw)


def create_database_sql(conn, dbname: str, owner: str | None = None):
    """The CREATE DATABASE statement for a NETTRADES database: always UTF-8.

    A new database copies template1, whose encoding is the cluster's default
    (SQL_ASCII or LATIN1 when the cluster was initialised under the C or a
    Latin-1 locale). When template1 isn't UTF-8, the database is created from
    template0 with ENCODING 'UTF8' and the C locale, which every encoding
    accepts, so the migrations and Keycloak always get UTF-8."""
    from psycopg import sql

    enc = conn.execute(
        "SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname = 'template1'"
    ).fetchone()
    q = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname))
    if owner:
        q = q + sql.SQL(" OWNER {}").format(sql.Identifier(owner))
    if not enc or enc[0] != "UTF8":
        q = q + sql.SQL(
            " TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C'"
        )
    return q


def check_utf8(conn, what: str = "the database") -> None:
    """Refuse a database that isn't UTF-8, with the way to fix it. The
    migrations and Keycloak store text in any language; in another encoding
    they fail part-way with "has no equivalent in encoding" errors."""
    enc = conn.execute("SHOW server_encoding").fetchone()[0]
    if enc != "UTF8":
        name = conn.execute("SELECT current_database()").fetchone()[0]
        raise MigrationError(
            f"{what} ({name}) uses the {enc} encoding; NETTRADES needs UTF8. "
            f"Create it again with: CREATE DATABASE {name} TEMPLATE template0 "
            "ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C'"
        )


def ensure_database(dsn: str) -> bool:
    """Create the target database if it does not exist. Returns True if created."""
    import psycopg
    from psycopg import errors, sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    dbname = conninfo_to_dict(dsn).get("dbname")
    if not dbname:
        raise MigrationError("MIGRATIONS_DATABASE_URL names no database")
    try:
        with _connect(dsn):
            return False
    except psycopg.OperationalError as e:
        if "does not exist" not in str(e):
            raise
    with _connect(make_conninfo(dsn, dbname="postgres"), autocommit=True) as conn:
        try:
            conn.execute(create_database_sql(conn, dbname))
        except errors.DuplicateDatabase:
            return False  # another runner created it first
    return True


def applied_versions(conn, create: bool = True) -> dict[int, str]:
    if not create:
        exists = conn.execute("SELECT to_regclass(%s)", (TABLE,)).fetchone()[0]
        if exists is None:
            return {}
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS {TABLE} ("
        " version    integer PRIMARY KEY,"
        " name       text NOT NULL,"
        " checksum   text NOT NULL,"
        " applied_at timestamptz NOT NULL DEFAULT now())"
    )
    rows = conn.execute(f"SELECT version, checksum FROM {TABLE}").fetchall()
    return {int(v): c for v, c in rows}


def _wait_at_most(conn, ms: int) -> None:
    conn.execute("SELECT set_config('lock_timeout', %s, false)", (str(ms),))


def _briefly(conn, work, what: str, log) -> None:
    """Do `work` in a transaction that waits BRIEF_MS at most for a table.

    When a table is in use for longer, everything of this try is undone, the
    people who queued behind it go on, and it is tried again after a pause."""
    from psycopg import errors

    end = time.monotonic() + KEEP_TRYING
    pause = 0.5
    told = False
    while True:
        try:
            _wait_at_most(conn, BRIEF_MS)
            with conn.transaction():
                work()
            return
        except (errors.LockNotAvailable, errors.DeadlockDetected):
            if time.monotonic() + pause > end:
                raise MigrationError(
                    f"{what}: something used a table for {KEEP_TRYING // 60} minutes "
                    "without a break. The database is as it was before this step. A "
                    "report, a backup or a forgotten session may have a transaction "
                    "open; this shows the oldest first: SELECT pid, application_name, "
                    "state, xact_start FROM pg_stat_activity ORDER BY xact_start. "
                    "Then start the update again"
                ) from None
            if not told:
                log(f"[schema-migrate] {what}: a table is in use, trying again")
                told = True
            # Not always the same pause, so that it doesn't meet the same
            # regular work every time.
            time.sleep(pause * random.uniform(0.7, 1.3))
            pause = min(pause * 2, LONGEST_PAUSE)


def _index(conn, name: str):
    """(is it complete, is it in use as a part of another) or None."""
    return conn.execute(
        "SELECT i.indisvalid, c.relispartition FROM pg_index i"
        " JOIN pg_class c ON c.oid = i.indexrelid WHERE i.indexrelid = to_regclass(%s)",
        (name,),
    ).fetchone()


def _build(conn, unique: bool, index: str, table: str, rest: str, what: str) -> None:
    """Build one index on one table while people read and write.

    An interrupted build leaves an index that PostgreSQL keeps up to date but
    never uses. It is removed first; a complete one stays."""
    from psycopg import errors

    there = _index(conn, index)
    if there and there[0]:
        return
    _wait_at_most(conn, BUILD_WAIT_MS)
    try:
        if there:
            conn.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {index}")
        conn.execute(
            f"CREATE {'UNIQUE ' if unique else ''}INDEX CONCURRENTLY {index}"
            f" ON {table} {rest}"
        )
    except errors.LockNotAvailable:
        raise MigrationError(
            f"{what}: a transaction has been open for {BUILD_WAIT_MS // 60_000} "
            f"minutes, so the index {index} could not be finished. Nothing is lost, "
            "and the next start of the update goes on from here"
        ) from None


def _online(conn, m: Migration, steps: list[re.Match], log) -> None:
    """Apply an "online" file: one step after the other, each repeatable."""
    what = f"{m.version:04d}_{m.name}"
    for step in steps:
        if step.re is _REMOVE:
            _wait_at_most(conn, BUILD_WAIT_MS)
            conn.execute(step.group())
            continue
        if step.re is _VALIDATE:
            # Reads the whole table, but others go on reading and writing.
            _briefly(conn, lambda s=step: conn.execute(s.group()), what, log)
            continue
        unique, index = bool(step["unique"]), step["index"].lower()
        table, rest = step["table"].lower(), step["rest"]
        # A table in parts (by month, by person) can't get an index in one go.
        # Each part gets its own, and together they become the table's. The
        # table's index is made first, empty: parts that are added from then on
        # get theirs by themselves.
        parts = conn.execute(
            "SELECT relid::regclass::text FROM pg_partition_tree(to_regclass(%s))"
            " WHERE isleaf AND parentrelid IS NOT NULL ORDER BY 1",
            (table,),
        ).fetchall()
        whole = conn.execute(
            "SELECT relkind = 'p' FROM pg_class WHERE oid = to_regclass(%s)", (table,)
        ).fetchone()
        if whole is None or not whole[0]:
            _build(conn, unique, index, table, rest, what)  # says it if missing
            log(f"[schema-migrate] {what}: index {index} is ready")
            continue
        _briefly(
            conn,
            lambda u=unique, i=index, t=table, r=rest: conn.execute(
                f"CREATE {'UNIQUE ' if u else ''}INDEX IF NOT EXISTS {i} ON ONLY {t} {r}"
            ),
            what,
            log,
        )
        for (part,) in parts:
            # At most 63 characters, and the same name after an interruption.
            mine = f"{index[:50]}_{hashlib.sha256(part.encode()).hexdigest()[:10]}"
            _build(conn, unique, mine, part, rest, what)
            if not _index(conn, mine)[1]:
                _briefly(
                    conn,
                    lambda i=index, p=mine: conn.execute(
                        f"ALTER INDEX {i} ATTACH PARTITION {p}"
                    ),
                    what,
                    log,
                )
        if not _index(conn, index)[0]:
            raise MigrationError(f"{what}: the index {index} is not complete")
        log(f"[schema-migrate] {what}: index {index} is ready ({len(parts)} parts)")


def _only_runner(conn, log) -> None:
    """Wait until no other container applies migrations.

    It asks again and again. A session that waited inside the database would
    count as an open transaction, for which the building of an index waits:
    both would wait for each other."""
    end = time.monotonic() + OTHER_RUNNER
    told = False
    while not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[
        0
    ]:
        if time.monotonic() > end:
            raise MigrationError(
                "another container has been applying the migrations for "
                f"{OTHER_RUNNER // 60} minutes; look at its log"
            )
        if not told:
            log("[schema-migrate] another container applies the migrations; waiting")
            told = True
        time.sleep(random.uniform(0.3, 0.7))


def migrate(
    dsn: str,
    folder: Path,
    status_only: bool = False,
    log=print,
    as_role: str | None = None,
) -> int:
    """Apply pending migrations. Returns the number applied (0 for --status).

    With ``as_role``, the session switches to that role first (SET ROLE), so
    the objects the migrations create belong to it (#262: nettrades_migrate).
    """
    migrations = load_migrations(folder)
    # A mistake in any file is found before anything is changed.
    online = {m.version: online_steps(m) for m in migrations}
    if not status_only and ensure_database(dsn):
        log("[schema-migrate] created the database")
    with _connect(dsn, autocommit=True) as conn:
        check_utf8(conn)
        if as_role:
            from psycopg import sql

            conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(as_role)))
        if not status_only:
            _only_runner(conn, log)
        try:
            applied = applied_versions(conn, create=not status_only)
            pending, ahead = plan(migrations, applied)
            current = max(applied, default=0)
            if ahead:
                log(
                    f"[schema-migrate] database is at {current:04d}, ahead of this release "
                    f"({len(migrations):04d}): running the previous release after a rollback"
                )
            if status_only:
                log(
                    f"[schema-migrate] database at {current:04d}; "
                    f"{len(pending)} pending: {[f'{m.version:04d}_{m.name}' for m in pending]}"
                )
                return 0
            for m in pending:
                steps = online[m.version]
                if steps is not None:
                    _online(conn, m, steps, log)

                def apply(m=m, ordinary=steps is None):
                    if ordinary:
                        conn.execute(m.sql())
                    conn.execute(
                        f"INSERT INTO {TABLE} (version, name, checksum) VALUES (%s, %s, %s)",
                        (m.version, m.name, m.checksum),
                    )

                _briefly(conn, apply, f"{m.version:04d}_{m.name}", log)
                log(f"[schema-migrate] applied {m.version:04d}_{m.name}")
            if not pending:
                log(f"[schema-migrate] up to date at {current:04d}")
            return len(pending)
        finally:
            # Ending the connection gives the lock back too, also after a crash.
            if not status_only and not conn.closed:
                conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Apply NETTRADES database migrations (ADR-041)."
    )
    ap.add_argument(
        "--dir", required=True, type=Path, help="folder of NNNN_name.sql files"
    )
    ap.add_argument(
        "--status", action="store_true", help="report the state; change nothing"
    )
    ap.add_argument(
        "--roles",
        action="store_true",
        help="set up the least-privilege roles first (db_roles.py, #262) and run "
        "the migrations as nettrades_migrate; needs MIGRATIONS_CHECKPOINT_DATABASE_URL "
        "and NETTRADES_DB_PASSWORD_FILE; with MIGRATIONS_KEYCLOAK_DATABASE_URL and "
        "NETTRADES_KEYCLOAK_DB_PASSWORD_FILE also Keycloak's database (#261)",
    )
    args = ap.parse_args(argv)
    dsn = os.environ.get("MIGRATIONS_DATABASE_URL", "")
    if not dsn:
        print("[schema-migrate] MIGRATIONS_DATABASE_URL is not set", file=sys.stderr)
        return 2
    as_role = None
    try:
        if args.roles and not args.status:
            import db_roles

            checkpoint_dsn = os.environ.get("MIGRATIONS_CHECKPOINT_DATABASE_URL", "")
            password_file = os.environ.get("NETTRADES_DB_PASSWORD_FILE", "")
            if not checkpoint_dsn or not password_file:
                print(
                    "[schema-migrate] --roles needs MIGRATIONS_CHECKPOINT_DATABASE_URL "
                    "and NETTRADES_DB_PASSWORD_FILE",
                    file=sys.stderr,
                )
                return 2
            for d in (dsn, checkpoint_dsn):
                if ensure_database(d):
                    print("[schema-migrate] created a database")
                # Before any role or object is created in it.
                with _connect(d) as c:
                    check_utf8(c)
            db_roles.ensure_roles(dsn, checkpoint_dsn, Path(password_file))
            # Keycloak's own database and role (#261), when it is deployed.
            kc_dsn = os.environ.get("MIGRATIONS_KEYCLOAK_DATABASE_URL", "")
            kc_password = os.environ.get("NETTRADES_KEYCLOAK_DB_PASSWORD_FILE", "")
            if bool(kc_dsn) != bool(kc_password):
                print(
                    "[schema-migrate] MIGRATIONS_KEYCLOAK_DATABASE_URL and "
                    "NETTRADES_KEYCLOAK_DB_PASSWORD_FILE go together",
                    file=sys.stderr,
                )
                return 2
            if kc_dsn:
                # "uid:gid" of the keycloak container's user, which must read
                # the password file (the image runs as 1000:0).
                owner = os.environ.get("NETTRADES_KEYCLOAK_DB_PASSWORD_OWNER", "")
                file_owner = None
                if owner:
                    uid, _, gid = owner.partition(":")
                    file_owner = (int(uid), int(gid or 0))
                db_roles.ensure_keycloak_database(
                    kc_dsn, Path(kc_password), file_owner=file_owner
                )
            as_role = db_roles.MIGRATE_ROLE
        migrate(dsn, args.dir, status_only=args.status, as_role=as_role)
    except MigrationError as e:
        print(f"[schema-migrate] FAILED: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # driver errors: report the type and message, never the DSN
        print(f"[schema-migrate] FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
