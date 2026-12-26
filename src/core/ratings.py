# =============================================================================
# FILE: src/core/ratings.py
# PURPOSE:
#   Whether an answer helped (#238; ADR-039, stage A), on the tables of
#   migration 0030.
#
#       await ratings.rate_answer(pool, "prn_...", "req_...", False, "wrong")
#       await ratings.rate_expert(pool, "prn_...", "rev_...", True)
#
#   AN ANSWER OF A MODEL is rated by the person who got it. Its request has a
#   record with that person and the model, so nobody can rate what they never
#   got, or for somebody else. Administrators see numbers for each model.
#
#   AN ANSWER OF AN EXPERT is rated by who asked, and by colleagues who found
#   it (knowledge.py). The ratings of an expert in a subject add up to a
#   reputation from 0 to 1. A few ratings say little, so everybody starts at
#   0.75, as if they had 8 ratings; and each one counts half after a year.
#   The sums are kept with their time, so a rating changes one row and no job
#   has to go through all of them.
#
#   WHAT IT IS FOR. reviews.py asks the expert with the most room, and the
#   reputation shifts that a little. An expert sees their own numbers.
#   Administrators don't, unless the organisation decides so with the setting
#   reviews.show_ratings. Who gave a rating is shown to nobody, and there are
#   no numbers at all for fewer than 5.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import Optional

from psycopg.rows import dict_row

import jobs
import settings
import tenancy

REASONS = ("wrong", "outdated", "incomplete", "unclear", "refused", "other")
START, START_COUNTS = 0.75, 8
HALF_AFTER = 365 * 24 * 3600  # seconds
FEWEST = 5

# What a sum of ratings from the time as_of is worth now. LEAST: the clock of
# the database can be set back.
_AGED = f"power(0.5, greatest(0, extract(epoch FROM now() - %s)) / {HALF_AFTER})"
# The reputation of a row r of nettrades_reputation, which need not exist.
REPUTATION = (
    f"((coalesce(r.good * {_AGED % 'r.as_of'}, 0) + {START * START_COUNTS})"
    f" / (coalesce((r.good + r.bad) * {_AGED % 'r.as_of'}, 0) + {START_COUNTS}))"
)


class NotFound(Exception):
    """Nothing that this person can rate (404)."""


async def rate_answer(
    pool,
    principal_id: str,
    request_id: str,
    helpful: Optional[bool],
    reason: Optional[str] = None,
) -> None:
    """Whether a model's answer helped; None takes the rating back."""
    async with pool.connection() as conn, conn.transaction():
        if helpful is None:
            await conn.execute(
                "DELETE FROM nettrades_answer_rating"
                " WHERE request_id = %s AND principal_id = %s",
                (request_id, principal_id),
            )
            return
        cur = await conn.execute(
            "INSERT INTO nettrades_answer_rating (request_id, principal_id,"
            " workspace_id, model, helpful, reason)"
            " SELECT request_id, principal_id, workspace_id,"
            " coalesce(served_model, model), %s, %s"
            " FROM nettrades_inference_request WHERE request_id = %s"
            " AND principal_id = %s AND key_id IS NULL"
            " AND coalesce(served_model, model) IS NOT NULL"
            " ON CONFLICT (request_id) DO UPDATE SET helpful = excluded.helpful,"
            " reason = excluded.reason, rated_at = now()",
            (helpful, None if helpful else reason, request_id, principal_id),
        )
        if not cur.rowcount:
            raise NotFound("no such answer")


async def models(pool, days: int) -> list[dict]:
    """For each model: how many of its answers were rated in the last days,
    how many of these helped, and why the others didn't."""
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT model, sum(n)::bigint AS rated,"
            " coalesce(sum(n) FILTER (WHERE helpful), 0)::bigint AS helpful,"
            " coalesce(jsonb_object_agg(reason, n) FILTER (WHERE reason IS NOT NULL),"
            " '{}') AS reasons"
            " FROM (SELECT model, helpful, reason, count(*) AS n"
            " FROM nettrades_answer_rating"
            " WHERE rated_at > now() - make_interval(days => %s)"
            " GROUP BY model, helpful, reason) x GROUP BY model ORDER BY rated DESC, model",
            (days,),
        )
        return await cur.fetchall()


async def rate_expert(
    pool, principal_id: str, item_id: str, helpful: Optional[bool]
) -> None:
    """Whether an expert's answer helped; None takes the rating back."""
    try:
        item_id = tenancy._check_id(item_id, "rev", "the ID")
    except tenancy.Invalid:
        raise NotFound("no such answer") from None
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            # Who asked, or who can find it now. FOR UPDATE: one after the
            # other, also for two ratings of the same person.
            await cur.execute(
                "SELECT field_id, answered_by FROM nettrades_review_item i"
                " WHERE item_id = %(item)s AND state = 'answered'"
                " AND answered_by <> %(me)s AND (asked_by = %(me)s OR EXISTS"
                " (SELECT 1 FROM nettrades_passage p"
                " JOIN nettrades_workspace_membership m USING (workspace_id)"
                " WHERE p.source = 'review' AND p.source_id = i.item_id"
                " AND m.principal_id = %(me)s)) FOR UPDATE",
                {"item": item_id, "me": principal_id},
            )
            item = await cur.fetchone()
            if item is None:
                raise NotFound("no such answer")
            who = (item["field_id"], item["answered_by"])
            await cur.execute(
                "DELETE FROM nettrades_review_rating"
                " WHERE item_id = %s AND principal_id = %s RETURNING helpful, rated_at",
                (item_id, principal_id),
            )
            before = await cur.fetchone()
            await cur.execute(
                "INSERT INTO nettrades_reputation (field_id, principal_id)"
                " VALUES (%s, %s) ON CONFLICT DO NOTHING",
                who,
            )
            # The old rating is worth what is left of it by now.
            aged, old = _AGED % "as_of", _AGED % "%(rated_at)s::timestamptz"
            await cur.execute(
                "UPDATE nettrades_reputation SET as_of = now(),"
                f" good = greatest(0, good * {aged} + %(good)s"
                f" - coalesce(%(was_good)s * {old}, 0)),"
                f" bad = greatest(0, bad * {aged} + %(bad)s"
                f" - coalesce(%(was_bad)s * {old}, 0))"
                " WHERE field_id = %(field)s AND principal_id = %(expert)s",
                {
                    "good": int(helpful is True),
                    "bad": int(helpful is False),
                    "was_good": int(before is not None and before["helpful"]),
                    "was_bad": int(before is not None and not before["helpful"]),
                    "rated_at": before["rated_at"] if before else None,
                    "field": item["field_id"],
                    "expert": item["answered_by"],
                },
            )
            if helpful is not None:
                await cur.execute(
                    "INSERT INTO nettrades_review_rating (item_id, principal_id,"
                    " field_id, expert, helpful) VALUES (%s, %s, %s, %s, %s)",
                    (item_id, principal_id, *who, helpful),
                )


async def given(pool, principal_id: str, item_ids: list[str]) -> dict[str, bool]:
    """What this person said about these answers of experts."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT item_id, helpful FROM nettrades_review_rating"
            " WHERE principal_id = %s AND item_id = ANY(%s)",
            (principal_id, item_ids),
        )
        return dict(await cur.fetchall())


async def received(
    pool, *, expert: Optional[str] = None, field_id: Optional[str] = None
) -> dict[tuple[str, str], dict]:
    """(expert, subject) -> how many ratings, and the share that helped; no
    share for fewer than FEWEST."""
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT expert, field_id, count(*) AS ratings,"
            " CASE WHEN count(*) >= %(fewest)s"
            " THEN round(100.0 * avg(helpful::int))::int END AS helpful_percent"
            " FROM nettrades_review_rating"
            " WHERE (%(expert)s::text IS NULL OR expert = %(expert)s)"
            " AND (%(field)s::text IS NULL OR field_id = %(field)s)"
            " GROUP BY expert, field_id",
            {"fewest": FEWEST, "expert": expert, "field": field_id},
        )
        return {(r.pop("expert"), r.pop("field_id")): r for r in await cur.fetchall()}


@jobs.job(
    "ratings.prune",
    "Deletes old ratings of the models' answers, with the records of the requests",
    every=24 * 3600,
)
async def _prune(work: jobs.Work) -> None:
    await jobs.delete_in_portions(
        work.pool,
        "DELETE FROM nettrades_answer_rating WHERE request_id IN (SELECT request_id"
        " FROM nettrades_answer_rating WHERE rated_at < now() - make_interval(days => %s)"
        " LIMIT %s)",
        (await settings.value(work.pool, "retention.requests_days"),),
    )
