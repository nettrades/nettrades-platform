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
import re
import sys
from dataclasses import dataclass
from pathlib import Path

TABLE = "nettrades_schema_migrations"
# Any fixed 64-bit key; it only has to be the same for every runner.
LOCK_KEY = 0x4E54_4D49_4752_0001  # "NTMIGR" 1
FILE_RE = re.compile(r"^(\d{4})_([a-z0-9][a-z0-9_]*)\.sql$")
LOCK_TIMEOUT = "120s"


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
    if not status_only and ensure_database(dsn):
        log("[schema-migrate] created the database")
    with _connect(dsn, autocommit=True) as conn:
        check_utf8(conn)
        if as_role:
            from psycopg import sql

            conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(as_role)))
        conn.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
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
                with conn.transaction():
                    conn.execute(m.sql())
                    conn.execute(
                        f"INSERT INTO {TABLE} (version, name, checksum) VALUES (%s, %s, %s)",
                        (m.version, m.name, m.checksum),
                    )
                log(f"[schema-migrate] applied {m.version:04d}_{m.name}")
            if not pending:
                log(f"[schema-migrate] up to date at {current:04d}")
            return len(pending)
        finally:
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
