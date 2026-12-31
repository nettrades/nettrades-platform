# =============================================================================
# FILE: src/core/files.py
# PURPOSE:
#   The platform's file store (#274): documents, pictures, recordings and
#   datasets that people upload. The rows are in nettrades_file (migration
#   0026), the content is in file_store.py, encrypted.
#
#       f = await store.put(pool, workspace_id, "document", "report.pdf",
#                           pieces, by=caller.changed_by)
#       f = await store.stat(pool, workspace_id, f["file_id"])
#       f, pieces = await store.get(pool, workspace_id, f["file_id"])
#       await store.delete(pool, workspace_id, f["file_id"], by=...)
#
#   A file belongs to one workspace. Every query runs inside
#   tenancy.workspace_scope(), so the database itself shows no other
#   workspace's files. Another workspace's file is "not found".
#
#   A FILE OF A PROJECT (projects.py) is for the project's members only. The
#   functions here take the person who asks; the database then shows the files
#   of their projects as well. Without a person, or for somebody who isn't a
#   member, such a file is "not found" and in no list.
#
#   A FILE IS NEVER HELD WHOLE. It is checked, hashed, scanned, encrypted and
#   written in pieces while it arrives, so many large uploads at a time need
#   little memory, and nothing unencrypted reaches the disk.
#
#   THE ROW COMES FIRST, with the state "uploading", so there is never content
#   that no row knows of. It becomes "ready" in one transaction with its
#   record, after the content is on the disk for good. When this process ends
#   in between, the clean-up removes both.
#
#   DELETING hides a file at once. The clean-up job removes its content after
#   retention.deleted_files_days, so that a backup of the database made
#   meanwhile still finds what it lists.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import unicodedata
from typing import AsyncIterator, Optional

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import file_checks
import file_store
import jobs
import settings
import tenancy
from file_checks import KINDS, Refused
from file_store import PIECE, StoreError, Unavailable

__all__ = ["Files", "KINDS", "NotFound", "Refused", "StoreError", "Unavailable"]

_logger = logging.getLogger(__name__)

MAX_LIST = 200
MAX_IN_PROJECT = 1000  # files; a search in a project names them all
MAX_KEEP_DAYS = 3650
UPLOAD_SECONDS = 6 * 3600  # an upload that takes longer is given up
CLEAN_EVERY = 3600
PORTION = 200
_COLUMNS = (
    "file_id, workspace_id, kind, name, media_type, size, sha256, created_by,"
    " created_at, expires_at, project_id"
)


class NotFound(LookupError):
    """There is no such file in this workspace."""


class NotAllowed(PermissionError):
    """Only who uploaded it, or an administrator of the workspace, may. In a
    project: a manager of the project."""


class Invalid(ValueError):
    """The kind, the name or a number is not valid."""


class NoRoom(RuntimeError):
    """The project has as many files as one can have."""


def clean_name(name: str) -> str:
    """The name to show: the last part of a path, without control characters.
    It is never used as a path."""
    name = name.replace("\\", "/").rpartition("/")[2]
    # C: control, format (such as turning the direction of writing), private.
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    if not name or name in (".", ".."):
        raise Invalid("the file needs a name")
    if len(name) > 255:
        raise Invalid("the name of the file is longer than 255 characters")
    return name


@contextlib.asynccontextmanager
async def in_workspace(pool, workspace_id: str, person: Optional[str] = None):
    """A transaction that sees the files of the workspace, and with a person
    those of their projects there too."""
    async with pool.connection() as conn, conn.transaction():
        async with contextlib.AsyncExitStack() as scopes:
            if person is not None:
                await scopes.enter_async_context(tenancy.person_scope(conn, person))
            await scopes.enter_async_context(
                tenancy.workspace_scope(conn, workspace_id)
            )
            async with conn.cursor(row_factory=dict_row) as cur:
                yield cur


@contextlib.asynccontextmanager
async def _as_platform(pool):
    """A transaction for the platform's own work on any file, such as reading a
    new document. Never for a request."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            yield cur


async def _record(cur, file_id, workspace_id, action, detail, by) -> None:
    await cur.execute(
        "INSERT INTO nettrades_file_change"
        " (file_id, workspace_id, action, detail, changed_by)"
        " VALUES (%s, %s, %s, %s, %s)",
        (file_id, workspace_id, action, Jsonb(detail), by),
    )


async def _pieces(source: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """The same bytes in pieces of about 1 MiB: the network gives small ones,
    and each piece costs a change of thread."""
    waiting = bytearray()
    async for data in source:
        waiting += data
        if len(waiting) >= PIECE:
            yield bytes(waiting)
            waiting.clear()
    if waiting:
        yield bytes(waiting)


class _Receiving:
    """What happens to the bytes of one upload, in a thread."""

    def __init__(self, writing, sealer: file_store.Sealer):
        self._writing, self._sealer = writing, sealer
        self._hash = hashlib.sha256()
        self.size = 0

    def begin(self) -> None:
        self._writing.write(self._sealer.header)

    def add(self, data: bytes) -> None:
        self._hash.update(data)
        self._writing.write(self._sealer.add(data))
        self.size += len(data)

    def end(self) -> str:
        self._writing.write(self._sealer.end())
        self._writing.keep()
        return self._hash.hexdigest()


class Files:
    """The file store: place holds the content, keys opens the data keys, and
    scanner is the address of clamd or ""."""

    def __init__(self, place, keys, scanner: str = ""):
        self._place, self._keys, self._scanner = place, keys, scanner

    # -- keys -----------------------------------------------------------------
    async def key_in_use(self, pool) -> tuple[str, bytes]:
        """(key_id, data key) for what is stored now. Makes the first key."""
        tenant = await tenancy.get_tenant(pool)
        tenant_id = tenant["tenant_id"]
        find = (
            "SELECT key_id, wrapped FROM nettrades_file_key"
            " WHERE tenant_id = %s AND retired_at IS NULL"
        )
        async with pool.connection() as conn:
            row = await (await conn.execute(find, (tenant_id,))).fetchone()
        if row is None:
            wrapped = await self._keys.new_key(tenant_id)
            async with pool.connection() as conn:
                # Two replicas can be here at once: one key stays.
                await conn.execute(
                    "INSERT INTO nettrades_file_key (key_id, tenant_id, wrapped)"
                    " VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                    (tenancy.new_id("fky"), tenant_id, wrapped),
                )
                row = await (await conn.execute(find, (tenant_id,))).fetchone()
        return row[0], await self._keys.open(tenant_id, row[1])

    async def key(self, pool, key_id: str) -> bytes:
        async with pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT tenant_id, wrapped FROM nettrades_file_key"
                    " WHERE key_id = %s",
                    (key_id,),
                )
            ).fetchone()
        return await self._keys.open(*row)

    async def index_key(self, pool) -> Optional[bytes]:
        """The key for what is kept to find passages in the files
        (document_search.py); None while no file was ever stored. It comes
        from the tenant's first data key, so it stays the same when files get
        a new one."""
        async with pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT tenant_id, wrapped FROM nettrades_file_key"
                    " ORDER BY created_at, key_id LIMIT 1"
                )
            ).fetchone()
        if row is None:
            return None
        return file_store.derived(await self._keys.open(*row), "nettrades index 1")

    # -- put ------------------------------------------------------------------
    async def put(
        self,
        pool,
        workspace_id: str,
        kind: str,
        name: str,
        source: AsyncIterator[bytes],
        *,
        by: str,
        declared: Optional[int] = None,
        keep_days: Optional[int] = None,
        person: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> dict:
        """Store what source gives. declared is the size the sender announced,
        if any; keep_days deletes the file by itself after that time;
        project_id puts it into a project that person is a member of. Raises
        Refused, with a record, for a file that isn't accepted."""
        if kind not in KINDS:
            raise Invalid(f"kind must be one of {', '.join(KINDS)}")
        if keep_days is not None and not 1 <= keep_days <= MAX_KEEP_DAYS:
            raise Invalid(f"keep_days must be from 1 to {MAX_KEEP_DAYS}")
        name = clean_name(name)
        file_id = tenancy.new_id("fil")
        try:
            async with asyncio.timeout(UPLOAD_SECONDS):
                return await self._put(
                    pool, workspace_id, file_id, kind, name, source, by,
                    declared, keep_days, person, project_id,
                )  # fmt: skip
        except Refused as r:
            async with in_workspace(pool, workspace_id) as cur:
                detail = {"kind": kind, "reason": r.reason}
                await _record(cur, file_id, workspace_id, "refuse", detail, by)
            raise

    async def _put(
        self, pool, workspace_id, file_id, kind, name, source, by, declared,
        keep_days, person, project_id,
    ) -> dict:  # fmt: skip
        megabytes = await settings.value(pool, f"files.{kind}_mb")
        limit = megabytes * 1024**2
        too_large = Refused("size", f"the file is larger than {megabytes} MB")
        if declared is not None and declared > limit:
            raise too_large
        room = await asyncio.to_thread(self._place.room)
        if room < (declared or PIECE):
            raise Unavailable("the file store is full")

        # The start of the file says its type, before anything is stored.
        pieces = _pieces(source)
        first = await anext(pieces, b"")
        if not first:
            raise Refused("empty", "the file is empty")
        found = file_checks.media_type(first[: file_checks.HEAD], name)
        if found not in KINDS[kind]:
            raise Refused("type", f"this type of file is not accepted as {kind}")
        text = file_checks.TextCheck() if file_checks.is_text(found) else None

        key_id, data_key = await self.key_in_use(pool)
        async with in_workspace(pool, workspace_id, person) as cur:
            if project_id is not None:
                await _room_in_project(cur, project_id)
            await cur.execute(
                "INSERT INTO nettrades_file"
                " (file_id, workspace_id, kind, name, key_id, created_by, expires_at,"
                " project_id) VALUES (%s, %s, %s, %s, %s, %s,"
                " now() + make_interval(days => %s), %s)",
                (
                    file_id, workspace_id, kind, name, key_id, by, keep_days,
                    project_id,
                ),
            )  # fmt: skip
        writing = scan = None
        try:
            if self._scanner:
                scan = await file_checks.Scan.begin(self._scanner)
            writing = await asyncio.to_thread(self._place.create, file_id)
            receiving = _Receiving(writing, file_store.Sealer(data_key, file_id))
            await asyncio.to_thread(receiving.begin)
            piece = first
            while piece:
                if receiving.size + len(piece) > limit:
                    raise too_large
                if receiving.size + len(piece) > room:
                    raise Unavailable("the file store is full")
                if text is not None:
                    text.add(piece)
                if scan is not None:
                    await scan.add(piece)
                await asyncio.to_thread(receiving.add, piece)
                piece = await anext(pieces, b"")
            if text is not None:
                text.add(b"", last=True)
            if scan is not None:
                await scan.end()
            sha256 = await asyncio.to_thread(receiving.end)

            # Somebody who was taken out of the project meanwhile finds no row.
            async with in_workspace(pool, workspace_id, person) as cur:
                await cur.execute(
                    "UPDATE nettrades_file SET state = 'ready', media_type = %s,"
                    " size = %s, sha256 = %s"
                    " WHERE file_id = %s AND state = 'uploading'"
                    f" RETURNING {_COLUMNS}",
                    (found, receiving.size, sha256, file_id),
                )
                row = await cur.fetchone()
                if row is None:
                    raise Unavailable("the upload was given up")
                detail = {"kind": kind, "media_type": found, "size": row["size"]}
                detail["sha256"] = sha256
                if project_id is not None:
                    detail["project_id"] = project_id
                await _record(cur, file_id, workspace_id, "upload", detail, by)
                if kind == "document":
                    await cur.execute(
                        "INSERT INTO nettrades_document"
                        " (file_id, workspace_id, project_id) VALUES (%s, %s, %s)",
                        (file_id, workspace_id, project_id),
                    )
            return row
        except BaseException as e:
            # Also when the sender has gone. If this fails too, the clean-up
            # job finds the row.
            if writing is not None:
                await asyncio.to_thread(writing.drop)
            try:
                await self._remove(pool, file_id, "uploading")
            except Exception as again:
                _logger.warning(
                    "an upload is left to the clean-up: %s", type(again).__name__
                )
            if isinstance(e, OSError):  # the disk
                raise Unavailable(
                    f"the file store can't be used: {e.strerror}"
                ) from None
            raise
        finally:
            if scan is not None:
                scan.close()

    async def _remove(self, pool, file_id: str, state: str) -> None:
        """The content, then the row: when this is cut off, it is done again."""
        async with pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                "SELECT 1 FROM nettrades_file WHERE file_id = %s AND state = %s"
                " FOR UPDATE SKIP LOCKED",
                (file_id, state),
            )
            if await cur.fetchone() is None:
                return
            await asyncio.to_thread(self._place.delete, file_id)
            await conn.execute(
                "DELETE FROM nettrades_file WHERE file_id = %s", (file_id,)
            )

    # -- stat, list, get --------------------------------------------------------
    async def stat(
        self, pool, workspace_id: str, file_id: str, *, person: Optional[str] = None
    ) -> dict:
        async with in_workspace(pool, workspace_id, person) as cur:
            return await self._row(cur, file_id)

    @staticmethod
    async def _row(cur, file_id: str, more: str = "", lock: str = "") -> dict:
        await cur.execute(
            f"SELECT {_COLUMNS}{more} FROM nettrades_file"
            " WHERE file_id = %s AND state = 'ready'"
            f" AND (expires_at IS NULL OR expires_at > now()){lock}",
            (file_id,),
        )
        row = await cur.fetchone()
        if row is None:
            raise NotFound("no such file in this workspace")
        return row

    async def page(
        self,
        pool,
        workspace_id: str,
        *,
        kind: Optional[str] = None,
        limit: int = 50,
        before: Optional[str] = None,
        person: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> tuple[list[dict], Optional[str]]:
        """(files, next): the newest first; next is before of the next page.
        Those of the workspace, or those of one project."""
        async with in_workspace(pool, workspace_id, person) as cur:
            await cur.execute(
                f"SELECT {_COLUMNS} FROM nettrades_file"
                " WHERE workspace_id = %s AND state = 'ready'"
                " AND (expires_at IS NULL OR expires_at > now())"
                + (" AND project_id = %s" if project_id else " AND project_id IS NULL")
                + (" AND kind = %s" if kind else "")
                + (" AND file_id < %s" if before else "")
                + " ORDER BY file_id DESC LIMIT %s",
                [workspace_id, *filter(None, (project_id, kind, before)), limit + 1],
                prepare=False,
            )
            found = await cur.fetchall()
        files = found[:limit]
        return files, files[-1]["file_id"] if len(found) > limit else None

    async def get(
        self, pool, workspace_id: str, file_id: str, *, person: Optional[str] = None
    ) -> tuple[dict, AsyncIterator[bytes]]:
        """The row, and the content piece by piece. The first piece is opened
        before this returns, so a file that is missing or damaged is an error
        and not a download that breaks off."""
        async with in_workspace(pool, workspace_id, person) as cur:
            row = await self._row(cur, file_id, ", key_id")
        return await self._content(pool, row)

    async def get_as_platform(
        self, pool, file_id: str
    ) -> tuple[dict, AsyncIterator[bytes]]:
        """As get(), of any workspace and project, for a job of the platform
        that nobody asked for. Never for a request."""
        async with _as_platform(pool) as cur:
            row = await self._row(cur, file_id, ", key_id")
        return await self._content(pool, row)

    async def _content(self, pool, row: dict) -> tuple[dict, AsyncIterator[bytes]]:
        file_id = row["file_id"]
        data_key = await self.key(pool, row.pop("key_id"))
        opened = await asyncio.to_thread(self._place.read, file_id)
        pieces = file_store.unseal(opened, data_key, file_id)
        try:
            first = await asyncio.to_thread(next, pieces)
        except BaseException:
            opened.close()
            raise

        async def content():
            try:
                piece = first
                while piece:
                    yield piece
                    piece = await asyncio.to_thread(next, pieces, b"")
            finally:
                opened.close()

        return row, content()

    # -- delete ---------------------------------------------------------------
    async def delete(
        self,
        pool,
        workspace_id: str,
        file_id: str,
        *,
        by: str,
        principal_id: Optional[str] = None,
    ) -> None:
        """Hide a file and leave its content to the clean-up. principal_id: the
        person who asks, who must have uploaded it or be an administrator of
        the workspace, or a manager of the file's project; None for the platform
        itself, which deletes the workspace's own files only."""
        async with in_workspace(pool, workspace_id, principal_id) as cur:
            row = await self._row(cur, file_id, lock=" FOR UPDATE")
            if principal_id is not None and row["created_by"] != principal_id:
                if row["project_id"] is not None:
                    if not await _manages(cur, row["project_id"]):
                        raise NotAllowed(
                            "only who uploaded a file, or a manager of its"
                            " project, can delete it"
                        )
                elif await _role(cur, workspace_id, principal_id) != "admin":
                    raise NotAllowed(
                        "only who uploaded a file, or an administrator of its"
                        " workspace, can delete it"
                    )
            await cur.execute(
                "UPDATE nettrades_file SET state = 'deleted', deleted_at = now()"
                " WHERE file_id = %s",
                (file_id,),
            )
            detail = {"kind": row["kind"], "size": row["size"], "sha256": row["sha256"]}
            await _record(cur, file_id, workspace_id, "delete", detail, by)
            # Its passages go with it, so nobody finds them from now on.
            await cur.execute(
                "DELETE FROM nettrades_document WHERE file_id = %s", (file_id,)
            )

    # -- clean-up -------------------------------------------------------------
    async def clean(self, pool) -> None:
        """Hide what has expired; remove what was deleted long enough ago, and
        uploads that were cut off."""
        await _expire(pool)
        days = await settings.value(pool, "retention.deleted_files_days")
        await self._remove_all(
            pool, "deleted", "deleted_at <= now() - make_interval(days => %s)", days
        )
        await self._remove_all(
            pool,
            "uploading",
            "created_at < now() - make_interval(secs => %s)",
            2 * UPLOAD_SECONDS,
        )

    async def _remove_all(self, pool, state: str, old: str, value: int) -> None:
        after = ""
        while True:
            async with pool.connection() as conn:
                cur = await conn.execute(
                    f"SELECT file_id FROM nettrades_file WHERE state = '{state}'"
                    f" AND {old} AND file_id > %s ORDER BY file_id LIMIT {PORTION}",
                    (value, after),
                )
                ids = [i for (i,) in await cur.fetchall()]
            for file_id in ids:
                await self._remove(pool, file_id, state)
            if len(ids) < PORTION:
                return
            after = ids[-1]


async def _expire(pool) -> None:
    while True:
        async with pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                "WITH due AS (SELECT file_id FROM nettrades_file"
                " WHERE state = 'ready' AND expires_at <= now()"
                " LIMIT %s FOR UPDATE SKIP LOCKED),"
                " gone AS (UPDATE nettrades_file f"
                " SET state = 'deleted', deleted_at = now() FROM due"
                " WHERE f.file_id = due.file_id RETURNING f.*),"
                " passages AS (DELETE FROM nettrades_document d USING gone"
                " WHERE d.file_id = gone.file_id)"
                " INSERT INTO nettrades_file_change"
                " (file_id, workspace_id, action, detail, changed_by)"
                " SELECT file_id, workspace_id, 'delete', jsonb_build_object("
                "'kind', kind, 'size', size, 'sha256', sha256, 'expired', true),"
                " 'system' FROM gone",
                (PORTION,),
            )
            if cur.rowcount < PORTION:
                return


async def _room_in_project(cur, project_id: str) -> None:
    """The project is one of the person of this transaction, and takes one more
    file. Uploads at the same time wait for each other here."""
    await cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"files of {project_id}",),
    )
    await cur.execute(
        "SELECT (SELECT count(*) FROM nettrades_file f"
        " WHERE f.project_id = p.project_id AND f.state <> 'deleted') AS n"
        " FROM nettrades_project p WHERE p.project_id = %s"
        " AND p.deleted_at IS NULL",
        (project_id,),
    )
    row = await cur.fetchone()
    if row is None:
        raise NotFound("no such project")
    if row["n"] >= MAX_IN_PROJECT:
        raise NoRoom(f"a project has at most {MAX_IN_PROJECT:,} files")


async def _manages(cur, project_id: str) -> bool:
    """Whether the person of this transaction manages the project. The database
    shows them no membership but their own."""
    await cur.execute(
        "SELECT 1 FROM nettrades_project_member"
        " WHERE project_id = %s AND role = 'manager'",
        (project_id,),
    )
    return await cur.fetchone() is not None


async def delete_those_of(cur, project_id: str, *, by: str) -> int:
    """Hide all files of a project that is deleted, in its transaction. Returns
    how many. An upload that is still running finds the project gone."""
    await cur.execute(
        "WITH gone AS (UPDATE nettrades_file SET state = 'deleted',"
        " deleted_at = now() WHERE project_id = %s AND state = 'ready'"
        " RETURNING *),"
        " passages AS (DELETE FROM nettrades_document d USING gone"
        " WHERE d.file_id = gone.file_id)"
        " INSERT INTO nettrades_file_change"
        " (file_id, workspace_id, action, detail, changed_by)"
        " SELECT file_id, workspace_id, 'delete', jsonb_build_object("
        "'kind', kind, 'size', size, 'sha256', sha256, 'project_id', project_id),"
        " %s FROM gone",
        (project_id, by),
    )
    return cur.rowcount


async def _role(cur, workspace_id: str, principal_id: str) -> Optional[str]:
    await cur.execute(
        "SELECT role FROM nettrades_workspace_membership"
        " WHERE workspace_id = %s AND principal_id = %s",
        (workspace_id, principal_id),
    )
    row = await cur.fetchone()
    return row["role"] if row else None


async def workspaces_of(pool, principal_id: str) -> list[str]:
    """The workspaces a person is a member of."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT workspace_id FROM nettrades_workspace_membership"
            " WHERE principal_id = %s ORDER BY workspace_id",
            (principal_id,),
        )
        return [w for (w,) in await cur.fetchall()]


# -----------------------------------------------------------------------------
# The store of this process
# -----------------------------------------------------------------------------
_files: Optional[Files] = None


def configure(files: Optional[Files]) -> None:
    """Set the store; None: there is none, and the routes answer 503."""
    global _files
    _files = files


def configure_from_env(env) -> None:
    place, keys = file_store.from_env(env)
    if place is None or keys is None:
        _logger.warning("the file store is off: its folder or OpenBao is not set up")
        configure(None)
        return
    configure(Files(place, keys, env.get("NETTRADES_FILE_SCANNER", "").strip()))


def current() -> Files:
    if _files is None:
        raise Unavailable("the file store is not set up")
    return _files


@jobs.job(
    "files.clean",
    "Removes deleted and expired files, and what is left of uploads that were cut off",
    every=CLEAN_EVERY,
)
async def _clean(work: jobs.Work) -> None:
    if _files is not None:
        await _files.clean(work.pool)
