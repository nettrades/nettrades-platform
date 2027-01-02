# =============================================================================
# FILE: src/core/learning_rounds.py
# PURPOSE:
#   The loop goes round without somebody thinking of it (#239, ADR-039, on the table
#   of migration 0087). learning.py says which answers of experts may be learned
#   from, training.py trains, comparison.py compares. This is the job that takes the
#   next step when it is time:
#
#     enough new answers -> tell the administrators, or begin a training
#     -> trained -> the new model is asked what was kept back -> the experts judge
#
#   A PERSON DECIDES. It ends there. Experts say whether the new model is better, and
#   an administrator puts it among the models. Nothing here does either of them.
#
#   ONLY AGAIN, NEVER FIRST. It begins a training only when learning.by_itself is on,
#   and only for a workspace for which an administrator has trained one before. They
#   confirmed then that its people may know these answers, and chose the model and
#   the settings. The same is done again, with the newer answers too.
#
#   OUTSIDE THE WORKING HOURS (working_hours.py), and not at all while there are
#   none. Training may stop the model that answers people. So it stops BEFORE in time
#   before the hours begin, and goes on after them from its last checkpoint.
#
#   A person who stops such a training, deletes it or turns the setting off is right:
#   it isn't begun again until there are enough new answers once more.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from psycopg.rows import dict_row

import comparison
import jobs
import learning
import notifications
import settings
import training
import training_examples
import working_hours
from server_orders import Conflict, Invalid

BY = "system"  # who did it, in the record of changes
BEFORE = dt.timedelta(minutes=20)  # so that the model is there when people come
WORTH_IT = dt.timedelta(hours=2)  # less time than this isn't worth stopping it
GIVE_UP = dt.timedelta(days=14)
FEWEST = round(learning.KEPT_BACK / training_examples.HOLDOUT)


# ── When there is enough ────────────────────────────────────────────────────
async def due(pool, enough: int) -> list[dict]:
    """The workspaces with so many answers since a model last learned from them."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        since = await learning.since(cur)
        if since is None or not enough:
            return []
        await cur.execute(
            "SELECT * FROM (SELECT w.workspace_id, w.name, count(*) AS answers,"
            " count(*) FILTER (WHERE i.answered_at > coalesce(m.at, '-infinity'))"
            " AS new, r.told_at > coalesce(m.at, '-infinity') AS told"
            " FROM nettrades_review_item i"
            " JOIN nettrades_workspace w USING (workspace_id)"
            " LEFT JOIN nettrades_learning_round r USING (workspace_id)"
            " LEFT JOIN (SELECT workspace_id, max(learned_at) AS at"
            "  FROM nettrades_learned_model WHERE experts GROUP BY workspace_id) m"
            f" USING (workspace_id) WHERE {learning.READY}"
            " AND w.archived_at IS NULL"
            " GROUP BY w.workspace_id, w.name, m.at, r.told_at) found"
            " WHERE new >= %s AND answers >= %s ORDER BY new DESC, workspace_id",
            (since, await learning.wait_days(cur), enough, FEWEST),
        )
        return await cur.fetchall()


async def _tell(cur, workspace_id: str, title: str, body: str, severity="info"):
    """The administrators, and a note of it."""
    await notifications.notify(
        cur,
        kind="training",
        severity=severity,
        title=title,
        body=body,
        link=training.LINK,
        roles=["admin"],
    )
    await cur.execute(
        "INSERT INTO nettrades_learning_round (workspace_id, told_at)"
        " VALUES (%s, now()) ON CONFLICT (workspace_id) DO UPDATE SET told_at = now()",
        (workspace_id,),
    )


async def _tell_once(pool, found: dict, why: str = "") -> None:
    if found["told"]:
        return
    title = "Your experts have written enough to learn from"
    body = f"{found['new']} new answers in {found['name']}. Train a model with them?"
    if why:
        title, body = "A training couldn't begin by itself", f"{found['name']}: {why}"
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await _tell(
            cur, found["workspace_id"], title, body, "warning" if why else "info"
        )


# ── By itself ───────────────────────────────────────────────────────────────
async def _free(pool, needed: dt.timedelta) -> bool:
    """Whether the working hours are over, and for so long."""
    hours = (await working_hours.read(pool))["hours"]
    now = dt.datetime.now(dt.timezone.utc)
    return hours is not None and not any(
        working_hours.working(hours, now + ahead) for ahead in (dt.timedelta(), needed)
    )


async def _before(cur, workspace_id: str) -> Optional[dict]:
    """How an administrator trained for this workspace the last time."""
    await cur.execute(
        "SELECT c.target AS name, c.detail FROM nettrades_training_change c"
        " JOIN nettrades_learned_model m ON m.name = c.target"
        " WHERE m.workspace_id = %s AND m.experts"
        " AND c.action = 'start' AND c.changed_by <> %s"
        " ORDER BY c.changed_at DESC, c.id DESC LIMIT 1",
        (workspace_id, BY),
    )
    return await cur.fetchone()


def _next_name(name: str, taken: set[str]) -> str:
    """our-answers -> our-answers-2 -> our-answers-3: a name is never used again."""
    base = re.sub(r"-\d+$", "", name)[:50]
    return next(
        new for n in range(2, len(taken) + 3) if (new := f"{base}-{n}") not in taken
    )


async def _begin(pool, found: dict, before: dict, report: dict) -> None:
    workspace_id, detail = found["workspace_id"], before["detail"]
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        taken = set(await learning.learned(cur))
    taken |= {t["name"] for t in report["trainings"]}
    name = _next_name(before["name"], taken)
    await _forget_sets(pool)
    made = await training.add_set(pool, workspace_id, name, agreed=True, added_by=BY)
    async with pool.connection() as conn:  # first: else nobody would stop it in time
        await conn.execute(
            "INSERT INTO nettrades_learning_round (workspace_id, training, started_at)"
            " VALUES (%s, %s, now()) ON CONFLICT (workspace_id) DO UPDATE"
            " SET training = EXCLUDED.training, started_at = now()",
            (workspace_id, name),
        )
    said = {**detail, "name": name, "examples": made["id"]}
    try:
        await training.ask(pool, "start", said, changed_by=BY)
    except (Conflict, Invalid):
        await _end(pool, {"workspace_id": workspace_id})
        raise


async def _forget_sets(pool) -> None:
    """Sets that were made here. Nobody needs them after their training has begun:
    the next one is made with the newer answers too."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT id FROM nettrades_training_examples WHERE added_by = %s", (BY,)
        )
        made = [key for (key,) in await cur.fetchall()]
    for key in made:
        await training.delete_examples(pool, key, deleted_by=BY)


async def _end(pool, now: dict, why: str = "") -> None:
    """This round is over. why: what the administrators don't know yet."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "UPDATE nettrades_learning_round SET training = NULL, started_at = NULL"
            " WHERE workspace_id = %s",
            (now["workspace_id"],),
        )
        if why:
            title = "Learning by itself has stopped"
            body = f"{now['training']}: {why}"
            await _tell(cur, now["workspace_id"], title, body, "warning")
    await _forget_sets(pool)


async def _state(pool) -> tuple[dict, Optional[dict], bool]:
    """The server, the round that is on its way, and whether a person stopped it."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute("SELECT report, result, asked FROM nettrades_training")
        server = await cur.fetchone()
        await cur.execute(
            "SELECT r.workspace_id, r.training, r.started_at, EXISTS (SELECT 1"
            "  FROM nettrades_training_change c WHERE c.changed_by <> %s"
            "  AND c.action IN ('stop', 'take_back') AND c.changed_at > r.started_at)"
            " AS stopped FROM nettrades_learning_round r"
            " WHERE r.training IS NOT NULL ORDER BY r.started_at LIMIT 1",
            (BY,),
        )
        now = await cur.fetchone()
    return server, now, bool(now and now["stopped"])


async def _next_step(pool, server: dict, now: dict, allowed: bool) -> None:
    """One step of the round that is on its way, if it is time for one.
    allowed: learning.by_itself is still on."""
    name, report = now["training"], server["report"]
    work = report["work"] or {}
    state = next((t["state"] for t in report["trainings"] if t["name"] == name), None)
    if state == "runs" or work.get("name") == name:
        if work.get("what") == "train" and not await _free(pool, BEFORE):
            await training.ask(pool, "stop", {}, changed_by=BY)
        return
    if state is None:
        result = server["result"] or {}
        why = result.get("why") if result.get("name") == name else ""
        return await _end(pool, now, why or "its training isn't there any more.")
    if state == "failed" or not allowed:  # they were told when it failed
        return await _end(pool, now)
    if dt.datetime.now(dt.timezone.utc) - now["started_at"] > GIVE_UP:
        return await _end(pool, now, f"it isn't complete after {GIVE_UP.days} days.")
    async with pool.connection() as conn:
        compared = (await comparison.all_of(conn.cursor(row_factory=dict_row))).get(
            name
        )
    if compared and compared["state"] == "failed":
        return await _end(pool, now, compared["why"])
    if compared and compared["state"] == "experts":
        return await _end(pool, now)  # from here on, people
    if compared or work or not await _free(pool, WORTH_IT):
        return
    if state == "complete":
        await training.ask(pool, "ask", {"name": name}, changed_by=BY)
    else:
        async with pool.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            before = await _before(cur, now["workspace_id"])
        said = {"name": name, "stop_model": before["detail"].get("stop_model")}
        await training.ask(pool, "go_on", said, changed_by=BY)


async def take_a_step(pool) -> None:
    async with pool.connection() as conn:
        enough = await settings.value_on(conn, "learning.enough")
        alone = bool(await settings.value_on(conn, "learning.by_itself"))
    server, now, by_a_person = await _state(pool)
    if now and by_a_person:
        await _end(pool, now)
        server, now, _ = await _state(pool)
    if now:
        if server["asked"] is None:  # else the server hasn't come for the last order
            try:
                await _next_step(pool, server, now, alone)
            except (Conflict, Invalid) as e:
                await _end(pool, now, str(e))
        return
    for found in await due(pool, enough):
        async with pool.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            before = await _before(cur, found["workspace_id"]) if alone else None
        if before is None:
            await _tell_once(pool, found)
            continue
        report = server["report"]
        if server["asked"] or report["work"] or not await _free(pool, WORTH_IT):
            continue  # it is done later
        try:
            return await _begin(pool, found, before, report)
        except (Conflict, Invalid) as e:
            await _tell_once(pool, found, str(e))


@jobs.job(
    "training.learn",
    "Looks whether your experts have written enough to learn from, and learns",
    every=300,
    timeout=300,
    wait_first=True,
)
async def learn_due(work: jobs.Work) -> None:
    await take_a_step(work.pool)
