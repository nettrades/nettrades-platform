# =============================================================================
# FILE: src/core/identity/erasure.py
# PURPOSE:
#   Deleting what the platform knows about a person, when they ask for it
#   (#622; GDPR, Article 17), and saying what stays and why.
#
#       said = await erasure.report(pool, "prn_...")
#       await erasure.start(pool, "prn_...", received_on=day, by_owner=...,
#                           changed_by=...)
#
#   The account has to be closed first. An administrator starts it, and it
#   can't be undone. The job people.erase does the work, once a day, for as long
#   as something is left:
#
#     at once   conversations and questions to experts that nothing keeps;
#               ratings, notifications, memories, assistants that nobody else
#               uses, projects that nobody else is in, with their documents,
#               roles, workspaces, work as an expert;
#               the sign-in account
#     later     conversations that a rule keeps for a time, or a hold, as soon
#               as nothing keeps them any more
#     at last   the name and the address. As long as conversations are kept, the
#               organisation has to know whose they are
#
#   WHAT STAYS. The organisation's own records, without the name: files and
#   shared assistants in workspaces and projects that others are in, answers that the person gave as an expert, the record of changes,
#   and the records of requests and sign-ins for as long as those are kept. What
#   a restored backup brings back is deleted again (scripts/lib/restore-*.sql).
#
#   Whether the law asks for something else is for the organisation to decide:
#   the report gives the reasons, the answer to the person is the organisation's.
#
#   Every step can be done again, so a job that was stopped goes on.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
from typing import Optional

from psycopg.rows import dict_row

import conversation_rules
import conversations
import jobs
import projects
import reviews
import tenancy
import wireguard_peers
from identity import accounts, people

JOB = "people.erase"
NO_NAME = "Deleted person"
MAX_DAYS_AGO = 365


# What goes at once, whatever the rules for conversations say. Each has the
# person as %(who)s. The numbers of a reputation go with the expert; those of
# others keep what this person's ratings added to them.
_DELETE = {
    "ratings": (
        "DELETE FROM nettrades_answer_rating WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_session_rating WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_session_ask WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_review_rating WHERE %(who)s IN (principal_id, expert)",
        "DELETE FROM nettrades_reputation WHERE principal_id = %(who)s",
    ),
    "notifications": (
        "DELETE FROM nettrades_mail_sent WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_mail_choice WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_notification_read WHERE principal_id = %(who)s"
        " OR notification_id IN (SELECT notification_id FROM nettrades_notification"
        " WHERE principal_id = %(who)s)",
        "DELETE FROM nettrades_notification WHERE principal_id = %(who)s",
    ),
    "memories": (
        "DELETE FROM nettrades_memory WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_memory_choice WHERE principal_id = %(who)s",
    ),
    "assistants": (
        # The answers to their checks came from what this person may read.
        "DELETE FROM nettrades_assistant_check WHERE assistant_id IN (SELECT"
        " assistant_id FROM nettrades_assistant WHERE owner = %(who)s)",
        "DELETE FROM nettrades_assistant WHERE owner = %(who)s"
        " AND shared = 'private'",
    ),
    "workflow runs": (
        "DELETE FROM nettrades_workflow_run WHERE principal_id = %(who)s",
    ),
    # Left to be forgotten in the vault too (own_access.py).
    "connections": (
        "UPDATE nettrades_connection_access SET principal_id = NULL"
        " WHERE principal_id = %(who)s",
        # Their values; who approved which change stays in the record.
        "DELETE FROM nettrades_change_request WHERE principal_id = %(who)s",
    ),
    "roles": (
        "DELETE FROM nettrades_field_reviewer WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_reviewer WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_workspace_membership WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_group_member WHERE principal_id = %(who)s",
        "DELETE FROM nettrades_tenant_role WHERE principal_id = %(who)s",
    ),
}
# Names that people gave to their keys and computers.
_NAMES = (
    "UPDATE nettrades_application_key SET name = 'deleted'"
    " WHERE principal_id = %(who)s AND name <> 'deleted'",
    "UPDATE nettrades_wireguard_peer SET name = 'deleted'"
    " WHERE principal_id = %(who)s AND name <> 'deleted'",
)


# -----------------------------------------------------------------------------
# What there is, and what keeps it
# -----------------------------------------------------------------------------
# Everything that holds and rules can keep: conversations, and questions to
# experts, which are held like them and have no rule of their own.
_KEPT = (
    "SELECT 'conversations' AS what, workspace_id, agents, principal_id, created_at,"
    " changed_at FROM nettrades_conversation WHERE principal_id = %(who)s"
    f" UNION ALL SELECT 'questions', workspace_id, NULL, {reviews.AS_HELD}"
    " FROM nettrades_review_item WHERE asked_by = %(who)s AND state <> 'deleted'"
)


async def report(pool, principal_id: str) -> dict:
    """What goes, and what stays and why:

    {"closed", "erasure", "goes": {"conversations": 3, "questions": 0},
     "stays": [{"what", "count", "why": "hold", "holds": [names]},
               {"what", "count", "why": "rule", "until": day}]}
    """
    person = await people.get(pool, principal_id)
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT received_on, started_by, started_at, deleted, finished_at"
                " FROM nettrades_erasure WHERE principal_id = %s",
                (principal_id,),
            )
            erasure = await cur.fetchone()
            rules = await conversation_rules.load(cur)
            await cur.execute(
                "SELECT what, workspace_id, agents, h.names,"
                " (changed_at AT TIME ZONE 'UTC')::date AS day, count(*) AS n"
                f" FROM ({_KEPT}) c CROSS JOIN LATERAL"
                f" (SELECT {conversation_rules.HOLDS_OF} AS names) h"
                " GROUP BY 1, 2, 3, 4, 5",
                {"who": principal_id},
                prepare=False,
            )
            rows = await cur.fetchall()
    today = dt.datetime.now(dt.timezone.utc).date()
    goes = {"conversations": 0, "questions": 0}
    held: dict[tuple, int] = {}
    kept: dict[str, list] = {}
    for r in rows:
        if r["names"]:
            place = (r["what"], tuple(r["names"]))
            held[place] = held.get(place, 0) + r["n"]
            continue
        days = 0
        if r["what"] == "conversations":
            kind = "agents" if r["agents"] else "models"
            days = rules.keep(r["workspace_id"], kind)
        # A day is counted from its end.
        until = r["day"] + dt.timedelta(days=days + 1)
        if days and until > today:
            n, last = kept.get(r["what"], (0, until))
            kept[r["what"]] = [n + r["n"], max(last, until)]
        else:
            goes[r["what"]] += r["n"]
    return {
        "name": person["name"],
        "closed": person["disabled_at"] is not None,
        "erasure": erasure,
        "goes": goes,
        "stays": [
            {"what": what, "count": n, "why": "hold", "holds": list(names)}
            for (what, names), n in sorted(held.items())
        ]
        + [
            {"what": what, "count": n, "why": "rule", "until": until}
            for what, (n, until) in sorted(kept.items())
        ],
    }


# -----------------------------------------------------------------------------
# Starting it
# -----------------------------------------------------------------------------
async def start(
    pool,
    principal_id: str,
    *,
    received_on: Optional[dt.date] = None,
    by_owner: bool,
    changed_by: str,
) -> None:
    """Delete the data of a person whose account is closed. It can't be taken
    back. received_on: the day they asked, today when it isn't known."""
    today = dt.datetime.now(dt.timezone.utc).date()
    # Tomorrow is today already in some places.
    if received_on and not (
        today - dt.timedelta(days=MAX_DAYS_AGO)
        <= received_on
        <= today + dt.timedelta(days=1)
    ):
        raise tenancy.Invalid("the day of the request is in the last year")
    async with people.changing(pool, principal_id, by_owner) as (cur, _, closed):
        if not closed:
            raise people.NotNow("close the account first")
        await cur.execute(
            "INSERT INTO nettrades_erasure (principal_id, received_on, started_by)"
            " VALUES (%s, %s, %s)",
            (principal_id, received_on or today, changed_by),
        )
        detail = {"received_on": (received_on or today).isoformat()}
        await tenancy.record_change(
            cur, "erase_person", principal_id, detail, changed_by
        )
    await jobs.run_now(pool, JOB)


# -----------------------------------------------------------------------------
# Doing it
# -----------------------------------------------------------------------------
@jobs.job(
    JOB,
    "Deletes the data of people who asked for it, as rules and holds allow",
    every=24 * 3600,
    timeout=6 * 3600,
    attempts=12,
)
async def _erase(work: jobs.Work) -> None:
    """One person after the other. One whose sign-in account can't be removed
    now doesn't stop the others."""
    async with work.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT principal_id FROM nettrades_erasure WHERE finished_at IS NULL"
            " ORDER BY started_at"
        )
        waiting = [who for (who,) in await cur.fetchall()]
    done = [await carry_out(work.pool, who) for who in waiting]
    if not all(done):
        raise jobs.JobFailed("the sign-in service does not answer")


async def carry_out(pool, principal_id: str) -> bool:
    """Delete what can go now. False when the sign-in account is still there."""
    # Before the link to it is deleted, or nobody could find it any more.
    signin = await accounts.remove(pool, principal_id)
    counts = {
        "conversations": await conversations.erase(pool, principal_id),
        "questions": await reviews.erase(pool, principal_id),
    }
    who = {"who": principal_id}
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT peer_id FROM nettrades_wireguard_peer"
                " WHERE principal_id = %(who)s AND revoked_at IS NULL",
                who,
            )
            for (peer_id,) in await cur.fetchall():
                await wireguard_peers.revoke_in(cur, peer_id, changed_by="system")
            # Before the roles: with the workspace, a person leaves its projects.
            counts["projects"] = await projects.delete_alone(
                conn, principal_id, by="system"
            )
            for what, statements in _DELETE.items():
                counts[what] = 0
                for sql in statements:
                    await cur.execute(sql, who)
                    counts[what] += cur.rowcount
            for sql in _NAMES:
                await cur.execute(sql, who)
            await _count(cur, principal_id, counts)
    if signin != "done":
        return False
    await _finish(pool, principal_id)
    return True


async def _count(cur, principal_id: str, counts: dict[str, int]) -> None:
    """Add to what the report says is gone."""
    await cur.execute(
        "UPDATE nettrades_erasure SET deleted = deleted || (SELECT"
        " coalesce(jsonb_object_agg(k, n + coalesce((deleted->>k)::bigint, 0)), '{}')"
        " FROM unnest(%s::text[], %s::bigint[]) AS g(k, n))"
        " WHERE principal_id = %s",
        (list(counts), list(counts.values()), principal_id),
    )


async def _finish(pool, principal_id: str) -> None:
    """The name and the address, when nothing is kept any more that needs
    them."""
    who = {"who": principal_id, "name": NO_NAME}
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(f"SELECT 1 FROM ({_KEPT}) c LIMIT 1", who, prepare=False)
            if await cur.fetchone():
                return
            await cur.execute(
                "DELETE FROM nettrades_invitation WHERE email IN (SELECT email"
                " FROM nettrades_invitation WHERE accepted_by = %(who)s)"
                " AND (accepted_by = %(who)s OR accepted_by IS NULL)",
                who,
            )
            # What administrators were told, with the name in it.
            await cur.execute(
                "DELETE FROM nettrades_notification n USING nettrades_principal p"
                " WHERE p.principal_id = %(who)s AND n.principal_id IS NULL AND ("
                "(n.kind = 'invitation_accepted' AND strpos(n.body, %(who)s) > 0)"
                " OR (n.kind = 'security'"
                " AND starts_with(n.title, p.display_name || ' may read ')))",
                who,
            )
            await cur.execute(
                "UPDATE nettrades_principal SET display_name = %(name)s,"
                " disabled_reason = 'their data were deleted'"
                " WHERE principal_id = %(who)s",
                who,
            )
            await cur.execute(
                "UPDATE nettrades_erasure SET finished_at = now()"
                " WHERE principal_id = %(who)s AND finished_at IS NULL"
                " RETURNING deleted",
                who,
            )
            row = await cur.fetchone()
            if row:
                await tenancy.record_change(
                    cur, "person_erased", principal_id, row["deleted"], "system"
                )
