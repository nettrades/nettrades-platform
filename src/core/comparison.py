# =============================================================================
# FILE: src/core/comparison.py
# PURPOSE:
#   Is the new model better than the one in use? (#239, ADR-039, on the tables of
#   migration 0087.) A model that learned from experts gets to people only after
#   this. Four steps, and the state says which one it is at:
#
#     server       the training's program asks the new model the questions that were
#                  kept back, which it has never seen (deploy/training/ask.py)
#     coordinator  a background job asks the model in use the same questions
#     experts      the expert who answered a question sees the two new answers
#                  beside their own, without knowing which model wrote which, and
#                  says which one is better
#     failed       why it didn't get to the end. It can be asked for again
#
#   WHY THAT EXPERT. They know what is right, and have read the question before. So
#   nobody else gets to read it, the administrator neither.
#
#   THE RULE (verdict()). The new model is better when
#     - at least FEWEST_JUDGED questions are judged;
#     - more of its answers are better than worse, and chance alone would do that
#       less than once in 20 times (the sign test that scripts/evals/gate.py has).
#       While questions are open it has to be once in 200 times: this is looked at
#       after each of them, and who looks often enough sees chance win. With both
#       numbers it wins about once in 20 times in all, for 20 to 60 questions;
#     - it has not lost what it knew: GENERAL are easy questions about other things,
#       and it may fail one more of them than the model in use.
#   Otherwise it isn't offered to people. There is one comparison for each model:
#   who repeats it until it ends well learns nothing from it.
#
#   WHAT STAYS. The verdict of each question. Its two texts are deleted with it, and
#   those of a question that was taken back by the next run of the job.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import logging
import math
from typing import Any, Optional

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import engine_errors
import jobs
import learning
import model_rules
import notifications
import placement
from server_orders import Conflict, Invalid

_logger = logging.getLogger(__name__)

MOST = 60  # questions in one comparison: an expert's time is worth more than more
FEWEST_JUDGED = 20
CHANCE, CHANCE_WHILE_OPEN = 0.05, 0.005
LONGEST = 20_000  # characters that are kept of an answer
HOW = {"temperature": 0, "max_tokens": 800}  # as deploy/training/ask.py asks
RUN_SECONDS = 3600
CHOICES = ("trained", "in_use", "both", "neither")

# What a model of any size that is offered here knows, and a word of the right answer.
GENERAL = (
    ("What is the capital of France?", "paris"),
    ("Which planet do we live on?", "earth"),
    ("How many days has a week? Answer with a number.", "7"),
    ("What is the opposite of hot?", "cold"),
    ("What do bees make?", "honey"),
    ("In which country is Berlin?", "germany"),
    ("What is 6 plus 5? Answer with a number.", "11"),
    ("Which colour do you get from blue and yellow?", "green"),
    ("What is frozen water called?", "ice"),
    ("How many legs has a spider? Answer with a number.", "8"),
)
MAY_LOSE = 1


def _knows(answers: list[str]) -> list[bool]:
    return [
        right in said.casefold()
        for (_, right), said in zip(GENERAL, answers, strict=True)
    ]


# ── The rule ────────────────────────────────────────────────────────────────
def by_chance(better: int, worse: int) -> float:
    """How often chance alone gives this many better ones, or more."""
    n = better + worse
    return sum(math.comb(n, k) for k in range(better, n + 1)) / 2**n


def verdict(counts: dict, general: dict) -> str:
    """'open' while too few are judged, else 'better', 'forgot' or 'not_better'."""
    knew, knows = (sum(general.get(which, ())) for which in ("in_use", "trained"))
    if knew - knows > MAY_LOSE:
        return "forgot"
    better, worse = counts["trained"], counts["in_use"]
    few = CHANCE_WHILE_OPEN if counts["open"] else CHANCE
    if better > worse and by_chance(better, worse) < few:
        if sum(counts[c] for c in CHOICES) >= FEWEST_JUDGED:
            return "better"
    return "open" if counts["open"] else "not_better"


async def all_of(cur) -> dict[str, dict]:
    """Every comparison by the name of its new model. Numbers only."""
    await cur.execute(
        "SELECT c.name, c.state, c.why, c.in_use, c.general, count(a.*) AS questions,"
        " count(*) FILTER (WHERE a.name IS NOT NULL AND a.better IS NULL"
        f" AND {learning.ALLOWED}) AS open,"
        + ", ".join(
            f" count(*) FILTER (WHERE a.better = '{c}') AS {c}" for c in CHOICES
        ).replace(" AS in_use", " AS in_use_better")
        + " FROM nettrades_comparison c"
        " LEFT JOIN nettrades_comparison_answer a USING (name)"
        " LEFT JOIN nettrades_review_item i USING (item_id) GROUP BY c.name"
    )
    found = {}
    for row in await cur.fetchall():
        counts = {c: row[c] for c in ("open", "trained", "both", "neither")}
        counts["in_use"] = row["in_use_better"]
        said = {k: row[k] for k in ("state", "why", "in_use", "questions")}
        done = row["state"] == "experts"
        found[row["name"]] = {
            **said,
            "counts": counts,
            "verdict": verdict(counts, row["general"]) if done else "open",
        }
    return found


async def refuse_unless_better(cur, name: str) -> None:
    """A model that learned from experts is offered only when it is better."""
    found = (await all_of(cur)).get(name)
    if found is None or found["state"] != "experts":
        raise Conflict("compare it with the model in use first")
    why = {
        "open": "the experts haven't judged enough of its answers yet",
        "not_better": "it isn't clearly better than the model in use",
        "forgot": "it has lost what it knew before",
    }
    if found["verdict"] != "better":
        raise Conflict(why[found["verdict"]])


# ── 1. The server asks the new model ────────────────────────────────────────
async def begin(cur, name: str, by: str) -> None:
    """When an administrator asks for it."""
    await cur.execute(
        "SELECT c.state FROM nettrades_learned_model m"
        " LEFT JOIN nettrades_comparison c USING (name)"
        " WHERE m.name = %s AND m.experts",
        (name,),
    )
    row = await cur.fetchone()
    if row is None:
        raise Invalid("only a model that learned from your experts is compared here")
    if row["state"] not in (None, "failed"):
        raise Conflict("it is compared already")
    await cur.execute("DELETE FROM nettrades_comparison WHERE name = %s", (name,))
    await cur.execute(
        "INSERT INTO nettrades_comparison (name, asked_by) VALUES (%s, %s)", (name, by)
    )
    await cur.execute(
        "INSERT INTO nettrades_comparison_answer (name, item_id, judge)"
        " SELECT l.name, i.item_id, i.answered_by FROM nettrades_learned_item l"
        " JOIN nettrades_review_item i USING (item_id)"
        f" WHERE l.name = %s AND NOT l.learned AND {learning.ALLOWED}"
        " ORDER BY random() LIMIT %s",
        (name, MOST),
    )
    if cur.rowcount < FEWEST_JUDGED:
        raise Conflict(
            f"only {cur.rowcount} questions are left to ask it, and at least"
            f" {FEWEST_JUDGED} are needed: train with more answers"
        )


async def _questions(cur, name: str, which: str) -> dict[str, str]:
    """What this model hasn't answered yet, without what was taken back."""
    await cur.execute(
        "SELECT a.item_id, i.question FROM nettrades_comparison_answer a"
        " JOIN nettrades_review_item i USING (item_id)"
        f" WHERE a.name = %s AND a.{which} IS NULL AND {learning.ALLOWED}"
        " ORDER BY a.item_id",
        (name,),
    )
    return {row["item_id"]: row["question"] for row in await cur.fetchall()}


async def questions(cur, name: str) -> dict[str, str]:
    """For the server's program, with the general ones."""
    general = {f"general-{n}": q for n, (q, _) in enumerate(GENERAL)}
    return general | await _questions(cur, name, "trained")


async def answered(cur, said: Any) -> bool:
    """The answers that the server brought. True when the job has to go on."""
    try:
        name, answers = said["name"], dict(said["answers"])
        general = [str(answers.pop(f"general-{n}")) for n in range(len(GENERAL))]
    except (KeyError, TypeError, ValueError):
        return False
    await cur.execute(
        "UPDATE nettrades_comparison SET state = 'coordinator', general = %s"
        " WHERE name = %s AND state = 'server'",
        (Jsonb({"trained": _knows(general)}), name),
    )
    if not cur.rowcount:
        return False
    await cur.executemany(
        "UPDATE nettrades_comparison_answer SET trained = %s"
        " WHERE name = %s AND item_id = %s",
        [(str(text)[:LONGEST], name, item) for item, text in answers.items()],
    )
    return True


async def not_answered(cur, report: dict, order: Optional[dict]) -> None:
    """The server has nothing more to do, and no answers came: it failed there."""
    work, asked = report["work"] or {}, order or {}
    if "ask" in (work.get("what"), asked.get("what")):
        return
    failed = report.get("failed") or {}
    why = failed.get("why") if failed.get("what") == "ask" else ""
    await cur.execute(
        "UPDATE nettrades_comparison SET state = 'failed', why = %s"
        " WHERE state = 'server'",
        (str(why or "It was stopped.")[:600],),
    )


# ── 2. The Coordinator asks the model in use ────────────────────────────────
async def _next(pool) -> Optional[dict]:
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT c.name, c.general, m.workspace_id FROM nettrades_comparison c"
            " JOIN nettrades_learned_model m USING (name)"
            " WHERE c.state = 'coordinator' ORDER BY c.asked_at LIMIT 1"
        )
        return await cur.fetchone()


async def _ask_the_one_in_use(pool, work: dict) -> None:
    name, workspace = work["name"], work["workspace_id"]
    model = placement.default_for(workspace)
    if not model or model == placement.AUTO:
        raise Conflict("No single model answers this workspace when nobody names one.")
    if model_rules.plain(model) == name:
        raise Conflict("The new model answers this workspace already.")
    state = {"model": model, "workspace_id": workspace}
    state["data_class"] = placement.NETWORK

    async def answer(question: str) -> str:
        await placement.people_first()
        return (await placement.ask(state, question, HOW))[:LONGEST]

    general = _knows([await answer(question) for question, _ in GENERAL])
    async with pool.connection() as conn:
        left = await _questions(conn.cursor(row_factory=dict_row), name, "in_use")
    for item, question in left.items():
        text = await answer(question)
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE nettrades_comparison_answer SET in_use = %s"
                " WHERE name = %s AND item_id = %s",
                (text, name, item),
            )
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "UPDATE nettrades_comparison SET state = 'experts', in_use = %s,"
            " general = general || %s WHERE name = %s AND state = 'coordinator'",
            (model, Jsonb({"in_use": general}), name),
        )
        await cur.execute(
            "SELECT judge, count(*) AS n FROM nettrades_comparison_answer"
            " WHERE name = %s GROUP BY judge",
            (name,),
        )
        for row in await cur.fetchall():
            await notifications.notify(
                cur,
                kind="review_asked",
                title="Which answer is better?",
                body="A model has learned from you and your colleagues. Please look at"
                f" {row['n']} pairs of answers to questions that you have answered.",
                link="/experts",
                principal_id=row["judge"],
            )


def _why(e: Exception) -> str:
    """For administrators; never what an engine wrote."""
    if isinstance(e, (Conflict, placement.NoPlacement, model_rules.NotAllowed)):
        return str(e)[:500]
    failure = engine_errors.of_client(e)
    if failure is not None:
        return f"The model in use gave no answer ({failure.why})."
    return f"The comparison stopped: {type(e).__name__}."


@jobs.job(
    "training.compare",
    "Asks the model in use what a new one was asked, to compare them",
    every=3600,
    timeout=RUN_SECONDS,
    wait_first=True,
)
async def compare_due(work: jobs.Work) -> None:
    async with work.pool.connection() as conn:  # texts of what was taken back
        await conn.execute(
            "DELETE FROM nettrades_comparison_answer a USING nettrades_review_item i"
            " WHERE i.item_id = a.item_id AND a.better IS NULL"
            f" AND ({learning.ALLOWED}) IS NOT TRUE"
        )
    while found := await _next(work.pool):
        try:
            await _ask_the_one_in_use(work.pool, found)
        except Exception as e:
            _logger.warning("comparison of %s: %s", found["name"], type(e).__name__)
            async with work.pool.connection() as conn:
                await conn.execute(
                    "UPDATE nettrades_comparison SET state = 'failed', why = %s"
                    " WHERE name = %s AND state = 'coordinator'",
                    (_why(e), found["name"]),
                )


# ── 3. The experts judge ────────────────────────────────────────────────────
_MINE = (
    " FROM nettrades_comparison_answer a JOIN nettrades_comparison c USING (name)"
    " JOIN nettrades_review_item i USING (item_id)"
    " WHERE c.state = 'experts' AND a.judge = %s AND a.better IS NULL"
    f" AND a.trained IS NOT NULL AND a.in_use IS NOT NULL AND {learning.ALLOWED}"
)


async def mine(pool, principal_id: str) -> dict:
    """What this expert can judge: how many, and the next ones. a and b are the two
    answers; nothing says which model wrote which."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute("SELECT count(*) AS n" + _MINE, (principal_id,))
        left = (await cur.fetchone())["n"]
        await cur.execute(
            "SELECT a.name, a.item_id, a.trained, a.in_use, a.trained_first,"
            " i.question, i.ai_answer, i.answer, i.verdict"
            + _MINE
            + " ORDER BY c.asked_at, a.item_id LIMIT 10",
            (principal_id,),
        )
        rows = await cur.fetchall()
    pairs = []
    for r in rows:
        both = (r["trained"], r["in_use"])
        a, b = both if r["trained_first"] else reversed(both)
        about = {"name": r["name"], "item_id": r["item_id"], "question": r["question"]}
        pairs.append({**about, "right": learning.right(r), "a": a, "b": b})
    return {"left": left, "pairs": pairs}


async def judge(pool, principal_id: str, name: str, item_id: str, better: str) -> None:
    """better: 'a', 'b', 'both' or 'neither' (both are wrong)."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT a.trained_first" + _MINE + " AND a.name = %s AND a.item_id = %s"
            " FOR UPDATE OF a",
            (principal_id, name, item_id),
        )
        row = await cur.fetchone()
        if row is None:
            raise Conflict("this pair isn't waiting for you any more")
        if better in ("a", "b"):
            better = "trained" if (better == "a") == row["trained_first"] else "in_use"
        await cur.execute(
            "UPDATE nettrades_comparison_answer SET better = %s, judged_at = now(),"
            " trained = '', in_use = '' WHERE name = %s AND item_id = %s",
            (better, name, item_id),
        )
        # Everybody is told once: by the one whose judgement was the last.
        await cur.execute(
            "SELECT 1 FROM nettrades_comparison WHERE name = %s FOR UPDATE", (name,)
        )
        found = (await all_of(cur))[name]
        if found["counts"]["open"] == 0:
            good = found["verdict"] == "better"
            await notifications.notify(
                cur,
                kind="training",
                title=(
                    "The new model is better" if good else "The comparison is complete"
                ),
                body=f"{name}: {found['counts']['trained']} of its answers were better,"
                f" {found['counts']['in_use']} were worse.",
                link="/admin?tab=training",
                roles=["admin"],
            )
