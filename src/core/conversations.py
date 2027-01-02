# =============================================================================
# FILE: src/core/conversations.py
# PURPOSE:
#   People's conversations with the models and the agents (#643). They are kept
#   here, encrypted, so a person can go on with one on any computer.
#
#   A question to POST /v1/chat/completions, or to POST /runs for the agents,
#   says to which conversation it belongs:
#
#       "nettrades": {"conversation": {"id": "cnv_...", "parent": 4}}
#
#   "messages" then holds only what is new: the person's question, and before
#   it, if there are any, their instructions as a system message. This module
#   puts the messages before it in front, as they are stored. So the model is
#   asked exactly what is kept, and a long conversation isn't sent each time.
#
#   parent   the message that the question follows; 0 begins at the beginning.
#            Without a question, parent is a question that is answered again
#   files    the names of what the last parts of the question hold
#
#   The answer brings {"nettrades": {"conversation": {"id", "question",
#   "answer", "kept"}}}: the numbers of the two messages. When it is streamed,
#   the numbers come first, and "kept" comes before the end.
#
#   NOTHING IS REPLACED. Every message names the one before it. Another answer,
#   or a question in other words, is one more message with the same parent, and
#   the conversation remembers which of them the person sees.
#
#   A QUESTION IS STORED BEFORE A MODEL IS ASKED, and with it the place for the
#   answer. What is written is stored when it ends, also when the person stops
#   it or the engine breaks. If the question can't be stored, no model is asked.
#
#   WHO SEES IT: the person, as long as they are a member of the workspace.
#   Every query of a person runs inside tenancy.person_scope(), so the database
#   itself shows nobody else's.
#
#   HOW LONG THEY ARE KEPT, and whether people may delete them, the
#   administrator says (conversation_rules.py). Deleting hides a conversation at
#   once. Two background jobs remove what the rules and the holds let go: what
#   people deleted, every few minutes, and what is old, once a day.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import conversation_rules
import file_store
import files
import jobs
import knowledge
import tenancy
import web_search

_logger = logging.getLogger(__name__)

FIELD = "nettrades"
NEW = "New conversation"
MAX_TITLE = 200
MAX_LIST = 100
MAX_MESSAGES = 100  # one page of a conversation
MAX_UPLOAD = 2000  # messages in one conversation that is uploaded
UPLOAD_BYTES = 16 << 20
MAX_FILES = 50
MAX_FOUND = 50
WORDS = 2000  # of one message that it can be found by
SEARCHED = 20_000  # messages of a person, the newest first
# An answer that is still being written after this time never will be: the
# process that wrote it has ended.
LOST_SECONDS = 3600
WAIT_SECONDS = 3.0  # for the answer that a question follows
PORTION = 5000  # messages that are removed at once
BATCH = 200  # conversations
CLEAN_EVERY = 600
_NONCE = 12
_MARKS = {"review": str, "rating": bool, "reason": str, "example": bool}


class Invalid(ValueError):
    """What is asked for is not valid. The message is safe to show."""


class NotFound(LookupError):
    """This person has no such conversation."""


class NotAllowed(PermissionError):
    """The rules don't let people delete this."""


class OtherWorkspace(PermissionError):
    """The conversation belongs to another workspace than the request."""


# -----------------------------------------------------------------------------
# What is stored: sealed texts and hashed words
# -----------------------------------------------------------------------------
class _Seal:
    """Encrypts what one conversation holds. place is the number of the
    message, or "title": a text opens only where it was stored."""

    def __init__(self, data_key: bytes, conversation_id: str):
        key = file_store.derived(data_key, f"conversation {conversation_id}")
        self._aead = AESGCM(key)

    def seal(self, place: Any, value: Any) -> bytes:
        nonce = os.urandom(_NONCE)
        text = json.dumps(value, ensure_ascii=False).encode("utf-8", "replace")
        return nonce + self._aead.encrypt(nonce, text, str(place).encode())

    def open(self, place: Any, sealed: bytes) -> Any:
        nonce, text = bytes(sealed[:_NONCE]), bytes(sealed[_NONCE:])
        try:
            return json.loads(self._aead.decrypt(nonce, text, str(place).encode()))
        except (InvalidTag, ValueError):
            raise file_store.Damaged("a stored message is damaged") from None


async def _word_key(pool, principal_id: str) -> bytes:
    """The key of a person's words. It stays when files get a new key."""
    key = await files.current().index_key(pool)
    if key is None:
        raise files.Unavailable("there is no key for the conversations")
    return file_store.derived(key, f"conversation words {principal_id}")


def _hashed(key: bytes, word: str) -> int:
    found = hmac.digest(key, word.encode(), hashlib.sha256)
    return int.from_bytes(found[:8], "big", signed=True)


async def _stems(cur, text: str, dictionary: str = "") -> dict[str, Optional[list]]:
    """The words of a text with their stems; [] for one like "the"."""
    words = knowledge.words_of(text)[:WORDS]
    if not words:
        return {}
    await cur.execute(
        "SELECT w AS word, ts_lexize(%s::regdictionary, w) AS stems"
        " FROM unnest(%s::text[]) w",
        (dictionary or knowledge.dictionary_of(text), words),
    )
    return {r["word"]: r["stems"] for r in await cur.fetchall()}


async def _words(cur, key: bytes, text: str) -> list[int]:
    stems = await _stems(cur, text)
    return sorted(
        {_hashed(key, x) for w, s in stems.items() if s != [] for x in (w, *(s or ()))}
    )


# -----------------------------------------------------------------------------
# What a message says
# -----------------------------------------------------------------------------
def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n\n".join(
        p["text"]
        for p in content or ()
        if isinstance(p, dict) and isinstance(p.get("text"), str)
    )


def _written(said: dict) -> Any:
    """What the person wrote themselves, without the files."""
    content, names = said.get("content"), said.get("files") or ()
    if names and isinstance(content, list):
        return content[: len(content) - len(names)]
    return content


def _searched(role: str, said: dict) -> str:
    return "\n".join([text_of(_written(said)), *(said.get("files") or ())])


def _joined(messages: list[dict]) -> list[dict]:
    """A conversation as a model takes it: without answers that say nothing,
    and with two messages in a row from the same side as one, because many
    models refuse them."""
    out: list[dict] = []
    for m in messages:
        content = m["content"]
        if not content:
            continue
        if not out or out[-1]["role"] != m["role"]:
            out.append({"role": m["role"], "content": content})
            continue
        last = out[-1]["content"]
        if isinstance(last, str) and isinstance(content, str):
            out[-1]["content"] = f"{last}\n\n{content}"
        else:
            both = (
                [{"type": "text", "text": c}] if isinstance(c, str) else c
                for c in (last, content)
            )
            out[-1]["content"] = [p for parts in both for p in parts]
    return out


def answer_of(events: list[bytes]) -> dict:
    """What the events of a streamed answer say together."""
    content, thought, said = [], [], {}
    for data in events:
        try:
            piece = json.loads(data)
            choice = (piece.get("choices") or [{}])[0]
            delta = choice.get("delta") or choice.get("message") or {}
        except (ValueError, AttributeError, IndexError, TypeError):
            continue
        for value, into in (
            (delta.get("content"), content),
            (delta.get("reasoning_content") or delta.get("reasoning"), thought),
        ):
            if isinstance(value, str):
                into.append(value)
        if isinstance(piece.get("model"), str):
            said["model"] = piece["model"]
        if isinstance(choice.get("finish_reason"), str):
            said["finish_reason"] = choice["finish_reason"]
        usage = piece.get("usage")
        if isinstance(usage, dict) and isinstance(usage.get("completion_tokens"), int):
            said["tokens"] = usage["completion_tokens"]
    said["content"] = "".join(content)
    if thought:
        said["reasoning"] = "".join(thought)
    return said


# -----------------------------------------------------------------------------
# What a request asks for
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Asked:
    conversation_id: str
    parent: int = 0
    files: tuple = ()


def taken_from(body: dict) -> Optional[Asked]:
    """Which conversation a request belongs to, checked. It leaves the body.
    None: it names none."""
    more = body.get(FIELD)
    if not isinstance(more, dict) or "conversation" not in more:
        return None
    asked = more.pop("conversation")
    if not more:
        del body[FIELD]
    name = f"'{FIELD}.conversation'"
    if not isinstance(asked, dict) or set(asked) - {"id", "parent", "files"}:
        raise Invalid(f"{name} can have 'id', 'parent' and 'files' only")
    parent, names = asked.get("parent", 0), asked.get("files", [])
    if not isinstance(asked.get("id"), str):
        raise Invalid(f"{name} needs the 'id' of a conversation")
    if isinstance(parent, bool) or not isinstance(parent, int) or parent < 0:
        raise Invalid(f"{name}: 'parent' must be the number of a message")
    if not (
        isinstance(names, list)
        and len(names) <= MAX_FILES
        and all(isinstance(n, str) and 1 <= len(n) <= 255 for n in names)
    ):
        raise Invalid(f"{name}: 'files' must be a list of at most {MAX_FILES} names")
    return Asked(asked["id"], parent, tuple(names))


def _new_of(asked: Asked, messages: list[dict]) -> tuple[str, Optional[dict]]:
    """(the person's instructions, their question) of a request."""
    messages, instructions = list(messages), ""
    if messages and messages[0]["role"] in ("system", "developer"):
        instructions = text_of(messages.pop(0).get("content"))
    if not messages:
        if not asked.parent:
            raise Invalid("there is no question")
        return instructions, None
    if len(messages) > 1 or messages[0]["role"] != "user":
        raise Invalid(
            "with a conversation, 'messages' holds the new question only:"
            " NETTRADES has the ones before it"
        )
    content = messages[0].get("content")
    if not content:
        raise Invalid("there is no question")
    question: dict = {"content": content}
    if asked.files:
        if not isinstance(content, list) or len(content) < len(asked.files):
            raise Invalid("'files' names more parts than the question has")
        question["files"] = list(asked.files)
    return instructions, question


# -----------------------------------------------------------------------------
# A question and its answer
# -----------------------------------------------------------------------------
@dataclass
class Turn:
    """One question of a conversation, and the place where its answer goes."""

    pool: Any
    principal_id: str
    conversation_id: str
    question: int
    answer: int
    messages: list[dict]  # what the model is asked
    _seal: _Seal
    _word_key: bytes
    sources: Optional[list] = None
    memories: Optional[list] = None  # IDs of what the person had remembered
    assistant: Optional[dict] = None  # its ID, version and name
    project_id: Optional[str] = None  # the project that the conversation is in
    web: bool = False  # it may search the web, and has nothing of the inside
    searched: Optional[str] = None  # the words that were sent to the web
    kept: Optional[bool] = None
    _began: float = field(default_factory=lambda: asyncio.get_running_loop().time())

    def public(self) -> dict:
        about = {
            "id": self.conversation_id,
            "question": self.question,
            "answer": self.answer,
        }
        return about if self.kept is None else {**about, "kept": self.kept}

    async def keep(self, said: dict, state: str) -> bool:
        """Store the answer, once. False when it can't be stored, which the
        person is told; what they have read of it stays on their screen."""
        if self.kept is not None:
            return self.kept
        said["seconds"] = round(asyncio.get_running_loop().time() - self._began, 1)
        if self.sources is not None:
            # Where it is from, not what it says: a document that is deleted
            # doesn't live on in the conversations about it.
            said["sources"] = [
                {k: v for k, v in s.items() if k != "text"} for s in self.sources
            ]
        if self.searched is not None:
            said["searched"] = self.searched
        if self.memories is not None:
            said["memories"] = self.memories
        if self.assistant is not None:
            said["assistant"] = self.assistant
        for wait in (0.2, 1.0, None):
            try:
                async with _mine(self.pool, self.principal_id) as cur:
                    await cur.execute(
                        "UPDATE nettrades_message SET state = %s, sealed = %s,"
                        " words = %s WHERE principal_id = %s"
                        " AND conversation_id = %s AND number = %s"
                        " AND state = 'writing'",
                        (
                            state,
                            self._seal.seal(self.answer, said),
                            await _words(cur, self._word_key, said["content"]),
                            self.principal_id,
                            self.conversation_id,
                            self.answer,
                        ),
                    )
                self.kept = True
                return True
            except Exception as e:
                _logger.error("an answer was not stored: %s", type(e).__name__)
                if wait is None:
                    self.kept = False
                    return False
                await asyncio.sleep(wait)
        return False


@contextlib.asynccontextmanager
async def _mine(pool, principal_id: str):
    async with pool.connection() as conn, conn.transaction():
        async with tenancy.person_scope(conn, principal_id):
            async with conn.cursor(row_factory=dict_row) as cur:
                yield cur


async def _row(cur, principal_id: str, conversation_id: str, lock: str = "") -> dict:
    await cur.execute(
        "SELECT * FROM nettrades_conversation WHERE principal_id = %s"
        f" AND conversation_id = %s AND deleted_at IS NULL{lock}",
        (principal_id, conversation_id),
    )
    row = await cur.fetchone()
    if row is None:
        raise NotFound("no such conversation")
    return row


async def _known(pool, principal_id: str, conversation_id: str) -> tuple[dict, _Seal]:
    """A person's conversation, when they are still in its workspace, and
    what opens it."""
    async with _mine(pool, principal_id) as cur:
        row = await _row(cur, principal_id, conversation_id)
    if row["workspace_id"] not in await files.workspaces_of(pool, principal_id):
        raise NotFound("no such conversation")
    key = await files.current().key(pool, row["key_id"])
    return row, _Seal(key, conversation_id)


_SKELETON = (
    "SELECT number, parent, role, state,"
    " state = 'writing' AND created_at < now() - make_interval(secs => %s) AS lost"
    " FROM nettrades_message WHERE principal_id = %s AND conversation_id = %s"
    " ORDER BY number"
)


async def _skeleton(cur, principal_id: str, conversation_id: str) -> dict[int, dict]:
    """How the messages hang together, without what they say."""
    await cur.execute(_SKELETON, (LOST_SECONDS, principal_id, conversation_id))
    return {m["number"]: m for m in await cur.fetchall()}


def _path(messages: dict[int, dict], number: int) -> list[int]:
    """The numbers from the first message to this one."""
    path = []
    while number:
        path.append(number)
        number = messages[number]["parent"]
    return path[::-1]


async def _said(cur, principal_id: str, conversation_id: str, numbers: list[int]):
    await cur.execute(
        "SELECT number, sealed, marks, created_at FROM nettrades_message"
        " WHERE principal_id = %s AND conversation_id = %s AND number = ANY(%s)",
        (principal_id, conversation_id, numbers),
    )
    return {m["number"]: m for m in await cur.fetchall()}


async def begin(
    pool,
    principal_id: str,
    workspace_id: str,
    asked: Asked,
    messages: list[dict],
    *,
    agents: bool = False,
) -> Turn:
    """Store a question and make room for its answer. The Turn has the whole
    conversation for the model."""
    instructions, question = _new_of(asked, messages)
    row, seal = await _known(pool, principal_id, asked.conversation_id)
    if row["workspace_id"] != workspace_id:
        raise OtherWorkspace("this conversation belongs to another workspace")
    if row["web"] and (
        agents or (question is not None and not isinstance(question["content"], str))
    ):
        raise Invalid(web_search.APART)
    word_key = await _word_key(pool, principal_id)
    until = asyncio.get_running_loop().time() + WAIT_SECONDS
    while True:
        turn = await _begin(
            pool, row, seal, word_key, asked.parent, instructions, question, agents,
            wait=asyncio.get_running_loop().time() < until,
        )  # fmt: skip
        if turn is not None:
            return turn
        await asyncio.sleep(0.1)


async def _begin(
    pool, row, seal, word_key, parent, instructions, question, agents, *, wait
) -> Optional[Turn]:
    """None: the answer before it is just being stored, for a short time."""
    principal_id, conversation_id = row["principal_id"], row["conversation_id"]
    async with _mine(pool, principal_id) as cur:
        now = await _row(cur, principal_id, conversation_id, " FOR UPDATE")
        known = await _skeleton(cur, principal_id, conversation_id)
        if parent and parent not in known:
            raise Invalid(f"the conversation has no message {parent}")
        if question is None and known[parent]["role"] != "user":
            raise Invalid("only a question can be answered again")
        if wait and parent and known[parent]["state"] == "writing":
            if not known[parent]["lost"]:
                return None
        path = _path(known, parent)
        stored = await _said(cur, principal_id, conversation_id, path)

        number, title = now["last_number"], None
        insert = (
            "INSERT INTO nettrades_message (principal_id, conversation_id, number,"
            " parent, role, state, sealed, words)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
        )
        asks = parent
        if question is not None:
            number += 1
            asks = number
            said = question | ({"instructions": instructions} if instructions else {})
            await cur.execute(
                insert,
                (
                    principal_id, conversation_id, number, parent, "user", "complete",
                    seal.seal(number, said),
                    await _words(cur, word_key, _searched("user", said)),
                ),
            )  # fmt: skip
            if now["last_number"] == 0 and seal.open("title", now["title"]) == NEW:
                title = seal.seal("title", _title_of(said))
        number += 1
        await cur.execute(
            insert,
            (principal_id, conversation_id, number, asks, "assistant", "writing",
             None, []),
        )  # fmt: skip
        await cur.execute(
            "UPDATE nettrades_conversation SET last_number = %s, shown = %s,"
            " changed_at = now(), agents = agents OR %s, title = coalesce(%s, title)"
            " WHERE principal_id = %s AND conversation_id = %s",
            (number, number, agents, title, principal_id, conversation_id),
        )
    before = [
        {
            "role": known[n]["role"],
            "content": seal.open(n, stored[n]["sealed"])["content"],
        }
        for n in path
        if stored[n]["sealed"] is not None
    ]
    if question is not None:
        before.append({"role": "user", "content": question["content"]})
    first = [{"role": "system", "content": instructions}] if instructions else []
    return Turn(
        pool=pool,
        principal_id=principal_id,
        conversation_id=conversation_id,
        question=asks,
        answer=number,
        messages=first + _joined(before),
        project_id=now["project_id"],
        web=now["web"],
        _seal=seal,
        _word_key=word_key,
    )


def _title_of(said: dict) -> str:
    """The beginning of the first question, or the name of the first file."""
    text = " ".join(text_of(_written(said)).split())
    if not text:
        text = (said.get("files") or [NEW])[0]
    return text if len(text) <= 60 else text[:59].rstrip() + "…"


# -----------------------------------------------------------------------------
# The list and one conversation
# -----------------------------------------------------------------------------
def _checked_title(title: str) -> str:
    title = " ".join(title.split())
    if not 1 <= len(title) <= MAX_TITLE:
        raise Invalid(f"the title must have 1 to {MAX_TITLE} characters")
    return title


async def _record(cur, action: str, target: str, detail: dict, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_conversation_change (action, target, detail,"
        " changed_by) VALUES (%s, %s, %s, %s)",
        (action, target, Jsonb(detail), by),
    )


async def _insert(cur, row: dict) -> None:
    await cur.execute(
        "INSERT INTO nettrades_conversation (conversation_id, principal_id,"
        " workspace_id, key_id, title, last_number, shown, created_at, changed_at,"
        " project_id, web)"
        " VALUES (%(conversation_id)s, %(principal_id)s, %(workspace_id)s,"
        " %(key_id)s, %(title)s, %(last)s, %(last)s,"
        " coalesce(%(created_at)s, now()), coalesce(%(changed_at)s, now()),"
        " %(project_id)s, %(web)s)",
        {"project_id": None, "web": False} | row,
    )


def _shown(row: dict, title: str) -> dict:
    keys = (
        "conversation_id",
        "workspace_id",
        "project_id",
        "web",
        "agents",
        "created_at",
        "changed_at",
    )
    return {"title": title} | {k: row[k] for k in keys}


async def create(
    pool,
    principal_id: str,
    workspace_id: str,
    title: str = NEW,
    project_id: Optional[str] = None,
    web: bool = False,
) -> dict:
    """An empty conversation. It gets its title from the first question.
    project_id: a project that the person is a member of, which the caller has
    checked. Each question in it looks again (projects.of).
    web: one that may search the web (web_search.py). It stays one."""
    if web and project_id is not None:
        raise Invalid(web_search.APART)
    title = _checked_title(title)
    conversation_id = tenancy.new_id("cnv")
    key_id, key = await files.current().key_in_use(pool)
    seal = _Seal(key, conversation_id)
    async with _mine(pool, principal_id) as cur:
        await _insert(
            cur,
            {
                "conversation_id": conversation_id,
                "principal_id": principal_id,
                "workspace_id": workspace_id,
                "key_id": key_id,
                "title": seal.seal("title", title),
                "last": 0,
                "created_at": None,
                "changed_at": None,
                "project_id": project_id,
                "web": web,
            },
        )
        row = await _row(cur, principal_id, conversation_id)
    return _shown(row, title)


def _cursor(row: dict) -> str:
    place = f"{row['changed_at'].isoformat()} {row['conversation_id']}"
    return base64.urlsafe_b64encode(place.encode()).decode().rstrip("=")


def _place(cursor: str) -> tuple[dt.datetime, str]:
    try:
        text = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, conversation_id = text.split(" ")
        moment = dt.datetime.fromisoformat(at)
        if moment.tzinfo is None or "\0" in conversation_id:
            raise ValueError
        return moment, conversation_id
    except ValueError:
        raise Invalid("before is not from an answer of this list") from None


async def _seals(pool, rows: list[dict]) -> dict[str, _Seal]:
    keys = {i: await files.current().key(pool, i) for i in {r["key_id"] for r in rows}}
    return {
        r["conversation_id"]: _Seal(keys[r["key_id"]], r["conversation_id"])
        for r in rows
    }


async def page(
    pool,
    principal_id: str,
    *,
    limit: int = 50,
    before: Optional[str] = None,
    project_id: Optional[str] = None,
) -> tuple[list[dict], Optional[str]]:
    """(conversations, next) of a person in all their workspaces, or only those
    in one project, the last one first. Those without a message are left out."""
    place = _place(before) if before else None
    mine = await files.workspaces_of(pool, principal_id)
    async with _mine(pool, principal_id) as cur:
        await cur.execute(
            "SELECT conversation_id, workspace_id, project_id, web, key_id, title,"
            " agents, created_at, changed_at"
            " FROM nettrades_conversation WHERE principal_id = %s"
            " AND deleted_at IS NULL AND last_number > 0 AND workspace_id = ANY(%s)"
            + (" AND project_id = %s" if project_id else "")
            + (" AND (changed_at, conversation_id) < (%s, %s)" if place else "")
            + " ORDER BY changed_at DESC, conversation_id DESC LIMIT %s",
            [
                principal_id,
                mine,
                *([project_id] if project_id else ()),
                *(place or ()),
                limit + 1,
            ],
            prepare=False,
        )
        found = await cur.fetchall()
    rows = found[:limit]
    seals = await _seals(pool, rows)
    return (
        [
            _shown(r, seals[r["conversation_id"]].open("title", r["title"]))
            for r in rows
        ],
        _cursor(rows[-1]) if len(found) > limit else None,
    )


def _state(m: dict) -> str:
    return "failed" if m["lost"] else m["state"]


def _for_the_screen(m: dict, stored: dict, seal: _Seal, *, whole: bool = False) -> dict:
    number = m["number"]
    said = {} if stored["sealed"] is None else seal.open(number, stored["sealed"])
    if not whole:
        said["content"] = text_of(_written(said))
        said.pop("instructions", None)
    return {
        **{k: m[k] for k in ("number", "parent", "role")},
        "state": _state(m),
        "created_at": stored["created_at"],
        **said,
        **stored["marks"],
    }


async def get(
    pool,
    principal_id: str,
    conversation_id: str,
    *,
    limit: int = MAX_MESSAGES,
    before: Optional[int] = None,
) -> dict:
    """A conversation as the person sees it: the last messages, or those
    before a message. versions are the numbers of all messages that stand in
    the same place; earlier says whether there are more before the first."""
    row, seal = await _known(pool, principal_id, conversation_id)
    async with _mine(pool, principal_id) as cur:
        known = await _skeleton(cur, principal_id, conversation_id)
        path = _path(known, row["shown"])
        if before is not None:
            path = path[: path.index(before)] if before in path else []
        numbers = path[-limit:]
        stored = await _said(cur, principal_id, conversation_id, numbers)
    beside: dict[int, list[int]] = {}
    for m in known.values():
        beside.setdefault(m["parent"], []).append(m["number"])
    return _shown(row, seal.open("title", row["title"])) | {
        "messages": [
            _for_the_screen(known[n], stored[n], seal)
            | {"versions": beside[known[n]["parent"]]}
            for n in numbers
        ],
        "earlier": len(path) > len(numbers),
    }


async def message(pool, principal_id: str, conversation_id: str, number: int) -> dict:
    """One message with all it holds, also the files."""
    _, seal = await _known(pool, principal_id, conversation_id)
    async with _mine(pool, principal_id) as cur:
        known = await _skeleton(cur, principal_id, conversation_id)
        stored = await _said(cur, principal_id, conversation_id, [number])
    if number not in stored:
        raise NotFound("no such message")
    return _for_the_screen(known[number], stored[number], seal, whole=True)


async def pair(pool, principal_id: str, conversation_id: str, number: int) -> dict:
    """An answer and the question before it, as the person sees them, for a
    rating that allows others to read them (ratings.py). Instructions and
    what was in files are not part of it, only how many files there were."""
    row, seal = await _known(pool, principal_id, conversation_id)
    async with _mine(pool, principal_id) as cur:
        await cur.execute(
            "SELECT a.sealed AS answer, q.sealed AS question, q.number, q.parent"
            " FROM nettrades_message a JOIN nettrades_message q"
            " ON q.principal_id = a.principal_id"
            " AND q.conversation_id = a.conversation_id AND q.number = a.parent"
            " WHERE a.principal_id = %s AND a.conversation_id = %s"
            " AND a.number = %s AND a.role = 'assistant' AND q.role = 'user'"
            " AND a.sealed IS NOT NULL AND q.sealed IS NOT NULL",
            (principal_id, conversation_id, number),
        )
        found = await cur.fetchone()
    if found is None:
        raise NotFound("no such answer")
    answer = seal.open(number, found["answer"])
    question = seal.open(found["number"], found["question"])
    return {
        "workspace_id": row["workspace_id"],
        "request": answer.get("request"),
        "question": text_of(_written(question)),
        "answer": text_of(_written(answer)),
        "files": len(question.get("files") or ()),
        "follows": found["parent"] > 0,
    }


async def change(
    pool,
    principal_id: str,
    conversation_id: str,
    *,
    title: Optional[str] = None,
    show: Optional[int] = None,
) -> None:
    """Rename it, or show another version of a message with what follows it."""
    _, seal = await _known(pool, principal_id, conversation_id)
    sealed = None if title is None else seal.seal("title", _checked_title(title))
    async with _mine(pool, principal_id) as cur:
        await _row(cur, principal_id, conversation_id, " FOR UPDATE")
        if show is not None:
            known = await _skeleton(cur, principal_id, conversation_id)
            if show not in known:
                raise Invalid(f"the conversation has no message {show}")
            last = {m["parent"]: m["number"] for m in known.values()}
            while show in last:
                show = last[show]
        await cur.execute(
            "UPDATE nettrades_conversation SET title = coalesce(%s, title),"
            " shown = coalesce(%s, shown)"
            " WHERE principal_id = %s AND conversation_id = %s",
            (sealed, show, principal_id, conversation_id),
        )


async def workspace_of(pool, principal_id: str, conversation_id: str) -> str:
    """The workspace of a person's conversation."""
    row, _ = await _known(pool, principal_id, conversation_id)
    return row["workspace_id"]


async def put_into_project(
    pool, principal_id: str, conversation_id: str, project_id: Optional[str]
) -> None:
    """From its next question on it is in this project, which the caller has
    checked, or in none."""
    async with _mine(pool, principal_id) as cur:
        row = await _row(cur, principal_id, conversation_id, " FOR UPDATE")
        if row["web"] and project_id is not None:
            raise Invalid(web_search.APART)
        await cur.execute(
            "UPDATE nettrades_conversation SET project_id = %s"
            " WHERE principal_id = %s AND conversation_id = %s",
            (project_id, principal_id, conversation_id),
        )


async def mark(
    pool, principal_id: str, conversation_id: str, number: int, marks: dict
) -> None:
    """What the person noted about a message: the question to an expert that
    it became, whether it helped, and whether administrators may read it.
    None takes a mark away."""
    if set(marks) - set(_MARKS) or not all(
        v is None or (isinstance(v, _MARKS[k]) and (v is True or v is False or len(v) <= 60))
        for k, v in marks.items()
    ):  # fmt: skip
        raise Invalid(f"a message can have {', '.join(_MARKS)} only")
    await _known(pool, principal_id, conversation_id)
    async with _mine(pool, principal_id) as cur:
        await cur.execute(
            "UPDATE nettrades_message SET marks = jsonb_strip_nulls(marks || %s)"
            " WHERE principal_id = %s AND conversation_id = %s AND number = %s",
            (Jsonb(marks), principal_id, conversation_id, number),
        )
        if not cur.rowcount:
            raise NotFound("no such message")


# -----------------------------------------------------------------------------
# Finding something again
# -----------------------------------------------------------------------------
async def search(pool, principal_id: str, text: str, *, limit: int = 20) -> list[dict]:
    """The conversations with a message that has all the words, the newest
    first, each with the place where the words are."""
    key = await _word_key(pool, principal_id)
    mine = await files.workspaces_of(pool, principal_id)
    async with _mine(pool, principal_id) as cur:
        # Each word with its stems. One like "the" is only looked for when it
        # says something in another language that the question can be in.
        alike: dict[str, set[str]] = {}
        for dictionary in knowledge.dictionaries_for(text):
            for word, stems in (await _stems(cur, text[:1000], dictionary)).items():
                if stems != []:
                    alike.setdefault(word, {word}).update(stems or ())
        words = list(alike)[:20]
        wanted = [[_hashed(key, x) for x in alike[w]] for w in words]
        if not wanted:
            return []
        await cur.execute(
            "WITH newest AS (SELECT conversation_id, number, words"
            " FROM nettrades_message WHERE principal_id = %s"
            " ORDER BY conversation_id DESC, number DESC LIMIT %s),"
            " found AS (SELECT DISTINCT ON (conversation_id) conversation_id, number"
            " FROM newest WHERE "
            + " AND ".join(["words && %s::bigint[]"] * len(wanted))
            + " ORDER BY conversation_id DESC, number DESC)"
            " SELECT c.*, m.number, m.role, m.sealed FROM found f"
            " JOIN nettrades_conversation c ON c.principal_id = %s"
            " AND c.conversation_id = f.conversation_id"
            " JOIN nettrades_message m ON m.principal_id = c.principal_id"
            " AND m.conversation_id = c.conversation_id AND m.number = f.number"
            " WHERE c.deleted_at IS NULL AND c.workspace_id = ANY(%s)"
            " ORDER BY c.changed_at DESC LIMIT %s",
            [principal_id, SEARCHED, *wanted, principal_id, mine, limit],
            prepare=False,
        )
        rows = await cur.fetchall()
    seals = await _seals(pool, rows)
    out = []
    for r in rows:
        seal = seals[r["conversation_id"]]
        said = _searched(r["role"], seal.open(r["number"], r["sealed"]))
        about = {"number": r["number"], "excerpt": _excerpt(said, words)}
        out.append(_shown(r, seal.open("title", r["title"])) | about)
    return out


def _excerpt(text: str, words: list[str]) -> str:
    """About 160 characters around the first of the words."""
    text = " ".join(text.split())
    lower = text.lower()
    places = [p for w in words if (p := lower.find(w[: max(3, len(w) - 3)])) >= 0]
    begin = max(0, min(places, default=0) - 60)
    part = text[begin : begin + 160]
    return ("…" if begin else "") + part + ("…" if begin + 160 < len(text) else "")


# -----------------------------------------------------------------------------
# Upload and download
# -----------------------------------------------------------------------------
def _checked_upload(body: Any) -> dict:
    """A conversation that a browser kept before there was a place here."""
    if not isinstance(body, dict) or set(body) - {"title", "created_at", "messages"}:
        raise Invalid("a conversation has 'title', 'created_at' and 'messages' only")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= MAX_UPLOAD:
        raise Invalid(f"'messages' must be a list of 1 to {MAX_UPLOAD} messages")
    out = []
    for i, m in enumerate(messages):
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise Invalid(f"messages[{i}] must have the role user or assistant")
        said: dict = {"content": m.get("content")}
        if not isinstance(said["content"], str):
            raise Invalid(f"messages[{i}].content must be text")
        for name in ("model", "reasoning"):
            if m.get(name) is not None:
                if not isinstance(m[name], str):
                    raise Invalid(f"messages[{i}].{name} must be text")
                said[name] = m[name]
        out.append((m["role"], said))
    try:
        created = dt.datetime.fromisoformat(body.get("created_at") or "")
        if created.tzinfo is None:
            raise ValueError
    except (ValueError, TypeError):
        raise Invalid("'created_at' must be a time with its zone") from None
    title = body.get("title")
    if not isinstance(title, str):
        raise Invalid("'title' must be text")
    title = _checked_title(title[:MAX_TITLE])
    return {"title": title, "created_at": created, "messages": out}


async def upload(pool, principal_id: str, workspace_id: str, body: Any) -> dict:
    """Store a conversation that was kept elsewhere until now. It says that it
    was uploaded, because nobody here saw it take place."""
    given = _checked_upload(body)
    conversation_id = tenancy.new_id("cnv")
    key_id, key = await files.current().key_in_use(pool)
    seal = _Seal(key, conversation_id)
    word_key = await _word_key(pool, principal_id)
    created = min(given["created_at"], dt.datetime.now(dt.timezone.utc))
    async with _mine(pool, principal_id) as cur:
        row = {
            "conversation_id": conversation_id,
            "principal_id": principal_id,
            "workspace_id": workspace_id,
            "key_id": key_id,
            "title": seal.seal("title", given["title"]),
            "last": len(given["messages"]),
            "created_at": created,
            "changed_at": created,
        }
        await _insert(cur, row)
        values = []
        for number, (role, said) in enumerate(given["messages"], 1):
            said["uploaded"] = True
            words = await _words(cur, word_key, _searched(role, said))
            values.append(
                (principal_id, conversation_id, number, number - 1, role,
                 seal.seal(number, said), words, created)
            )  # fmt: skip
        await cur.executemany(
            "INSERT INTO nettrades_message (principal_id, conversation_id, number,"
            " parent, role, state, sealed, words, created_at)"
            " VALUES (%s, %s, %s, %s, %s, 'complete', %s, %s, %s)",
            values,
        )
        detail = {"messages": len(values)}
        await _record(cur, "upload", conversation_id, detail, principal_id)
        row = await _row(cur, principal_id, conversation_id)
    return _shown(row, given["title"])


async def download(
    pool, principal_id: str, conversation_id: Optional[str] = None
) -> AsyncIterator[bytes]:
    """All that is stored of a person's conversations, or of one: a line of
    JSON for each, with every message and every version."""
    if conversation_id:
        wanted = [(await _known(pool, principal_id, conversation_id))[0]]
        following = None
    else:
        wanted, following = await page(pool, principal_id, limit=MAX_LIST)
    async with _mine(pool, principal_id) as cur:
        target = conversation_id or principal_id
        what = {"conversations": "one" if conversation_id else "all"}
        await _record(cur, "download", target, what, principal_id)

    async def lines(rows, cursor):
        while True:
            for row in rows:
                yield await _line(pool, principal_id, row["conversation_id"])
            if not cursor:
                return
            rows, cursor = await page(pool, principal_id, limit=MAX_LIST, before=cursor)

    return lines(wanted, following)


async def _line(pool, principal_id: str, conversation_id: str) -> bytes:
    try:
        row, seal = await _known(pool, principal_id, conversation_id)
    except NotFound:  # deleted meanwhile
        return b""
    async with _mine(pool, principal_id) as cur:
        known = await _skeleton(cur, principal_id, conversation_id)
        stored = await _said(cur, principal_id, conversation_id, list(known))
    whole = _shown(row, seal.open("title", row["title"])) | {
        "messages": [
            _for_the_screen(m, stored[n], seal, whole=True) for n, m in known.items()
        ]
    }
    return json.dumps(whole, ensure_ascii=False, default=str).encode() + b"\n"


# -----------------------------------------------------------------------------
# Deleting
# -----------------------------------------------------------------------------
async def rules_for(pool, principal_id: str) -> list[dict]:
    """What a person is told about how long their conversations are kept, for
    each of their workspaces."""
    mine = await files.workspaces_of(pool, principal_id)
    rules = await conversation_rules.current(pool)
    return [
        {"workspace_id": w}
        | {kind: rules.for_people(w, kind) for kind in conversation_rules.KINDS}
        for w in mine
    ]


async def delete(pool, principal_id: str, conversation_id: Optional[str] = None) -> int:
    """Delete one conversation, or all of a person's that they may delete.
    They don't see them from now on; clean() removes them when the rules let
    it. Returns how many."""
    told = await rules_for(pool, principal_id)
    mine = {r["workspace_id"] for r in told}
    may = {
        (r["workspace_id"], kind == "agents")
        for r in told
        for kind in conversation_rules.KINDS
        if r[kind]["people_delete"] != "no"
    }
    async with _mine(pool, principal_id) as cur:
        if conversation_id:
            row = await _row(cur, principal_id, conversation_id, " FOR UPDATE")
            if row["workspace_id"] not in mine:
                raise NotFound("no such conversation")
            if (row["workspace_id"], row["agents"]) not in may:
                raise NotAllowed("your organisation keeps these conversations")
        await cur.execute(
            "UPDATE nettrades_conversation SET deleted_at = now()"
            " WHERE principal_id = %s AND deleted_at IS NULL"
            " AND (workspace_id, agents) IN"
            " (SELECT * FROM unnest(%s::text[], %s::bool[]))"
            + (" AND conversation_id = %s" if conversation_id else ""),
            [
                principal_id,
                [w for w, _ in may],
                [a for _, a in may],
                *([conversation_id] if conversation_id else []),
            ],
            prepare=False,
        )
        count = cur.rowcount
        if count:
            target = conversation_id or principal_id
            detail = {"conversations": count}
            if not conversation_id:
                # So that a restored backup deletes the same ones again.
                detail["places"] = sorted(may)
            await _record(cur, "delete", target, detail, principal_id)
    if count:
        await jobs.run_now(pool, "conversations.clean")  # one that waits is enough
    return count


@jobs.job(
    "conversations.clean",
    "Removes the conversations that people deleted, as the rules allow",
    every=CLEAN_EVERY,
    timeout=3600,
)
async def _clean(work: jobs.Work) -> None:
    await clean(work.pool)


@jobs.job(
    "conversations.expire",
    "Removes the conversations that are older than the rules allow",
    every=24 * 3600,
    timeout=6 * 3600,
    quiet=True,
)
async def _expire(work: jobs.Work) -> None:
    await expire(work.pool)


async def clean(pool) -> int:
    """Remove what people deleted. Returns how many conversations are gone."""
    return await _remove(pool, hidden=True)


async def expire(pool) -> int:
    """Remove what is older than the rules keep it."""
    return await _remove(pool, hidden=False)


async def _remove(pool, *, hidden: bool) -> int:
    """One workspace and one kind after the other, so a workspace whose
    conversations are kept is never searched for old ones."""
    rules = await conversation_rules.current(pool)
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT workspace_id FROM nettrades_workspace w WHERE EXISTS (SELECT 1"
            " FROM nettrades_conversation c WHERE c.workspace_id = w.workspace_id"
            f" AND c.deleted_at IS {'NOT NULL' if hidden else 'NULL'})"
            " ORDER BY workspace_id"
        )
        places = [
            (w, k) for (w,) in await cur.fetchall() for k in conversation_rules.KINDS
        ]
    gone = 0
    for workspace_id, kind in places:
        if rules.days(workspace_id, kind, hidden) is not None:
            gone += await _remove_in(pool, workspace_id, kind, hidden)
    return gone


async def erase(pool, principal_id: str) -> int:
    """Remove a person's conversations, for a request to delete their data.
    Only what has to be kept for a time, and holds, count then."""
    async with _mine(pool, principal_id) as cur:
        await cur.execute(
            "SELECT DISTINCT workspace_id, agents FROM nettrades_conversation"
            " WHERE principal_id = %s",
            (principal_id,),
        )
        places = [(r["workspace_id"], r["agents"]) for r in await cur.fetchall()]
    return sum(
        [
            await _remove_in(
                pool, w, "agents" if agents else "models", True, principal_id
            )
            for w, agents in places
        ]
    )


async def _remove_in(
    pool, workspace_id: str, kind: str, hidden: bool, erased: Optional[str] = None
) -> int:
    """In short transactions. Each reads the rules and the holds anew, so one
    that changes meanwhile counts for what isn't removed yet. Several can run
    at a time. erased: only this person's, whether they deleted them or not."""
    which = f"c.deleted_at IS {'NOT NULL' if hidden else 'NULL'}"
    if erased:
        which = "c.principal_id = %s"
    gone = 0
    after = (dt.datetime(1, 1, 2, tzinfo=dt.timezone.utc), "", "")
    try:
        while True:
            async with pool.connection() as conn, conn.transaction():
                cur = conn.cursor()
                await conversation_rules.lock_shared(cur)
                rules = await conversation_rules.load(cur)
                days = (
                    rules.keep(workspace_id, kind)
                    if erased
                    else rules.days(workspace_id, kind, hidden)
                )
                if days is None:
                    return gone
                await cur.execute(
                    "SELECT c.changed_at, c.principal_id, c.conversation_id,"
                    " c.last_number FROM nettrades_conversation c"
                    " WHERE c.workspace_id = %s AND c.agents = %s"
                    f" AND {which}"
                    " AND c.changed_at <= now() - make_interval(days => %s)"
                    " AND c.changed_at >= %s"
                    " AND (c.changed_at, c.principal_id, c.conversation_id)"
                    " > (%s, %s, %s)"
                    f" AND NOT {conversation_rules.HELD}"
                    " ORDER BY c.changed_at, c.principal_id, c.conversation_id"
                    " LIMIT %s FOR UPDATE OF c SKIP LOCKED",
                    (
                        workspace_id,
                        kind == "agents",
                        *([erased] if erased else []),
                        days,
                        after[0],
                        *after,
                        BATCH,
                    ),
                    prepare=False,
                )
                found = await cur.fetchall()
                rows, messages = [], 0
                for row in found:
                    if rows and messages + row[3] > PORTION:
                        break
                    rows.append(row)
                    messages += row[3]
                if not rows:
                    return gone
                ids = [r[1] for r in rows], [r[2] for r in rows]
                for table in ("nettrades_message", "nettrades_conversation"):
                    await cur.execute(
                        f"DELETE FROM {table} t USING unnest(%s::text[], %s::text[])"
                        " AS g(principal_id, conversation_id)"
                        " WHERE t.principal_id = g.principal_id"
                        " AND t.conversation_id = g.conversation_id",
                        ids,
                        prepare=False,
                    )
            gone += len(rows)
            after = rows[-1][:3]
    finally:
        # What people deleted themselves is in the record since then.
        if gone and not hidden:
            detail = {"conversations": gone, "kind": kind}
            async with pool.connection() as conn:
                await _record(conn, "expire", workspace_id, detail, "system")
