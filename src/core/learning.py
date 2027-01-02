# =============================================================================
# FILE: src/core/learning.py
# PURPOSE:
#   Learning from the answers of the organisation's experts (#239, ADR-039), on the
#   tables of migration 0085. The circle:
#
#     somebody asks -> the AI answers -> an expert approves or corrects it
#     (reviews.py) -> who asked allows learning from it -> it becomes an example
#     -> a model is trained (training.py) -> it is asked questions that it hasn't
#     learned -> a person decides -> it answers, and is rated and corrected again
#
#   WHAT IS LEARNED. The question, and the answer that an expert wrote or approved.
#   Never a rating alone: that says that somebody was pleased, not that the answer
#   was right, and a model that learns from it learns to please.
#
#   ONLY WHAT EVERYBODY ALLOWS:
#     - the administrator has turned the setting learning.experts on. What was asked
#       before that isn't used;
#     - who asked has said yes to training, for this question;
#     - neither they nor the expert objects;
#     - it isn't marked as sensitive personal data, and nothing in it looks like a
#       key, a password or a number of a person (private_text.py).
#     - it was answered some days ago (learning.wait_days). Until then both have time
#       to think again, as the European data protection board recommends (opinion
#       28/2024, paragraph 102).
#   At most MOST_OF_ONE questions of one person are in a set, so that nobody can
#   steer a model by asking a lot.
#
#   NO COPY. A set keeps which answers belong to it, not their texts. compose() reads
#   them when a training starts, and looks again at who allows it. So what is taken
#   back or deleted is gone from every set at once. A model that learned from it
#   before can't be put among the models any more (learned()).
#
#   NEVER ASKED AND LEARNED. A part of the questions is kept back to ask the new
#   model. Which ones depends on the question alone (part_of), so the same question
#   is never on both sides, whoever asks it and however often.
#
#   ONE WORKSPACE. A model can repeat what it learned, to everybody who uses it. So
#   a set is of one workspace, the administrator confirms that its people may know
#   these answers (agreed), and the Coordinator lets nobody else ask the model
#   (model_rules.py, which knows it by its name). A file that an administrator adds
#   says the same: for one workspace, or for everybody (training.add_examples).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
from collections import Counter
from typing import Iterable, NamedTuple, Optional

from psycopg.rows import dict_row

import private_text
import settings
import training_examples
from server_orders import Conflict

MOST_OF_ONE = 100  # questions of one person in a set
KEPT_BACK = 20  # that the experts can compare at least (comparison.py)
MOST = 5000  # in a set, the newest ones
LONGEST = 20_000  # characters of a question and its answer: no model reads more

# Whether an answer may be learned from now. Without what was asked too early.
ALLOWED = (
    "i.state = 'answered' AND i.training_consent AND i.objected_at IS NULL"
    " AND i.expert_objected_at IS NULL AND NOT i.special_category"
)


# And for a new set: asked after the setting was turned on, and not too fresh. The
# two values are those of since() and wait_days().
READY = (
    f"{ALLOWED} AND i.created_at >= %s"
    " AND i.answered_at <= now() - make_interval(days => %s)"
)


class Found(NamedTuple):
    learn: list[str]  # the items to learn from
    keep_back: list[str]  # and those to ask the new model
    left_out: dict[str, int]  # why, and how many


def right(item: dict) -> str:
    """The right answer. An expert who approves may add something to it."""
    approved = item["verdict"] == "approve"
    said = [item["ai_answer"] if approved else "", item["answer"]]
    return "\n\n".join(filter(None, said))


def _line(item: dict) -> str:
    said = [
        {"role": "user", "content": item["question"]},
        {"role": "assistant", "content": right(item)},
    ]
    return json.dumps({"messages": said}, ensure_ascii=False)


def choose(items: Iterable[dict]) -> Found:
    """Which of these answers can be used, the newest first."""
    learn, keep_back, left_out = [], [], Counter()
    seen, of = set(), Counter()
    for item in items:
        key = training_examples.question(item["question"])
        text = f"{item['question']}\n{right(item)}"
        if private_text.kinds(text):
            left_out["private"] += 1
        elif len(text) > LONGEST:
            left_out["long"] += 1
        elif key in seen:  # the newest answer counts
            left_out["twice"] += 1
        elif of[item["asked_by"]] >= MOST_OF_ONE:
            left_out["one_person"] += 1
        else:
            seen.add(key)
            of[item["asked_by"]] += 1
            back = training_examples.part_of(item["question"]) == "holdout"
            (keep_back if back else learn).append(item["item_id"])
    return Found(learn, keep_back, dict(left_out))


async def since(cur) -> Optional[object]:
    """When the setting was turned on, or None when it is off."""
    if not await settings.value_on(cur.connection, "learning.experts"):
        return None
    await cur.execute(
        "SELECT max(changed_at) AS at FROM nettrades_setting_change"
        " WHERE key = 'learning.experts' AND value = '1' AND previous <> '1'"
    )
    return (await cur.fetchone())["at"]


async def wait_days(cur) -> int:
    return await settings.value_on(cur.connection, "learning.wait_days")


async def _usable(cur, workspace_id: str) -> Found:
    began = await since(cur)
    if began is None:
        raise Conflict("learning from the answers of experts is turned off")
    await cur.execute(
        "SELECT i.item_id, i.asked_by, i.question, i.ai_answer, i.answer, i.verdict"
        f" FROM nettrades_review_item i WHERE {READY} AND i.workspace_id = %s"
        " ORDER BY i.answered_at DESC LIMIT %s",
        (began, await wait_days(cur), workspace_id, MOST),
    )
    return choose(await cur.fetchall())


async def workspaces(pool) -> dict:
    """Where there are answers that may be learned from, and how many. What is twice
    or looks private is still among them: fill() leaves it out."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        began = await since(cur)
        if began is None:
            return {"on": False, "workspaces": []}
        await cur.execute(
            "SELECT w.workspace_id, w.name, count(*) AS answers"
            " FROM nettrades_review_item i JOIN nettrades_workspace w"
            f" USING (workspace_id) WHERE {READY}"
            " AND w.archived_at IS NULL GROUP BY w.workspace_id, w.name"
            " ORDER BY answers DESC, lower(w.name) LIMIT 200",
            (began, await wait_days(cur)),
        )
        return {"on": True, "workspaces": await cur.fetchall()}


async def fill(cur, examples_id: str, workspace_id: str) -> Found:
    """Puts them into a new set. The caller has made its row."""
    found = await _usable(cur, workspace_id)
    if len(found.keep_back) < KEPT_BACK:
        answers = len(found.learn) + len(found.keep_back)
        raise Conflict(
            f"{answers} answers of experts can be used, and about"
            f" {round(KEPT_BACK / training_examples.HOLDOUT)} are needed: some hundreds"
            f" teach a model something, and {KEPT_BACK} are kept back to compare it"
        )
    await cur.executemany(
        "INSERT INTO nettrades_training_example_item (examples_id, item_id, learned)"
        " VALUES (%s, %s, %s)",
        [(examples_id, i, True) for i in found.learn]
        + [(examples_id, i, False) for i in found.keep_back],
    )
    return found


async def belongs(cur, examples_id: str, training: str) -> None:
    """The model of this training is only for the workspace of its examples.
    model_rules.py checks that whenever somebody asks a model."""
    await cur.execute(
        "INSERT INTO nettrades_learned_model (name, workspace_id, experts)"
        " SELECT %s, workspace_id, content = '' FROM nettrades_training_examples WHERE id = %s"
        " ON CONFLICT (name) DO NOTHING",  # the server asks for an order again
        (training, examples_id),
    )


async def compose(cur, examples_id: str, training: str) -> Optional[str]:
    """The examples of a set as they are now, one in each line, and a note of what
    this training learns from. None when it was turned off, or too many were taken
    back."""
    if await since(cur) is None:
        return None
    await cur.execute(
        "SELECT i.item_id, i.question, i.ai_answer, i.answer, i.verdict, e.learned"
        " FROM nettrades_training_example_item e"
        " JOIN nettrades_review_item i USING (item_id)"
        f" WHERE e.examples_id = %s AND {ALLOWED}"
        " ORDER BY i.item_id",
        (examples_id,),
    )
    items = await cur.fetchall()
    lines = [_line(i) for i in items if i["learned"]]
    if len(lines) < training_examples.FEWEST:
        return None
    await belongs(cur, examples_id, training)
    await cur.execute("DELETE FROM nettrades_learned_item WHERE name = %s", (training,))
    await cur.executemany(
        "INSERT INTO nettrades_learned_item (name, item_id, learned)"
        " VALUES (%s, %s, %s)",
        [(training, i["item_id"], i["learned"]) for i in items],
    )
    return "\n".join(lines)


async def taken(cur, name: str) -> bool:
    """Whether a model with this name belongs to a workspace, or did once."""
    await cur.execute("SELECT 1 FROM nettrades_learned_model WHERE name = %s", (name,))
    return await cur.fetchone() is not None


async def learned(cur) -> dict[str, int]:
    """The models that learned from experts, by name, and how many of the answers
    that each learned from may not be learned from any more. Names stay after a
    training is deleted, because its model can be somewhere else."""
    await cur.execute(
        "SELECT m.name, count(i.item_id) AS back FROM nettrades_learned_model m"
        " LEFT JOIN nettrades_learned_item l"
        " ON l.name = m.name AND l.learned"
        " LEFT JOIN nettrades_review_item i ON i.item_id = l.item_id"
        f" AND ({ALLOWED}) IS NOT TRUE WHERE m.experts GROUP BY m.name"
    )
    return {row["name"]: row["back"] for row in await cur.fetchall()}
