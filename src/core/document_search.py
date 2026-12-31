# =============================================================================
# FILE: src/core/document_search.py
# PURPOSE:
#   Finds the passages of a workspace's documents that answer a question
#   (#281), on the tables of migration 0038.
#
#       found = await document_search.search(pool, workspace_id, "How long is
#                                            the notice?", limit=8)
#       found[0]  {"file_id", "name", "number", "page", "heading", "text",
#                  "similarity"}
#
#   AN UPLOAD puts a row "waiting" into nettrades_document, in the transaction
#   that makes the file ready (files.py). Background jobs do the rest:
#     documents.read     asks the document reader for the text, cuts it into
#                        passages (passages.py) and stores them: from then on
#                        they are found by their words
#     documents.unread   starts that again where it was left undone, because the
#                        reader was away or the Coordinator stopped
#     documents.embed    gives the passages vectors (embeddings.py): from then
#                        on they are found by what they mean. One run in the
#                        whole installation asks the engine, for one passage at
#                        a time, so that a person's question never waits long;
#                        and it takes the workspaces in turns, so that
#                        nobody waits for another one's thousand files
#
#   A SEARCH takes the best by words and the best by meaning and puts them
#   together by their ranks (reciprocal rank fusion). Meaning finds "How do I
#   get out of the contract?" and other languages; words find names, numbers
#   and codes. Without the engine for vectors, words alone answer.
#
#   PRIVACY. Text and words come from files that are encrypted, so they are
#   too: with a key that comes from the files' key, which only OpenBao opens.
#   The words are keyed hashes, different in each workspace: the database can
#   compare them and not read them. The vectors are numbers as they are.
#   Somebody with a copy of the database could guess from them what a passage
#   is about, not read it.
#
#   WHO FINDS WHAT. The members of the workspace. Every statement names the
#   workspace. The search itself gives IDs only; the passages are read in
#   workspace_scope(), where the database shows no other workspace. A passage
#   goes in the transaction that deletes its file.
#
#   A DOCUMENT OF A PROJECT (projects.py) is found by the project's members, when
#   they search in the project. Every other search leaves it out from the start,
#   so it takes no place among the results either. And if a search went wrong,
#   the database would still not give anybody else the text.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import itertools
import json
import logging
import math
import os
import time
from typing import Any, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg.rows import dict_row

import documents
import embeddings
import file_store
import files
import jobs
import knowledge
import passages
import tenancy

_logger = logging.getLogger(__name__)

MAX_FOUND = 50
MAX_QUESTION = 20_000
EACH = 50  # how many the words and the vectors give
# How the two lists are put together: a place n gives weight / (RANK + n).
# Chosen by the questions of docs/developer/documents.md, "How good it is".
RANK, BY_WORDS, BY_MEANING = 10, 1, 2
LOOKED_AT = 3000  # passages with some of the words, at most
# Up to this many passages of a workspace are compared one by one, which takes
# some 25 ms and finds the best for sure. Above, the index is used.
EXACT = 50_000
BATCH = 16  # passages between two commits
NO_LIMIT = 2**40  # the file store has checked the size
UNREAD_EVERY = 600
EMBED_EVERY = 20
EMBED_SECONDS = 300  # one run; the next one goes on
IN_TURNS = 100  # workspaces
_NONCE = 12


# -----------------------------------------------------------------------------
# What is stored: sealed texts and hashed words
# -----------------------------------------------------------------------------
class _Keys:
    """The keys of one workspace's passages."""

    def __init__(self, index_key: bytes, workspace_id: str):
        self._index_key = index_key
        self._words = file_store.derived(index_key, f"words {workspace_id}")

    def _of(self, file_id: str) -> AESGCM:
        return AESGCM(file_store.derived(self._index_key, f"passages {file_id}"))

    def seal(self, file_id: str, number: int, passage: dict) -> bytes:
        nonce = os.urandom(_NONCE)
        text = json.dumps(passage, ensure_ascii=False).encode("utf-8", "replace")
        return nonce + self._of(file_id).encrypt(nonce, text, str(number).encode())

    def open(self, file_id: str, number: int, sealed: bytes) -> dict:
        nonce, text = bytes(sealed[:_NONCE]), bytes(sealed[_NONCE:])
        try:
            data = self._of(file_id).decrypt(nonce, text, str(number).encode())
        except (InvalidTag, ValueError):
            raise file_store.Damaged("a stored passage is damaged") from None
        return json.loads(data)

    def word(self, word: str) -> str:
        found = hmac.digest(self._words, word.encode(), hashlib.sha256)
        return base64.b64encode(found[:6]).decode()  # 2^48: no word meets another


async def _keys(pool, workspace_id: str) -> Optional[_Keys]:
    key = await files.current().index_key(pool)
    return None if key is None else _Keys(key, workspace_id)


async def _stems(cur, words: list[str], dictionary: str) -> dict[str, Optional[list]]:
    """The stems of each word; [] for one that says nothing, like "the"."""
    await cur.execute(
        "SELECT w AS word, ts_lexize(%s::regdictionary, w) AS stems"
        " FROM unnest(%s::text[]) w",
        (dictionary, words),
    )
    return {r["word"]: r["stems"] for r in await cur.fetchall()}


# -----------------------------------------------------------------------------
# An uploaded document
# -----------------------------------------------------------------------------
async def uploaded(pool, file_id: str) -> None:
    """Read a new document soon. When this doesn't happen, documents.unread
    does it later."""
    async with pool.connection() as conn, conn.transaction():
        await jobs.enqueue(
            conn.cursor(), "documents.read", {"file_id": file_id}, key=file_id
        )


async def _failed(pool, file_id: str, reason: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE nettrades_document SET state = 'failed', reason = %s,"
            " changed_at = now() WHERE file_id = %s",
            (reason[:300], file_id),
        )


@jobs.job("documents.read", "Reads the text of an uploaded document", attempts=5)
async def _read(work: jobs.Work) -> None:
    file_id, pool = work.payload["file_id"], work.pool
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT workspace_id, project_id FROM nettrades_document"
            " WHERE file_id = %s AND state = 'waiting'",
            (file_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return  # deleted since, or done
    workspace_id, project_id = row
    try:
        file, content = await files.current().get_as_platform(pool, file_id)
        found = await documents.read(file["name"], content, limit=NO_LIMIT)
        keys = await _keys(pool, workspace_id)
    except files.NotFound:
        return
    except documents.Refused as e:
        return await _failed(pool, file_id, str(e))
    except file_store.Damaged as e:
        return await _failed(pool, file_id, str(e))
    except (documents.Unavailable, file_store.Unavailable) as e:
        raise jobs.JobFailed(str(e)) from None

    cut = passages.cut(found["parts"])
    if not cut:
        return await _failed(pool, file_id, "there is no text in it. Is it a scan?")
    dictionary = knowledge.dictionary_of("\n".join(p["text"] for p in cut[:20]))
    words = [
        knowledge.words_of(f"{p['heading']}\n{p['text']}")[: knowledge.MOST_WORDS]
        for p in cut
    ]
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            stems = await _stems(cur, list({w for x in words for w in x}), dictionary)
            # The row is locked: a second run, or deleting the file, waits.
            await cur.execute(
                "UPDATE nettrades_document SET state = 'ready', reason = '',"
                " parts = %s, without_text = %s, cut = %s, changed_at = now()"
                " WHERE file_id = %s AND state = 'waiting'",
                (len(cut), len(found["without_text"]), found["cut"], file_id),
            )
            if cur.rowcount == 0:
                return
            await cur.executemany(
                "INSERT INTO nettrades_document_part"
                " (workspace_id, file_id, number, sealed, word_count, words,"
                " project_id)"
                " VALUES (%s, %s, %s, %s, %s, array_to_tsvector(%s::text[]), %s)",
                [
                    (
                        workspace_id,
                        file_id,
                        n,
                        keys.seal(file_id, n, p),
                        sum(stems[w] != [] for w in own),
                        list({keys.word(x) for w in own for x in (w, *(stems[w] or ()))}),
                        project_id,
                    )
                    for n, (p, own) in enumerate(zip(cut, words))
                ],  # fmt: skip
            )


@jobs.job(
    "documents.unread",
    "Looks for uploaded documents that were not read yet",
    every=UNREAD_EVERY,
)
async def _unread(work: jobs.Work) -> None:
    async with work.pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "SELECT file_id FROM nettrades_document d WHERE state = 'waiting'"
            " AND changed_at < now() - interval '5 minutes'"
            " AND NOT EXISTS (SELECT 1 FROM nettrades_job_run r"
            " WHERE r.job = 'documents.read' AND r.state IN ('queued', 'running')"
            " AND r.payload->>'file_id' = d.file_id)"
            " ORDER BY changed_at LIMIT 500"
        )
        for (file_id,) in await cur.fetchall():
            await jobs.enqueue(cur, "documents.read", {"file_id": file_id})


@jobs.job(
    "documents.embed",
    "Prepares uploaded documents to be found by what they mean",
    every=EMBED_EVERY,
    timeout=2 * EMBED_SECONDS,
)
async def _embed(work: jobs.Work) -> None:
    """Every workspace's oldest document, then its next one, and so on."""
    until = time.monotonic() + EMBED_SECONDS
    after = ""
    while embeddings.there() and time.monotonic() < until:
        async with work.pool.connection() as conn:
            cur = await conn.execute(
                "SELECT DISTINCT ON (workspace_id) workspace_id, file_id"
                " FROM nettrades_document WHERE state = 'ready'"
                " AND embedded_by <> %s AND workspace_id > %s"
                " ORDER BY workspace_id, file_id LIMIT %s",
                (embeddings.MODEL, after, IN_TURNS),
            )
            rows = await cur.fetchall()
        if not rows and not after:
            return
        after = rows[-1][0] if len(rows) == IN_TURNS else ""
        for workspace_id, file_id in rows:
            if not await _embed_one(work.pool, workspace_id, file_id, until):
                return


async def _embed_one(pool, workspace_id: str, file_id: str, until: float) -> bool:
    """False: the time is over. What is done is kept, and not done again."""
    keys = await _keys(pool, workspace_id)
    while time.monotonic() < until:
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT p.number, p.sealed, f.name FROM nettrades_document_part p"
                " JOIN nettrades_file f ON f.file_id = p.file_id"
                " WHERE p.workspace_id = %s AND p.file_id = %s"
                f" AND NOT EXISTS (SELECT 1 FROM {embeddings.TABLE} v"
                " WHERE v.workspace_id = p.workspace_id AND v.file_id = p.file_id"
                " AND v.number = p.number) ORDER BY p.number LIMIT %s",
                (workspace_id, file_id, BATCH),
            )
            rows = await cur.fetchall()
        if not rows:
            async with pool.connection() as conn:
                await conn.execute(
                    "UPDATE nettrades_document SET embedded_by = %s WHERE file_id = %s",
                    (embeddings.MODEL, file_id),
                )
            return True
        texts = []
        for number, sealed, name in rows:
            p = keys.open(file_id, number, sealed)
            title = name.rpartition(".")[0] or name
            texts.append((f"{title}: {p['heading']}" if p["heading"] else title, p["text"]))  # fmt: skip
        try:
            # Several in one request are no faster on a processor, and a
            # question would have to wait for all of them.
            vectors = [(await embeddings.of_passages([t]))[0] for t in texts]
        except embeddings.Unavailable as e:
            raise jobs.JobFailed(str(e)) from None
        async with pool.connection() as conn, conn.transaction():
            # The lock keeps the file from being deleted in between.
            cur = await conn.execute(
                "SELECT project_id FROM nettrades_document WHERE file_id = %s"
                " FOR SHARE",
                (file_id,),
            )
            document = await cur.fetchone()
            if document is None:
                return True
            await conn.execute(
                f"INSERT INTO {embeddings.TABLE}"
                " (workspace_id, file_id, number, embedding, project_id)"
                " SELECT %s, %s, n, v::halfvec(512), %s"
                " FROM unnest(%s::int[], %s::text[]) AS x (n, v) ON CONFLICT DO NOTHING",
                (
                    workspace_id,
                    file_id,
                    document[0],
                    [r[0] for r in rows],
                    [embeddings.written(v) for v in vectors],
                ),
            )
    return False


# -----------------------------------------------------------------------------
# Search
# -----------------------------------------------------------------------------
# Which documents a search looks at: those of the workspace, and with a project
# its own as well; with files, only these of them.
_WHERE = (
    " WHERE workspace_id = %(workspace)s"
    " AND (project_id IS NULL OR project_id = %(project)s::text)"
    " AND (%(files)s::text[] IS NULL OR file_id = ANY(%(files)s::text[]))"
)

# How many passages they have together.
_TOTAL = (
    "SELECT coalesce(sum(parts), 0) AS parts FROM nettrades_document"
    f"{_WHERE} AND state = 'ready'"
)

# In how many passages each word is; LOOKED_AT stands for "in many".
_HOW_MANY = (
    "SELECT (SELECT count(*) FROM (SELECT FROM nettrades_document_part"
    f"{_WHERE} AND words @@ a.q::tsquery"
    " LIMIT %(looked_at)s) x) AS n"
    " FROM unnest(%(asked)s::text[]) WITH ORDINALITY a (q, place) ORDER BY place"
)

_BY_WORDS = (
    "WITH asked AS (SELECT q::tsquery AS q, place"
    " FROM unnest(%(asked)s::text[]) WITH ORDINALITY u (q, place))"
    " SELECT file_id, number, word_count,"
    " (SELECT array_agg((p.words @@ q) ORDER BY place) FROM asked) AS has"
    f" FROM nettrades_document_part p{_WHERE}"
    " AND words @@ %(near)s::tsquery"
    " LIMIT %(looked_at)s"
)

_BY_MEANING = (
    "SELECT file_id, number, -(embedding <#> %(vector)s::halfvec(512)) AS similarity"
    " FROM {table}"
    f"{_WHERE}"
    " ORDER BY embedding <#> %(vector)s::halfvec(512) LIMIT %(limit)s"
)


def _sums(counted: list) -> list[int]:
    return list(itertools.accumulate(n for n, _ in counted))


async def _by_words(cur, keys: _Keys, question: str, given: dict, total: int) -> list:
    words = knowledge.words_of(question)[:200]
    stems = await _stems(cur, words, knowledge.dictionary_of(question))
    # The longest first: long words are rare.
    words = sorted((w for w in words if stems[w] != []), key=len, reverse=True)
    asked = [
        knowledge.either(keys.word(w), [keys.word(s) for s in stems[w] or ()])
        for w in words[: knowledge.MAX_WORDS]
    ]
    if not asked:
        return []
    given = given | {"looked_at": LOOKED_AT}
    await cur.execute(_HOW_MANY, given | {"asked": asked}, prepare=False)
    counted = [(r["n"], q) for r, q in zip(await cur.fetchall(), asked)]
    # The rarest first. Its passages are looked at, and the next word's, as
    # long as there aren't too many: the more common a word, the less it says.
    counted = sorted((n, q) for n, q in counted if n)
    if not counted:
        return []
    asked = [q for _, q in counted]
    enough = [
        q for (n, q), so_far in zip(counted, _sums(counted)) if so_far <= LOOKED_AT
    ]
    if counted[0][0] < LOOKED_AT:
        nears = [" | ".join(enough)]
    else:  # all of them are common: passages with every one, or with the first
        nears = [" & ".join(asked), asked[0]]
    rows: list = []
    for near in nears:
        await cur.execute(
            _BY_WORDS, given | {"asked": asked, "near": near}, prepare=False
        )
        rows = await cur.fetchall()
        if rows:
            break
    if not rows:
        return []
    # BM25, where a word is in a passage or not.
    worth = [math.log(1 + (total - n + 0.5) / (n + 0.5)) for n, _ in counted]
    usual = sum(r["word_count"] for r in rows) / len(rows) or 1

    def score(r) -> float:
        said = sum(w for w, has in zip(worth, r["has"]) if has)
        return said * 2.2 / (1 + 1.2 * (0.25 + 0.75 * r["word_count"] / usual))

    rows.sort(key=lambda r: (-score(r), r["file_id"], r["number"]))
    return [(r["file_id"], r["number"]) for r in rows[:EACH]]


async def _by_meaning(cur, vector: Any, given: dict, total: int) -> dict:
    if total <= EXACT:
        # The HNSW index can only be read as an index scan; without it, the
        # rows of the workspace are compared.
        await cur.execute("SET LOCAL enable_indexscan = off")
    else:
        await cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        await cur.execute("SET LOCAL hnsw.ef_search = 200")
    await cur.execute(
        _BY_MEANING.format(table=embeddings.TABLE),
        given | {"vector": embeddings.written(vector), "limit": EACH},
        prepare=False,
    )
    rows = sorted(await cur.fetchall(), key=lambda r: -r["similarity"])
    return {(r["file_id"], r["number"]): r["similarity"] for r in rows}


async def search(
    pool,
    workspace_id: str,
    question: str,
    *,
    limit: int = 8,
    file_ids: Optional[list[str]] = None,
    person: Optional[str] = None,
    project_id: Optional[str] = None,
) -> list[dict]:
    """The passages that have most to do with the question, the best first.
    file_ids: only in these files. project_id: also in the documents of this
    project, for person, one of its members."""
    question = question[:MAX_QUESTION].strip()
    limit = max(1, min(limit, MAX_FOUND))
    if not question or file_ids == []:
        return []
    keys = await _keys(pool, workspace_id)
    if keys is None:
        return []
    vector = None
    if embeddings.there():
        try:
            vector = await embeddings.of_question(question)
        except embeddings.Unavailable as e:
            _logger.warning("documents are searched by words only: %s", e)
    given = {"workspace": workspace_id, "files": file_ids, "project": project_id}
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_TOTAL, given, prepare=False)
            total = (await cur.fetchone())["parts"]
            if not total:
                return []
            said = await _by_words(cur, keys, question, given, total)
            meant = {}
            if vector is not None:
                meant = await _by_meaning(cur, vector, given, total)
            scores: dict[tuple, float] = {}
            for weight, found in ((BY_WORDS, said), (BY_MEANING, list(meant))):
                for rank, place in enumerate(found):
                    scores[place] = scores.get(place, 0) + weight / (RANK + rank)
            # Some may be of files whose time has just ended.
            best = sorted(scores, key=lambda x: (-scores[x], x))[: limit + EACH // 2]
            # The text itself: here the database decides who may have it.
            async with contextlib.AsyncExitStack() as scopes:
                if person is not None:
                    await scopes.enter_async_context(tenancy.person_scope(conn, person))
                await scopes.enter_async_context(
                    tenancy.workspace_scope(conn, workspace_id)
                )
                await cur.execute(
                    "SELECT p.file_id, p.number, p.sealed, f.name"
                    " FROM unnest(%s::text[], %s::int[]) AS b (file_id, number)"
                    " JOIN nettrades_document_part p ON p.workspace_id = %s"
                    " AND p.file_id = b.file_id AND p.number = b.number"
                    " JOIN nettrades_file f ON f.file_id = p.file_id"
                    " WHERE f.state = 'ready'"
                    " AND (f.expires_at IS NULL OR f.expires_at > now())",
                    ([f for f, _ in best], [n for _, n in best], workspace_id),
                )
                rows = {(r["file_id"], r["number"]): r for r in await cur.fetchall()}
    result = []
    for place in best:
        if place in rows and len(result) < limit:
            row = rows[place]
            near = meant.get(place)
            result.append(
                {
                    "file_id": row["file_id"],
                    "name": row["name"],
                    "number": row["number"],
                    **keys.open(row["file_id"], row["number"], row["sealed"]),
                    "similarity": None if near is None else round(float(near), 3),
                }
            )
    return result


async def states(
    pool, workspace_id: str, file_ids: list[str], *, person: Optional[str] = None
) -> dict[str, dict]:
    """How far documents are, by their IDs: "waiting", "ready" or "failed",
    and why."""
    async with files.in_workspace(pool, workspace_id, person) as cur:
        await cur.execute(
            "SELECT file_id, state, reason, parts, without_text, cut,"
            " embedded_by = %s AS by_meaning"
            " FROM nettrades_document WHERE file_id = ANY(%s)",
            (embeddings.MODEL, file_ids),
        )
        return {row["file_id"]: row for row in await cur.fetchall()}


async def state(
    pool, workspace_id: str, file_id: str, *, person: Optional[str] = None
) -> dict:
    """How far one document is."""
    found = await states(pool, workspace_id, [file_id], person=person)
    if file_id not in found:
        raise files.NotFound("no such document in this workspace")
    return found[file_id]
