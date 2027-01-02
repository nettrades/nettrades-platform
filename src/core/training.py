# =============================================================================
# FILE: src/core/training.py
# PURPOSE:
#   Training a model with the organisation's own examples, from the screens
#   (#945), on the tables of migration 0084: install what trains, add files of
#   examples, train, stop and go on, and put the result among the models of the
#   server.
#
#   WHO DOES WHAT. The Coordinator runs in a container and has no way to the
#   server. scripts/training-console.py runs there and comes for the orders once
#   a minute, and every few seconds while there is work (server_orders.py). It
#   starts scripts/train.py, the same program as the command `nettrades train`.
#
#   THE EXAMPLES are kept here until somebody deletes them or the server takes
#   them for a training, where they are deleted with it. What is wrong with a
#   file is said at once (training_examples.py), and lines that seem to hold
#   something private are never stored.
#
#   NOTHING GOES IN FRONT OF PEOPLE BY ITSELF. A training ends with a file. An
#   administrator puts it among the models, compares it, and chooses it: for this
#   server, or for a cluster of several computers. With "folder" it comes there as
#   the folder that NVIDIA Dynamo loads in a data centre.
#
#   THE ANSWERS OF EXPERTS are a set of examples too (learning.py). Their texts
#   aren't copied here; they are read when the training starts.
#
#   THE SERVER'S OWN MODEL may be in the way: both need the graphics memory. It
#   is stopped only when the administrator says so with the order, and the server
#   starts it again at the end, whatever that end is.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import secrets
from typing import Any, Optional

from psycopg import errors
from psycopg.rows import dict_row

import comparison
import jobs
import learning
import notifications
import server_orders
import tenancy
import training_examples
from server_orders import Conflict, Invalid

ORDERS = (
    *("install", "uninstall", "start", "stop", "go_on", "delete"),
    *("ask", "offer", "folder"),  # what becomes of a complete training
)
SILENT_AFTER = dt.timedelta(minutes=15)
LINK = "/admin?tab=training"
MAX_TEXT = 8 * 1024 * 1024  # one file of examples
MAX_FILES = 50
MAX_REPORT = 4 * 1024 * 1024  # a report with what a model answered
MAX_FILE_NAME = 100
# What can be set, and from where to where. scripts/train.py knows the meaning.
NUMBERS = {
    "epochs": (1, 100),
    "batch": (1, 32),
    "rank": (4, 128),
    "length": (128, 32768),
}
RATES = (0.000001, 0.01)
_desk = server_orders.Desk("nettrades_training")


def _is_report(report: dict) -> bool:
    work = report["work"]
    return (
        isinstance(report["installed"], bool)
        and isinstance(report["why_not"], str)
        and all(isinstance(m["id"], str) for m in report["models"])
        and all(
            isinstance(t["name"], str) and isinstance(t["state"], str)
            for t in report["trainings"]
        )
        and (work is None or isinstance(work["what"], str))
    )


def read_report(raw: bytes) -> dict:
    return server_orders.read_report(
        raw, "training-console.py", _is_report, most=MAX_REPORT
    )


# ── The examples ────────────────────────────────────────────────────────────
async def _files(cur) -> list[dict]:
    await cur.execute(
        "SELECT id, name, good, twice, private, workspace_id, added_by, added_at,"
        " content = '' AS experts FROM nettrades_training_examples ORDER BY added_at DESC, id"
    )
    return await cur.fetchall()


async def _workspaces(cur) -> list[dict]:
    """Whom a file can be for."""
    await cur.execute(
        "SELECT workspace_id, name FROM nettrades_workspace"
        " WHERE archived_at IS NULL ORDER BY name, workspace_id"
    )
    return await cur.fetchall()


def _file_name(name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= MAX_FILE_NAME or not name.isprintable():
        raise Invalid(f"the name must be 1 to {MAX_FILE_NAME} characters")
    return name


async def add_examples(
    pool, name: str, text: str, workspace_id: Optional[str], *, added_by: str
) -> dict:
    """Keeps a file of examples. Says what was left out of it. workspace_id: whose
    people may use what learns from it, because a model can repeat its examples;
    None: everybody in the organisation."""
    name = _file_name(name)
    if "\0" in text or len(text.encode("utf-8", "replace")) > MAX_TEXT:
        raise Invalid(f"a file of examples is a text of at most {MAX_TEXT >> 20} MB")
    try:
        found = training_examples.read(text)
    except training_examples.Wrong as e:
        raise Invalid(str(e)) from None
    if len(found.good) < training_examples.FEWEST:
        left = len(found.private)
        raise Invalid(
            f"{len(found.good)} examples can be used, and at least"
            f" {training_examples.FEWEST} are needed; some hundreds are better"
            + (f". {left} seem to hold something private" if left else "")
        )
    counts = (len(found.good), found.twice, len(found.private))
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        key = await _new_file(
            cur, name, "\n".join(found.good), *counts, workspace_id, added_by
        )
        detail = {"examples": counts[0], "private_left_out": counts[2]}
        detail["workspace_id"] = workspace_id
        await _desk.record(cur, "add_examples", name, detail, added_by)
    return {"id": key, "good": counts[0], "twice": counts[1], "private": counts[2]}


async def _new_file(cur, name, content, good, twice, private, workspace_id, by) -> str:
    await _desk.row(cur, lock=True)  # one after another, so the limit holds
    if len(await _files(cur)) >= MAX_FILES:
        raise Conflict(f"there are {MAX_FILES} files already; delete one first")
    key = f"trx_{secrets.token_hex(8)}"
    try:
        await cur.execute(
            "INSERT INTO nettrades_training_examples (id, name, content, good, twice,"
            " private, workspace_id, added_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (key, name, content, good, twice, private, workspace_id, by),
        )
    except errors.UniqueViolation:
        raise Conflict("there is a file with this name already") from None
    except errors.ForeignKeyViolation:
        raise Invalid("there is no workspace with this id") from None
    return key


async def add_set(
    pool, workspace_id: str, name: str, *, agreed: bool, added_by: str
) -> dict:
    """The answers of experts as examples (learning.py), without their texts."""
    name = _file_name(name)
    if not agreed:
        raise Invalid("confirm that everybody in this workspace may know these answers")
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        key = await _new_file(cur, name, "", 1, 0, 0, workspace_id, added_by)
        found = await learning.fill(cur, key, workspace_id)
        left = found.left_out
        counts = (len(found.learn), left.get("twice", 0), left.get("private", 0))
        await cur.execute(
            "UPDATE nettrades_training_examples SET good = %s, twice = %s,"
            " private = %s WHERE id = %s",
            (*counts, key),
        )
        detail = {"workspace_id": workspace_id, "examples": counts[0]}
        await _desk.record(cur, "add_expert_answers", name, detail, added_by)
    kept_back = len(found.keep_back)
    return {"id": key, "good": counts[0], "kept_back": kept_back, "left_out": left}


async def delete_examples(pool, key: str, *, deleted_by: str) -> bool:
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.row(cur, lock=True)
        if row["asked"] and row["asked"].get("examples") == key:
            raise Conflict("the server comes for them now; take the order back first")
        await cur.execute(
            "DELETE FROM nettrades_training_examples WHERE id = %s RETURNING name",
            (key,),
        )
        gone = await cur.fetchone()
        if gone:
            await _desk.record(cur, "delete_examples", gone["name"], {}, deleted_by)
    return gone is not None


# ── The screen ──────────────────────────────────────────────────────────────
async def overview(pool, may_change: bool) -> dict:
    """Everything the screen shows. Who may only look doesn't need the names of the
    workspaces, and doesn't get them."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        row, files = await _desk.row(cur), await _files(cur)
        learned = await learning.learned(cur)
        comparisons = await comparison.all_of(cur)
        workspaces = await _workspaces(cur) if may_change else []
    names = await tenancy.names_of(pool, {f["added_by"] for f in files})
    for f in files:
        f["added_by"] = names.get(f["added_by"]) or f["added_by"]
        f["added_at"] = f["added_at"].isoformat()
    at, now = row["reported_at"], dt.datetime.now(dt.timezone.utc)
    return {
        "server": row["report"] is not None,
        "silent": at is not None and now - at > SILENT_AFTER,
        "reported_at": at and at.isoformat(),
        "report": row["report"],
        "result": row["result"],
        "asked": await server_orders.shown(pool, row, "name", "model"),
        "examples": files,
        "workspaces": workspaces,
        # Models of one workspace, and how many answers of experts that they learned
        # from were taken back since.
        "learned": learned,
        # Each of them against the model in use (comparison.py).
        "comparisons": comparisons,
    }


def _settings(said: dict) -> dict:
    """How it is trained, checked. What isn't said, scripts/train.py chooses."""
    chosen: dict[str, Any] = {}
    for key, (least, most) in NUMBERS.items():
        if (value := said.get(key)) is not None:
            if not isinstance(value, int) or not least <= value <= most:
                raise Invalid(f"{key} must be a number from {least} to {most}")
            chosen[key] = value
    if (rate := said.get("rate")) is not None:
        if not RATES[0] <= rate <= RATES[1]:
            raise Invalid(f"rate must be from {RATES[0]:f} to {RATES[1]}")
        chosen["rate"] = rate
    for key in ("on_processor", "stop_model"):
        if said.get(key):
            chosen[key] = True
    return chosen


def _why_not(report: dict, what: str, name: Optional[str], said: dict) -> str:
    """Why the order can't be done now, or nothing."""
    work = report["work"]
    there = {t["name"]: t for t in report["trainings"]}
    if what == "stop":
        return "" if work else "nothing is going on"
    if work:
        return "the server is at work already; wait, or stop it"
    if what == "install":
        if report["installed"]:
            return "it is installed already"
        return report["why_not"]
    if what == "uninstall":
        return "" if report["installed"] else "it isn't installed"
    if what in ("go_on", "delete", "ask", "offer", "folder"):
        if name not in there:
            raise Invalid("there is no training with this name")
        state = there[name]["state"]
        if what == "delete":
            return ""
        if what == "offer" and there[name].get("offered"):
            return "it is among the models already"
        if what == "folder" and there[name].get("folder"):
            return "the folder is there already"
        uses = what in ("ask", "offer", "folder")
        if uses != (state == "complete"):
            return "it isn't complete" if uses else "it is complete already"
        if what == "offer":
            return ""  # this needs nothing of what trains models
    if not report["installed"]:
        return "what trains models isn't installed yet"
    if what == "start":
        if not training_examples.is_name(name):
            raise Invalid("the name may have small letters, digits, dots, - and _ only")
        if said.get("model") not in [m["id"] for m in report["models"]]:
            raise Invalid("this model isn't in the list")
        if name in there:
            return "there is a training with this name already"
    return ""


async def ask(pool, what: Any, said: dict, *, changed_by: str) -> None:
    """The order for the server's next visit. said: what the screen sent."""
    if what not in ORDERS:
        raise Invalid("what must be one of: " + ", ".join(ORDERS))
    name = said.get("name")
    order: dict[str, Any] = {"id": secrets.token_hex(8), "what": what}
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.row(cur, lock=True)
        if row["report"] is None:
            raise Conflict("the training program of the server hasn't come yet")
        if row["asked"]:
            raise Conflict("the server has an order already")
        if why := _why_not(row["report"], what, name, said):
            raise Conflict(why)
        if what == "start" and name in await learning.learned(cur):
            raise Conflict("a model with this name belongs to a workspace already")
        if what in ("go_on", "ask", "offer", "folder"):
            known = await learning.learned(cur)
            if back := known.get(name):
                raise Conflict(
                    f"{back} of the answers that it learned from were taken back:"
                    " train a new one"
                )
            if what in ("offer", "folder") and name in known:
                await comparison.refuse_unless_better(cur, name)
            if what == "ask":
                await comparison.begin(cur, name, changed_by)
        if what in ("start", "go_on", "delete", "ask", "offer", "folder"):
            order["name"] = name
        detail: dict[str, Any] = {}
        if what == "start":
            await cur.execute(
                "SELECT name, good FROM nettrades_training_examples WHERE id = %s",
                (said.get("examples"),),
            )
            file = await cur.fetchone()
            if not file:
                raise Invalid("there is no file of examples with this id")
            order |= {"model": said["model"], "examples": said["examples"]}
            order |= _settings(said)
            detail = {k: v for k, v in order.items() if k not in ("id", "what", "name")}
            detail |= {"examples": file["name"], "number": file["good"]}
        elif what == "go_on" and said.get("stop_model"):
            order["stop_model"] = detail["stop_model"] = True
        await _desk.ask(cur, order, changed_by)
        await _desk.record(cur, what, name or "program", detail, changed_by)


async def take_back(pool, *, changed_by: str) -> None:
    """Takes back an order that the server hasn't come for."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.row(cur, lock=True)
        if not row["asked"]:
            raise Conflict("there is no order")
        await _desk.record(cur, "take_back", row["asked"]["what"], {}, changed_by)
        await _desk.done(cur)


# ── The server's visits ─────────────────────────────────────────────────────
async def _tell(cur, before: Optional[dict], report: dict) -> None:
    """A training takes hours: the administrators hear once how it ended."""
    was = {t["name"]: t["state"] for t in (before or {}).get("trainings", [])}
    for t in report["trainings"]:
        if t["state"] not in ("complete", "failed") or was.get(t["name"]) != "runs":
            continue
        good = t["state"] == "complete"
        await notifications.notify(
            cur,
            kind="training",
            severity="info" if good else "warning",
            title="A model is trained" if good else "A training failed",
            body=t["name"][:200],
            link=LINK,
            roles=["admin"],
        )


async def exchange(pool, report: dict) -> dict:
    """Keeps the server's report, and returns its order with the examples."""
    result, answers = report.pop("result", None), report.pop("answers", None)
    goes_on = False
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.came(cur, report)
        if result and row["asked"] and row["asked"]["id"] == result.get("id"):
            await _desk.result(cur, result)
            await _desk.done(cur)
        await _tell(cur, row["report"], report)
        if answers:
            goes_on = await comparison.answered(cur, answers)
        order = await _desk.order(cur)
        await comparison.not_answered(cur, report, order)
        if order and order["what"] == "start":
            order = await _with_examples(cur, order)
        elif order and order["what"] == "ask":
            questions = await comparison.questions(cur, order["name"])
            order = {**order, "questions": questions}
    if goes_on:
        await jobs.run_now(pool, "training.compare")
    return {"order": order}


async def _with_examples(cur, order: dict) -> Optional[dict]:
    """The order with the texts. An order that can't be done any more, because the
    answers of experts were taken back in the meantime, ends here."""
    await cur.execute(
        "SELECT content, workspace_id FROM nettrades_training_examples WHERE id = %s",
        (order["examples"],),
    )
    file = await cur.fetchone()
    text = file["content"]
    if text and file["workspace_id"]:  # a file that is for one workspace
        await learning.belongs(cur, order["examples"], order["name"])
    elif not text:  # the answers of experts are put together only now
        text = await learning.compose(cur, order["examples"], order["name"])
        if text is None:
            why = (
                "Too many of these answers were taken back, or learning from experts"
                " was turned off."
            )
            told = {k: order.get(k) for k in ("id", "what", "name")}
            await _desk.result(cur, {**told, "ok": False, "why": why})
            await _desk.done(cur)
            return None
    return {**order, "examples": text}
