# =============================================================================
# FILE: src/core/retention.py
# PURPOSE:
#   Deletes records of events when they are older than the administrator wants
#   to keep them (#277). Each kind has a setting (settings.py), and a
#   background job looks once a day (jobs.py).
#
#   Requests to the models, sign-ins, connections outwards and what was done
#   with files are the tables that grow with every person and request. They
#   are partitioned by month (migrations 0025, 0026): the job makes the months
#   to come and drops the old ones as a whole, which takes the same moment however many rows they hold.
#   nettrades_keep_months() does it in the database, for these tables only,
#   and never deletes what is younger than 30 days.
#
#   When a setting can't be read, the job fails and nothing is deleted.
#
#   The records of who changed what (audit.py) are not deleted.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import logging

import audit_chain
import jobs
import notifications
import settings

_logger = logging.getLogger(__name__)

DAILY = 24 * 3600

# The tables that are kept by the month, and the setting of each.
BY_MONTH = {
    "nettrades_inference_request": "retention.requests_days",
    "nettrades_signin_event": "retention.signins_days",
    "nettrades_egress_audit": "retention.egress_days",
    "nettrades_file_change": "retention.file_changes_days",
    "nettrades_review_change": "retention.review_changes_days",
    "nettrades_conversation_change": "retention.conversation_changes_days",
    "nettrades_mcp_call": "retention.mcp_calls_days",
}


async def keep_months(pool, table: str) -> list[str]:
    """Make this table's months to come and drop its old ones. Returns the
    names of the months that were dropped."""
    days = await settings.value(pool, BY_MONTH[table])
    if table in audit_chain.MONTHLY:
        await audit_chain.extend(pool)  # nothing is dropped that isn't in the chain
    async with pool.connection() as conn, conn.transaction():
        if table in audit_chain.MONTHLY:
            await conn.execute(audit_chain.DROPPING)
        cur = await conn.execute("SELECT nettrades_keep_months(%s, %s)", (table, days))
        dropped = [name for (name,) in await cur.fetchall()]
        await audit_chain.months_dropped(cur, table, dropped)
    for name in dropped:
        _logger.warning("%s dropped: older than %d days", name, days)
    return dropped


@jobs.job(
    "events.keep_months",
    "Deletes old records of requests, sign-ins, outgoing connections, files,"
    " questions to experts and deleted conversations",
    every=DAILY,
)
async def _keep_all_months(work: jobs.Work) -> None:
    for table in BY_MONTH:
        await keep_months(work.pool, table)


@jobs.job(
    "jobs.prune", "Deletes old runs of the background jobs", every=DAILY, quiet=True
)
async def _prune_runs(work: jobs.Work) -> None:
    await jobs.delete_in_portions(
        work.pool,
        "DELETE FROM nettrades_job_run WHERE run_id IN (SELECT run_id"
        " FROM nettrades_job_run WHERE finished_at < now() - make_interval(days => %s)"
        " LIMIT %s)",
        (await settings.value(work.pool, "retention.job_runs_days"),),
    )


@jobs.job("notifications.prune", "Deletes old notifications", every=DAILY, quiet=True)
async def _prune_notifications(work: jobs.Work) -> None:
    days = await settings.value(work.pool, "retention.notifications_days")
    await notifications.prune(work.pool, days=days)
