# =============================================================================
# FILE: src/core/reviews.py
# PURPOSE:
#   Ask an expert in the organisation (#238; ADR-039, stage A), on the tables
#   of migration 0027.
#
#       item = await reviews.ask(pool, "prn_...", workspace_id, field_id=...,
#                                question="...", ai_answer="...")
#       await reviews.answer(pool, "prn_...", item["item_id"], "correct", "...")
#
#   An administrator makes the subjects and says who answers for each. A
#   person asks about a subject. The answer comes from a colleague.
#
#   WHO IS ASKED. Of the reviewers of the subject who are not away and have
#   room, the one with the most room, and a little rather one whose answers
#   helped (ratings.py); among equals, who was asked longest ago.
#   Never who asked, and nobody twice for one item. They have
#   reviews.answer_minutes. Then, or when they pass it on, the next one is
#   asked. An item that nobody has is in the list of every reviewer of its
#   subject, and the first to take it has it. When nobody is left to ask, the
#   administrators are told once.
#
#   ON ANY REPLICA. An item is routed at once in the transaction that made or
#   freed it, and the job reviews.route does the rest. Each change locks the
#   item's row first, so an item has one holder, and what comes too late is
#   refused with the reason.
#
#   WHO SEES AN ITEM. Who asked; who is asked now or has answered; and, while
#   it waits, the reviewers of its subject. For everybody else it isn't there.
#   Administrators of the organisation see how many wait, not what they say.
#
#   WHO FINDS AN ANSWER LATER. The members of the item's workspace, with its
#   question and the expert's name (knowledge.py), if who asked wants that and
#   nobody objects. Never one with sensitive personal data. _publish() decides
#   it, in the transaction of every change that matters for it.
#
#   Records and notifications never have what a person or the AI wrote.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import logging
from contextlib import asynccontextmanager
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import conversation_rules
import jobs
import knowledge
import notifications
import ratings
import settings
import tenancy
from placement import normalise_data_class

_logger = logging.getLogger(__name__)

ROUTE_EVERY = 30
PORTION = 200
AGAIN_SECONDS = 300  # when everybody who could be asked is away or full
MAX_LIST = 200
MAX_OPEN = 50  # questions of one person that have no answer yet
VERDICTS = ("approve", "correct", "answer")
LIMITS = {"question": 50_000, "ai_answer": 100_000, "note": 5_000, "answer": 100_000}
LINK = "/experts"

# The columns by which a hold covers a question, as it does a conversation.
AS_HELD = (
    "asked_by AS principal_id, created_at,"
    " coalesce(answered_at, created_at) AS changed_at"
)

_COLUMNS = (
    "i.item_id, i.workspace_id, i.field_id, f.name AS field, i.asked_by, i.state,"
    " i.conversation, i.question, i.ai_answer, i.model, i.note, i.data_class,"
    " i.special_category, i.training_consent, i.objected_at,"
    " i.expert_objected_at, i.share, i.assigned_to,"
    " i.due_at, i.verdict, i.answer, i.answered_by, i.answered_at, i.created_at"
)
_FROM = (
    " FROM nettrades_review_item i"
    " JOIN nettrades_review_field f ON f.field_id = i.field_id"
)


class ReviewError(Exception):
    """Base class; the message is safe to show."""


class Invalid(ReviewError):
    """A value is not valid (422)."""


class NotFound(ReviewError):
    """No such thing for this person (404)."""


class NotNow(ReviewError):
    """The item is not in the state for this (409)."""


def _text(value: Any, what: str, *, needed: bool = False) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{what} must be text")
    # PostgreSQL can't store it, and nobody types it.
    value = value.replace("\x00", "").strip()
    if needed and not value:
        raise Invalid(f"{what} must not be empty")
    if len(value) > LIMITS.get(what, 300):
        raise Invalid(f"{what} is longer than {LIMITS.get(what, 300)} characters")
    return value


def _id(value: Any, prefix: str) -> str:
    try:
        return tenancy._check_id(value, prefix, "the ID")
    except tenancy.Invalid:
        raise NotFound("no such entry") from None


async def _record(cur, action: str, target: str, detail: dict, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_review_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, target, Jsonb(detail), by),
    )


@asynccontextmanager
async def _change(pool):
    """A transaction with a cursor that gives dicts."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            yield cur


# -----------------------------------------------------------------------------
# Subjects and reviewers
# -----------------------------------------------------------------------------
async def fields(pool, *, with_counts: bool = False) -> list[dict]:
    """The subjects that people can ask about. with_counts: also how many
    people answer for each, and how many items wait or are being answered."""
    counts = (
        ", (SELECT count(*) FROM nettrades_field_reviewer r"
        " WHERE r.field_id = f.field_id) AS reviewers,"
        " (SELECT count(*) FROM nettrades_review_item i"
        " WHERE i.field_id = f.field_id AND i.state = 'waiting') AS waiting"
        if with_counts
        else ""
    )
    async with _change(pool) as cur:
        await cur.execute(
            f"SELECT f.field_id, f.name, f.about{counts} FROM nettrades_review_field f"
            " WHERE f.retired_at IS NULL ORDER BY lower(f.name)"
        )
        return await cur.fetchall()


def _field_values(name: Any, about: Any) -> tuple[str, str]:
    name, about = _text(name, "name", needed=True), _text(about, "about")
    if len(name) > 100:
        raise Invalid("name is longer than 100 characters")
    return name, about


_SAME_NAME = "there is a subject with this name already"


async def add_field(pool, name: str, about: str = "", *, by: str) -> dict:
    name, about = _field_values(name, about)
    field_id = tenancy.new_id("fld")
    try:
        async with _change(pool) as cur:
            await cur.execute(
                "INSERT INTO nettrades_review_field (field_id, name, about, created_by)"
                " VALUES (%s, %s, %s, %s)",
                (field_id, name, about, by),
            )
            await _record(cur, "add_field", field_id, {"name": name}, by)
    except psycopg.errors.UniqueViolation:
        raise NotNow(_SAME_NAME) from None
    return {"field_id": field_id, "name": name, "about": about}


async def change_field(pool, field_id: str, name: str, about: str, *, by: str) -> None:
    field_id, (name, about) = _id(field_id, "fld"), _field_values(name, about)
    try:
        async with _change(pool) as cur:
            await cur.execute(
                "UPDATE nettrades_review_field SET name = %s, about = %s"
                " WHERE field_id = %s AND retired_at IS NULL",
                (name, about, field_id),
            )
            if not cur.rowcount:
                raise NotFound("no such subject")
            await _record(cur, "change_field", field_id, {"name": name}, by)
    except psycopg.errors.UniqueViolation:
        raise NotNow(_SAME_NAME) from None


async def retire_field(pool, field_id: str, *, by: str) -> None:
    """Take no more questions about it. Those that are open are answered."""
    field_id = _id(field_id, "fld")
    async with _change(pool) as cur:
        await cur.execute(
            "UPDATE nettrades_review_field SET retired_at = now()"
            " WHERE field_id = %s AND retired_at IS NULL",
            (field_id,),
        )
        if not cur.rowcount:
            raise NotFound("no such subject")
        await _record(cur, "retire_field", field_id, {}, by)


_NO_RATINGS = {"ratings": 0, "helpful_percent": None}


async def reviewers(pool, field_id: str) -> list[dict]:
    """Who answers for a subject, with how much they have to do; also how
    their answers are rated, if the organisation wants that shown."""
    async with _change(pool) as cur:
        await cur.execute(
            "SELECT r.principal_id, p.display_name AS name, r.capacity,"
            " CASE WHEN r.away_until > now() THEN r.away_until END AS away_until,"
            " p.disabled_at IS NULL AS active,"
            " (SELECT count(*) FROM nettrades_review_item i WHERE i.state = 'asked'"
            " AND i.assigned_to = r.principal_id) AS open"
            " FROM nettrades_field_reviewer fr"
            " JOIN nettrades_reviewer r USING (principal_id)"
            " JOIN nettrades_principal p USING (principal_id)"
            " WHERE fr.field_id = %s ORDER BY lower(p.display_name), r.principal_id",
            (_id(field_id, "fld"),),
        )
        found = await cur.fetchall()
    if await settings.value(pool, "reviews.show_ratings"):
        rated = await ratings.received(pool, field_id=field_id)
        for r in found:
            r.update(rated.get((r["principal_id"], field_id), _NO_RATINGS))
    return found


async def add_reviewer(pool, field_id: str, principal_id: str, *, by: str) -> None:
    """This person answers for the subject from now on. They get the role
    reviewer with it, in the same transaction."""
    field_id, principal_id = _id(field_id, "fld"), _id(principal_id, "prn")
    async with _change(pool) as cur:
        await cur.execute(
            "SELECT 1 FROM nettrades_principal WHERE principal_id = %s"
            " AND kind = 'user' AND disabled_at IS NULL FOR SHARE",
            (principal_id,),
        )
        if await cur.fetchone() is None:
            raise NotFound("no such person")
        await cur.execute(
            "SELECT 1 FROM nettrades_review_field WHERE field_id = %s"
            " AND retired_at IS NULL FOR SHARE",
            (field_id,),
        )
        if await cur.fetchone() is None:
            raise NotFound("no such subject")
        await cur.execute(
            "INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)"
            " VALUES (%s, 'reviewer', %s) ON CONFLICT DO NOTHING",
            (principal_id, by),
        )
        if cur.rowcount:
            await tenancy.record_change(
                cur, "grant_role", principal_id, {"role": "reviewer"}, by
            )
        await cur.execute(
            "INSERT INTO nettrades_reviewer (principal_id) VALUES (%s)"
            " ON CONFLICT DO NOTHING",
            (principal_id,),
        )
        await cur.execute(
            "INSERT INTO nettrades_field_reviewer (field_id, principal_id, added_by)"
            " VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (field_id, principal_id, by),
        )
        if cur.rowcount:
            await _record(
                cur, "add_reviewer", field_id, {"principal_id": principal_id}, by
            )
            await _look_again(cur, field_id)


async def remove_reviewer(pool, field_id: str, principal_id: str, *, by: str) -> None:
    """What they have now, they can still answer; it moves on at its time."""
    field_id, principal_id = _id(field_id, "fld"), _id(principal_id, "prn")
    async with _change(pool) as cur:
        await cur.execute(
            "DELETE FROM nettrades_field_reviewer"
            " WHERE field_id = %s AND principal_id = %s",
            (field_id, principal_id),
        )
        if not cur.rowcount:
            raise NotFound("this person doesn't answer for the subject")
        await _record(
            cur, "remove_reviewer", field_id, {"principal_id": principal_id}, by
        )


async def _look_again(cur, field_id: str) -> None:
    """Somebody new can be asked, so items that had run out of people are
    routed again."""
    await cur.execute(
        "UPDATE nettrades_review_item SET route_at = now()"
        " WHERE state = 'waiting' AND field_id = %s AND route_at IS NULL",
        (field_id,),
    )


async def availability(pool, principal_id: str) -> dict:
    """A reviewer's own settings, and the subjects they answer for, with how
    their own answers are rated."""
    async with _change(pool) as cur:
        await cur.execute(
            "SELECT capacity,"
            " CASE WHEN away_until > now() THEN away_until END AS away_until"
            " FROM nettrades_reviewer WHERE principal_id = %s",
            (principal_id,),
        )
        mine = await cur.fetchone()
        if mine is None:
            raise NotFound("you don't answer for any subject")
        await cur.execute(
            "SELECT f.field_id, f.name FROM nettrades_field_reviewer r"
            " JOIN nettrades_review_field f USING (field_id)"
            " WHERE r.principal_id = %s AND f.retired_at IS NULL"
            " ORDER BY lower(f.name)",
            (principal_id,),
        )
        mine["fields"] = await cur.fetchall()
    rated = await ratings.received(pool, expert=principal_id)
    for f in mine["fields"]:
        f.update(rated.get((principal_id, f["field_id"]), _NO_RATINGS))
    return mine


async def set_availability(
    pool, principal_id: str, *, capacity: int, away_until: Optional[dt.datetime]
) -> None:
    """How many questions at a time, and until when none are sent."""
    if isinstance(capacity, bool) or not 0 <= capacity <= 100:
        raise Invalid("capacity must be from 0 to 100")
    if away_until is not None and away_until.tzinfo is None:
        raise Invalid("away_until needs a time zone")
    async with _change(pool) as cur:
        await cur.execute(
            "UPDATE nettrades_reviewer SET capacity = %s, away_until = %s"
            " WHERE principal_id = %s",
            (capacity, away_until, principal_id),
        )
        if not cur.rowcount:
            raise NotFound("you don't answer for any subject")


# -----------------------------------------------------------------------------
# Asking
# -----------------------------------------------------------------------------
async def ask(
    pool,
    principal_id: str,
    workspace_id: str,
    *,
    field_id: str,
    question: str,
    ai_answer: str = "",
    model: str = "",
    note: str = "",
    conversation: str = "",
    data_class: Optional[str] = None,
    special_category: bool = False,
    training_consent: Optional[bool] = None,
    share: bool = False,
) -> dict:
    """Ask the experts of a subject; returns the item. A member of the
    workspace asks. share: colleagues there may find it once it is answered."""
    _may_share(share, special_category)
    field_id = _id(field_id, "fld")
    question = _text(question, "question", needed=True)
    ai_answer, note = _text(ai_answer, "ai_answer"), _text(note, "note")
    model, conversation = _text(model, "model"), _text(conversation, "conversation")
    if len(conversation) > 200:
        raise Invalid("conversation is longer than 200 characters")
    minutes = await settings.value(pool, "reviews.answer_minutes")
    item_id = tenancy.new_id("rev")
    async with _change(pool) as cur:
        await cur.execute(
            "SELECT count(*) AS n FROM nettrades_review_item WHERE asked_by = %s"
            " AND state IN ('waiting', 'asked')",
            (principal_id,),
        )
        if (await cur.fetchone())["n"] >= MAX_OPEN:
            raise NotNow(f"you have {MAX_OPEN} questions without an answer already")
        await cur.execute(
            "INSERT INTO nettrades_review_item (item_id, workspace_id, field_id,"
            " asked_by, question, ai_answer, model, note, conversation, data_class,"
            " special_category, training_consent, share)"
            " SELECT %s, m.workspace_id, f.field_id, m.principal_id,"
            " %s, %s, %s, %s, %s, %s, %s, %s, %s"
            " FROM nettrades_workspace_membership m, nettrades_review_field f"
            " WHERE m.workspace_id = %s AND m.principal_id = %s"
            " AND f.field_id = %s AND f.retired_at IS NULL",
            (
                item_id, question, ai_answer, model, note, conversation,
                normalise_data_class(data_class), bool(special_category),
                training_consent, share, workspace_id, principal_id, field_id,
            ),
        )  # fmt: skip
        if not cur.rowcount:
            raise NotFound("no such subject, or not a member of the workspace")
        detail = {"field_id": field_id, "workspace_id": workspace_id}
        detail["about_an_answer"] = bool(ai_answer)
        await _record(cur, "ask", item_id, detail, principal_id)
        await _route(cur, item_id, minutes)
        return await _shown(cur, item_id)


def _may_share(share: bool, special_category: bool) -> None:
    if share and special_category:
        raise Invalid("a question with sensitive personal data is not shared")


async def _publish(cur, item_id: str) -> None:
    """Let the workspace find an answered item, or no longer. The caller has
    its row locked."""
    item = await _shown(cur, item_id)
    if (
        item["state"] != "answered"
        or not item["share"]
        or item["special_category"]
        or item["objected_at"]
        or item["expert_objected_at"]
    ):
        await knowledge.forget(cur, "review", item_id)
        return
    approved = item["verdict"] == "approve"
    await knowledge.keep(
        cur,
        "review",
        item_id,
        item["workspace_id"],
        question=item["question"],
        # An expert who approves may add something to it.
        answer="\n\n".join(
            filter(None, [item["ai_answer"] if approved else "", item["answer"]])
        ),
        author=item["answered_by"],
    )


async def _shown(cur, item_id: str) -> dict:
    await cur.execute(f"SELECT {_COLUMNS}{_FROM} WHERE i.item_id = %s", (item_id,))
    return await cur.fetchone()


# -----------------------------------------------------------------------------
# Routing
# -----------------------------------------------------------------------------
# Room is a share, so that somebody who takes ten at a time gets twice as many
# as somebody who takes five. How much their answers in this subject helped
# (ratings.py) makes it count for more or less.
_NEXT = (
    "WITH able AS (SELECT r.principal_id, r.capacity, r.last_asked_at, fr.field_id,"
    " (SELECT count(*) FROM nettrades_review_item o WHERE o.state = 'asked'"
    " AND o.assigned_to = r.principal_id) AS open"
    " FROM nettrades_field_reviewer fr"
    " JOIN nettrades_reviewer r USING (principal_id)"
    " JOIN nettrades_principal p USING (principal_id)"
    " WHERE fr.field_id = %(field)s AND r.principal_id <> %(asker)s"
    " AND p.disabled_at IS NULL"
    " AND EXISTS (SELECT 1 FROM nettrades_tenant_role t"
    " WHERE t.principal_id = r.principal_id AND t.role IN ('reviewer', 'owner'))"
    " AND NOT EXISTS (SELECT 1 FROM nettrades_review_ask a"
    " WHERE a.item_id = %(item)s AND a.principal_id = r.principal_id)"
)
_WITH_ROOM = (
    _NEXT + " AND (r.away_until IS NULL OR r.away_until <= now()))"
    " SELECT a.principal_id FROM able a"
    " LEFT JOIN nettrades_reputation r USING (field_id, principal_id)"
    " WHERE a.open < a.capacity"
    " ORDER BY (1 - a.open::float / a.capacity)"
    f" * CASE WHEN %(rated)s THEN {ratings.REPUTATION} ELSE 1 END DESC,"
    " a.last_asked_at NULLS FIRST, a.principal_id LIMIT 1"
)
_ANYBODY = _NEXT + ") SELECT 1 FROM able WHERE capacity > 0 LIMIT 1"


async def _route(cur, item_id: str, minutes: int) -> Optional[str]:
    """Give a waiting item to the next reviewer. The caller has its row
    locked, or has just made it. Returns who was asked, or None."""
    await cur.execute(
        "SELECT field_id, asked_by, escalated_at,"
        " created_at < now() - make_interval(mins => %s) AS long_ago"
        " FROM nettrades_review_item WHERE item_id = %s",
        (minutes, item_id),
    )
    item = await cur.fetchone()
    # One at a time, for a few milliseconds: how much room a person has is
    # counted after the item before has its person. A person can answer for
    # several subjects, so a lock for each subject would not do.
    await cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('nettrades_review_route', 0))"
    )
    who = {"field": item["field_id"], "asker": item["asked_by"], "item": item_id}
    who["rated"] = await settings.value_on(cur.connection, "reviews.use_ratings") == 1
    await cur.execute(_WITH_ROOM, who)
    found = await cur.fetchone()
    if found is not None:
        await _assign(cur, item_id, found["principal_id"], minutes)
        await notifications.notify(
            cur,
            kind="review_asked",
            title="A colleague asks for your answer",
            body=f"You have {_time(minutes)}. Then the next expert is asked.",
            link=LINK,
            principal_id=found["principal_id"],
        )
        return found["principal_id"]

    await cur.execute(_ANYBODY, who)
    later = await cur.fetchone() is not None
    tell = item["escalated_at"] is None and (item["long_ago"] or not later)
    await cur.execute(
        "UPDATE nettrades_review_item SET"
        " route_at = CASE WHEN %s THEN now() + make_interval(secs => %s) END,"
        " escalated_at = CASE WHEN %s THEN now() ELSE escalated_at END"
        " WHERE item_id = %s",
        (later, AGAIN_SECONDS, tell, item_id),
    )
    if tell:
        await _record(cur, "nobody_left", item_id, {}, "system")
        await notifications.notify(
            cur,
            kind="review_unanswered",
            severity="warning",
            title="A question to the experts has nobody to answer it",
            body="Everybody who answers for its subject was asked, is away or has"
            " enough to do. Add an expert to the subject, or ask one to take it"
            f" from the list. Item {item_id}.",
            link="/admin?tab=experts",
            roles=("admin",),
        )
    return None


def _time(minutes: int) -> str:
    if minutes % 1440 == 0:
        n, unit = minutes // 1440, "day"
    elif minutes % 60 == 0:
        n, unit = minutes // 60, "hour"
    else:
        n, unit = minutes, "minute"
    return f"{n} {unit}{'' if n == 1 else 's'}"


async def _assign(cur, item_id: str, principal_id: str, minutes: int) -> None:
    await cur.execute(
        "UPDATE nettrades_review_item SET state = 'asked', assigned_to = %s,"
        " due_at = now() + make_interval(mins => %s), route_at = NULL"
        " WHERE item_id = %s",
        (principal_id, minutes, item_id),
    )
    # Somebody who had it before can take it from the list again.
    await cur.execute(
        "INSERT INTO nettrades_review_ask (item_id, principal_id) VALUES (%s, %s)"
        " ON CONFLICT (item_id, principal_id) DO UPDATE"
        " SET asked_at = now(), ended_at = NULL, outcome = NULL",
        (item_id, principal_id),
    )
    await cur.execute(
        "UPDATE nettrades_reviewer SET last_asked_at = now() WHERE principal_id = %s",
        (principal_id,),
    )
    await _record(
        cur, "ask_reviewer", item_id, {"principal_id": principal_id}, "system"
    )


async def _free(cur, item_id: str, principal_id: str, outcome: str) -> None:
    """The person has it no longer; it waits again."""
    await _end_ask(cur, item_id, principal_id, outcome)
    await cur.execute(
        "UPDATE nettrades_review_item SET state = 'waiting', assigned_to = NULL,"
        " due_at = NULL, route_at = now() WHERE item_id = %s",
        (item_id,),
    )


async def _end_ask(cur, item_id: str, principal_id: str, outcome: str) -> None:
    await cur.execute(
        "UPDATE nettrades_review_ask SET ended_at = now(), outcome = %s"
        " WHERE item_id = %s AND principal_id = %s",
        (outcome, item_id, principal_id),
    )


async def route_due(pool) -> int:
    """Move on what is over its time, and route what waits. Each item in its
    own transaction, so a long list holds nobody up. Returns how many."""
    minutes = await settings.value(pool, "reviews.answer_minutes")
    done = 0
    while done < 50 * PORTION:
        async with _change(pool) as cur:
            await cur.execute(
                "(SELECT item_id FROM nettrades_review_item"
                " WHERE state = 'asked' AND due_at <= now() ORDER BY due_at LIMIT %s)"
                " UNION ALL (SELECT item_id FROM nettrades_review_item"
                " WHERE state = 'waiting' AND route_at <= now()"
                " ORDER BY route_at LIMIT %s)",
                (PORTION, PORTION),
            )
            due = [r["item_id"] for r in await cur.fetchall()]
        moved, failed = 0, None
        for item_id in due:
            try:
                moved += await _move_on(pool, item_id, minutes)
            except psycopg.Error as e:
                # The others don't wait for this one; the job shows the error.
                _logger.error("%s can't be routed: %s", item_id, e)
                failed = e
        done += moved
        if failed is not None:
            raise failed
        if len(due) < PORTION or not moved:
            break
    return done


async def _move_on(pool, item_id: str, minutes: int) -> int:
    async with _change(pool) as cur:
        # Asked again under the lock: it may have been answered meanwhile, or
        # another replica is at it.
        await cur.execute(
            "SELECT state, assigned_to FROM nettrades_review_item WHERE item_id = %s"
            " AND ((state = 'asked' AND due_at <= now())"
            " OR (state = 'waiting' AND route_at <= now()))"
            " FOR UPDATE SKIP LOCKED",
            (item_id,),
        )
        item = await cur.fetchone()
        if item is None:
            return 0
        if item["state"] == "asked":
            late = item["assigned_to"]
            await _free(cur, item_id, late, "timed_out")
            await _record(cur, "time_over", item_id, {"principal_id": late}, "system")
        await _route(cur, item_id, minutes)
        return 1


@jobs.job(
    "reviews.route",
    "Asks the next expert when a question was not answered in time",
    every=ROUTE_EVERY,
)
async def _route_job(work: jobs.Work) -> None:
    await route_due(work.pool)


# -----------------------------------------------------------------------------
# Reading
# -----------------------------------------------------------------------------
_MY_FIELDS = (
    "SELECT r.field_id FROM nettrades_field_reviewer r"
    " JOIN nettrades_tenant_role t USING (principal_id)"
    " WHERE r.principal_id = %(me)s AND t.role IN ('reviewer', 'owner')"
)
_SEES = (
    "(i.asked_by = %(me)s OR (i.state = 'asked' AND i.assigned_to = %(me)s)"
    " OR (i.state = 'answered' AND i.answered_by = %(me)s)"
    f" OR (i.state = 'waiting' AND i.field_id IN ({_MY_FIELDS})))"
)


async def get(pool, principal_id: str, item_id: str) -> dict:
    async with _change(pool) as cur:
        return await _visible(cur, principal_id, item_id)


async def _visible(cur, principal_id: str, item_id: str, lock: bool = False) -> dict:
    await cur.execute(
        f"SELECT {_COLUMNS}{_FROM} WHERE i.item_id = %(item)s"
        f" AND i.state <> 'deleted' AND {_SEES}{' FOR UPDATE OF i' if lock else ''}",
        {"item": _id(item_id, "rev"), "me": principal_id},
    )
    item = await cur.fetchone()
    if item is None:
        raise NotFound("no such question")
    return item


_LISTS = {
    "asked": ("i.asked_by = %(me)s AND i.state <> 'deleted'", "DESC", "<"),
    "answered": ("i.answered_by = %(me)s AND i.state = 'answered'", "DESC", "<"),
    # What a reviewer has to do: the oldest first.
    "assigned": ("i.assigned_to = %(me)s AND i.state = 'asked'", "ASC", ">"),
    "waiting": (
        "i.state = 'waiting' AND i.asked_by <> %(me)s"
        f" AND i.field_id = ANY(ARRAY({_MY_FIELDS}))",
        "ASC",
        ">",
    ),
}


async def page(
    pool, principal_id: str, which: str, *, limit: int = 50, after: Optional[str] = None
) -> tuple[list[dict], Optional[str]]:
    """(items, next) of one of a person's lists: what they asked or answered,
    what they are asked now, or what waits for somebody."""
    if which not in _LISTS:
        raise Invalid(f"the list must be one of {', '.join(_LISTS)}")
    if not 1 <= limit <= MAX_LIST:
        raise Invalid(f"limit must be from 1 to {MAX_LIST}")
    where, order, beyond = _LISTS[which]
    if after is not None:
        after = _id(after, "rev")
        where += f" AND i.item_id {beyond} %(after)s"
    async with _change(pool) as cur:
        await cur.execute(
            f"SELECT {_COLUMNS}{_FROM} WHERE {where}"
            f" ORDER BY i.item_id {order} LIMIT %(limit)s",
            {"me": principal_id, "after": after, "limit": limit + 1},
            prepare=False,
        )
        found = await cur.fetchall()
    items = found[:limit]
    return items, items[-1]["item_id"] if len(found) > limit else None


# -----------------------------------------------------------------------------
# What a reviewer does
# -----------------------------------------------------------------------------
async def claim(pool, principal_id: str, item_id: str) -> dict:
    """Take an item that waits for somebody."""
    minutes = await settings.value(pool, "reviews.answer_minutes")
    async with _change(pool) as cur:
        try:
            item = await _visible(cur, principal_id, item_id, lock=True)
        except NotFound:
            # The same words whether it was never theirs or was just taken.
            raise NotNow("somebody else has it, or it is no longer open") from None
        if item["asked_by"] == principal_id:
            raise NotNow("somebody else has to answer your question")
        if item["state"] != "waiting":
            raise NotNow("it is not waiting for somebody")
        await _assign(cur, item_id, principal_id, minutes)
        return await _shown(cur, item_id)


async def _held(cur, principal_id: str, item_id: str) -> dict:
    """The item, locked, if this person is the one who is asked now."""
    item = await _visible(cur, principal_id, item_id, lock=True)
    if item["state"] != "asked" or item["assigned_to"] != principal_id:
        raise NotNow("you are not the one who is asked now")
    return item


async def answer(
    pool, principal_id: str, item_id: str, verdict: str, text: str = ""
) -> dict:
    """approve: the AI's answer is right. correct: text is the right one.
    answer: text answers a question that the AI had not answered."""
    if verdict not in VERDICTS:
        raise Invalid(f"verdict must be one of {', '.join(VERDICTS)}")
    text = _text(text, "answer", needed=verdict != "approve")
    async with _change(pool) as cur:
        item = await _held(cur, principal_id, item_id)
        if (verdict == "answer") == bool(item["ai_answer"]):
            raise Invalid(
                "this question has an answer of the AI: approve or correct it"
                if item["ai_answer"]
                else "there is no answer of the AI to judge: write one"
            )
        await _end_ask(cur, item_id, principal_id, "answered")
        await cur.execute(
            "UPDATE nettrades_review_item SET state = 'answered', verdict = %s,"
            " answer = %s, answered_by = %s, answered_at = now(), assigned_to = NULL,"
            " due_at = NULL WHERE item_id = %s",
            (verdict, text, principal_id, item_id),
        )
        await _publish(cur, item_id)
        await _record(cur, "answer", item_id, {"verdict": verdict}, principal_id)
        await notifications.notify(
            cur,
            kind="review_answered",
            title="An expert has answered your question",
            link=LINK,
            principal_id=item["asked_by"],
        )
        return await _shown(cur, item_id)


async def pass_on(pool, principal_id: str, item_id: str) -> None:
    """Somebody else should answer; the next one is asked at once."""
    minutes = await settings.value(pool, "reviews.answer_minutes")
    async with _change(pool) as cur:
        await _held(cur, principal_id, item_id)
        await _free(cur, item_id, principal_id, "passed")
        await _record(cur, "pass", item_id, {}, principal_id)
        await _route(cur, item_id, minutes)


# -----------------------------------------------------------------------------
# What who asked can do
# -----------------------------------------------------------------------------
async def _own(cur, principal_id: str, item_id: str) -> dict:
    item = await _visible(cur, principal_id, item_id, lock=True)
    if item["asked_by"] != principal_id:
        raise NotFound("no such question")
    return item


async def withdraw(pool, principal_id: str, item_id: str) -> None:
    """No answer is needed any more."""
    async with _change(pool) as cur:
        item = await _own(cur, principal_id, item_id)
        if item["state"] not in ("waiting", "asked"):
            raise NotNow("it is no longer open")
        if item["assigned_to"]:
            await _end_ask(cur, item_id, item["assigned_to"], "withdrawn")
        await cur.execute(
            "UPDATE nettrades_review_item SET state = 'withdrawn', assigned_to = NULL,"
            " due_at = NULL, route_at = NULL WHERE item_id = %s",
            (item_id,),
        )
        await _record(cur, "withdraw", item_id, {}, principal_id)


async def set_training(
    pool, principal_id: str, item_id: str, *, consent: Optional[bool], objects: bool
) -> dict:
    """Whether the item may be used for training. Who asked decides about the
    consent. They and who answered can each object to every further use, and
    take only their own objection back."""
    async with _change(pool) as cur:
        item = await _visible(cur, principal_id, item_id, lock=True)
        asker = item["asked_by"] == principal_id
        if not asker and item["answered_by"] != principal_id:
            raise NotFound("no such question")
        if not asker and consent != item["training_consent"]:
            raise Invalid("only who asked can say so")
        column = "objected_at" if asker else "expert_objected_at"
        await cur.execute(
            f"UPDATE nettrades_review_item SET training_consent = %s, {column} ="
            f" CASE WHEN %s THEN coalesce({column}, now()) END WHERE item_id = %s",
            (consent, objects, item_id),
        )
        await _publish(cur, item_id)
        detail = {"consent": consent, "objects": objects}
        await _record(cur, "set_training", item_id, detail, principal_id)
        return await _shown(cur, item_id)


async def set_sharing(pool, principal_id: str, item_id: str, share: bool) -> dict:
    """Whether colleagues in the workspace may find it. Who asked decides."""
    async with _change(pool) as cur:
        item = await _own(cur, principal_id, item_id)
        _may_share(share, item["special_category"])
        await cur.execute(
            "UPDATE nettrades_review_item SET share = %s WHERE item_id = %s",
            (share, item_id),
        )
        await _publish(cur, item_id)
        await _record(cur, "set_sharing", item_id, {"share": share}, principal_id)
        return await _shown(cur, item_id)


async def _is_held(cur, item_id: str) -> bool:
    """Whether a hold covers it. One that is made meanwhile waits."""
    await conversation_rules.lock_shared(cur)
    await cur.execute(
        f"SELECT 1 FROM (SELECT workspace_id, {AS_HELD} FROM nettrades_review_item"
        f" WHERE item_id = %s) c WHERE {conversation_rules.HELD}",
        (item_id,),
        prepare=False,
    )
    return await cur.fetchone() is not None


async def erase(pool, principal_id: str) -> int:
    """For a request to delete a person's data: the texts of what they asked,
    except what a hold covers. What waits for their answer goes to somebody
    else. Returns how many of their questions are gone."""
    async with _change(pool) as cur:
        await cur.execute(
            "SELECT item_id FROM nettrades_review_item"
            " WHERE assigned_to = %s AND state = 'asked' FOR UPDATE",
            (principal_id,),
        )
        for row in await cur.fetchall():
            await _free(cur, row["item_id"], principal_id, "passed")
        await cur.execute(
            "SELECT item_id FROM nettrades_review_item"
            " WHERE asked_by = %s AND state <> 'deleted'",
            (principal_id,),
        )
        mine = [row["item_id"] for row in await cur.fetchall()]
    gone = 0
    for item_id in mine:
        try:
            await delete(pool, principal_id, item_id, by="system")
            gone += 1
        except NotNow:
            continue
    return gone


async def delete(
    pool, principal_id: str, item_id: str, *, by: Optional[str] = None
) -> None:
    """Remove every text of the item for good. That there was one stays."""
    async with _change(pool) as cur:
        item = await _own(cur, principal_id, item_id)
        if await _is_held(cur, item_id):
            raise NotNow("your organisation has to keep this question for now")
        if item["assigned_to"]:
            await _end_ask(cur, item_id, item["assigned_to"], "withdrawn")
        await cur.execute(
            "UPDATE nettrades_review_item SET state = 'deleted', question = '',"
            " ai_answer = '', note = '', answer = '', conversation = '', model = '',"
            " assigned_to = NULL, due_at = NULL, route_at = NULL WHERE item_id = %s",
            (item_id,),
        )
        await _publish(cur, item_id)
        await _record(cur, "delete", item_id, {}, by or principal_id)
