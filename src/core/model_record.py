# =============================================================================
# FILE: src/core/model_record.py
# PURPOSE:
#   What a model is that the organisation has trained, on one page (#239): what it
#   was made from, who decided what and when, what was kept out, and how it compares
#   with the one before. An organisation has to be able to show that, to its data
#   protection officer, an auditor or an authority, also when the training itself
#   was deleted. Research calls such a page a model card.
#
#   It is put together from what was recorded while it happened (training.py,
#   learning.py, comparison.py), each time that somebody asks for it. So it can't be
#   forgotten or out of date, and there is no second copy to look after. What the
#   platform can't know is a list of questions at the end: only people can answer
#   them.
#
#   WHICH RULES ARE BEHIND IT. Opinion 28/2024 of the European data protection board
#   names what the records of a model should hold (paragraph 58) and recommends model
#   cards (103). The guidelines of the European Commission for general-purpose models
#   count whoever changes a model as its provider only when the change takes more than
#   a third of the computing of the original training. A training here takes far less,
#   and the page has the numbers to show it. This is no legal advice, and the page
#   says so.
#
#   Numbers and names only, never a text that somebody wrote.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

from typing import Any, Optional

from psycopg.rows import dict_row

import comparison
import learning
import tenancy

# The steps of a training in nettrades_training_change, as the page calls them.
STEPS = {
    "start": "Training ordered",
    "go_on": "Training continued",
    "stop": "Training stopped",
    "ask": "Comparison ordered",
    "offer": "Put among the models",
    "folder": "Made for a data centre",
    "delete": "Training deleted",
}
SETTINGS = {  # what was chosen, when somebody chose it
    "epochs": "Times that all examples were read",
    "batch": "Examples at the same time",
    "rank": "Rank of the adapter",
    "length": "Longest example, in tokens",
    "rate": "Learning rate",
}
KEPT_OUT = """- Lines that look like a key, a password, an e-mail address or a number of a person
  were left out before the training. Names of people aren't found by this check.
- The training had no network connection, and ran on the organisation's own computer."""
KEPT_OUT_EXPERTS = """- Every question whose person didn't allow it, or that they or the expert objected to.
- Everything that was marked as sensitive personal data.
- At most {most} questions of one person were used.
- The texts were deleted from the folder of the training when it was complete."""
QUESTIONS = """These can't be seen from here. Write them down before people use the model:

1. What is the model for, and what must it not be used for?
2. What is the legal basis for training with these texts? For a legitimate interest:
   where is the balancing of interests?
3. Is a data protection impact assessment needed? If not, who decided that, and why?
4. What did the data protection officer say?
5. How were the people told whose texts were used? Was the works council asked, where
   there is one?
6. Does the use fall under a stricter rule, for example because it decides about
   people?"""


def _cell(value: Any) -> str:
    """One cell of a table: what people typed can't add columns or markup."""
    text = " ".join(str(value).split())
    for mark in "\\`*_[]<>|":
        text = text.replace(mark, f"\\{mark}")
    return text


def _table(rows: list[tuple]) -> str:
    """The first row is the head."""
    lines = ["| " + " | ".join(map(_cell, row)) + " |" for row in rows]
    return "\n".join([lines[0], "|" + "---|" * len(rows[0]), *lines[1:]])


def _when(at) -> str:
    return at.strftime("%Y-%m-%d %H:%M UTC")


async def _read(pool, name: str) -> Optional[dict]:
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT action, detail, changed_by,"
            " changed_at AT TIME ZONE 'UTC' AS at FROM nettrades_training_change"
            " WHERE target = %s AND action = ANY(%s) ORDER BY changed_at, id",
            (name, list(STEPS)),
        )
        steps = await cur.fetchall()
        if not steps:
            return None
        await cur.execute(
            "SELECT w.name AS workspace, m.experts,"
            " count(*) FILTER (WHERE l.learned) AS learned,"
            " count(*) FILTER (WHERE NOT l.learned) AS kept_back"
            " FROM nettrades_learned_model m"
            " JOIN nettrades_workspace w USING (workspace_id)"
            " LEFT JOIN nettrades_learned_item l ON l.name = m.name"
            " WHERE m.name = %s GROUP BY w.name, m.experts",
            (name,),
        )
        belongs = await cur.fetchone()
        back = (await learning.learned(cur)).get(name, 0)
        compared = (await comparison.all_of(cur)).get(name)
        await cur.execute("SELECT report FROM nettrades_training")
        report = (await cur.fetchone())["report"] or {}
    names = await tenancy.names_of(pool, {s["changed_by"] for s in steps})
    for step in steps:
        by = step["changed_by"]
        itself = "the platform by itself" if by == "system" else by
        step["by"] = names.get(by) or itself
    return {
        "steps": steps,
        "belongs": belongs and {**belongs, "back": back},
        "compared": compared,
        "report": report,
    }


def _made_from(name: str, found: dict) -> str:
    # The last start counts: a name can be used again after a training was deleted.
    start = [s["detail"] for s in found["steps"] if s["action"] == "start"][-1]
    known = {m["id"]: m for m in found["report"].get("models", [])}
    base = known.get(start.get("model"), {})
    there = {t["name"]: t for t in found["report"].get("trainings", [])}.get(name, {})
    progress = there.get("progress") or {}
    rows = [
        ("", ""),
        ("Made from", f"{base.get('name', start.get('model'))} ({start.get('model')})"),
        ("Licence of that model", base.get("licence", "see where it is from")),
        ("Examples", f"{start.get('examples')}: {start.get('number')}"),
        *((said, start[key]) for key, said in SETTINGS.items() if key in start),
    ]
    if progress.get("steps"):
        rows.append(("Steps", f"{progress['step']} of {progress['steps']}"))
    if progress.get("flops"):
        less = 1e23 / 3 / progress["flops"]
        said = f"{progress['flops']:.1e} operations."
        rows.append(("Computing", f"{said} A third of 10^23 is {less:,.0f} times that"))
    return _table(rows)


def _compared(found: Optional[dict]) -> str:
    if not found or found["state"] != "experts":
        return "It wasn't compared with the model in use on this platform."
    said = {
        "better": "The new model is better.",
        "not_better": "The new model isn't clearly better.",
        "forgot": "The new model has lost what it knew before.",
        "open": "The experts aren't ready yet.",
    }
    counts = found["counts"]
    rows = [
        ("Answers, judged without knowing which model wrote them", "Number"),
        ("The new model's was better", counts["trained"]),
        (f"That of {found['in_use']} was better", counts["in_use"]),
        ("Both were good", counts["both"]),
        ("Both were wrong", counts["neither"]),
        ("Not judged yet", counts["open"]),
    ]
    return f"{said[found['verdict']]}\n\n{_table(rows)}"


async def page(pool, name: str) -> Optional[str]:
    """The record as Markdown, or None when nothing is known by this name."""
    found = await _read(pool, name)
    if found is None:
        return None
    belongs, out = found["belongs"], KEPT_OUT
    experts = belongs if belongs and belongs["experts"] else None
    parts = [f"# Record of the model {_cell(name)}"]
    parts.append(
        "Put together by NETTRADES from what was recorded while it happened. It has no"
        " texts of people. It is no legal advice."
    )
    parts += ["## What it was made from", _made_from(name, found)]
    if belongs:
        parts.append(
            f"Only people of the workspace {_cell(belongs['workspace'])} can ask it,"
            " because a model can repeat what it learned from."
        )
    if experts:
        out += "\n" + KEPT_OUT_EXPERTS.format(most=learning.MOST_OF_ONE)
        parts.append(
            f"It learned from {experts['learned']} answers of the experts of the"
            f" workspace {_cell(experts['workspace'])}. {experts['kept_back']} were kept"
            " back to ask it what it had never seen."
        )
        if experts["back"]:
            parts.append(
                f"**{experts['back']} of these answers may not be used any more.** The"
                " platform doesn't offer this model any more. Train a new one without"
                " them, and delete this one everywhere."
            )
    parts += ["## What was kept out", out]
    parts += ["## Compared with the model before", _compared(found["compared"])]
    steps = [(_when(s["at"]), STEPS[s["action"]], s["by"]) for s in found["steps"]]
    parts += ["## Who did what", _table([("When", "What", "Who"), *steps])]
    parts += ["## What people have to answer", QUESTIONS]
    return "\n\n".join(parts) + "\n"
