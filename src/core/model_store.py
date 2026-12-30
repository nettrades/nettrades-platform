# =============================================================================
# FILE: src/core/model_store.py
# PURPOSE:
#   The models on the Coordinator's server, for its administrator (#617), on the
#   tables of migration 0051: which are there, download one of the Launcher's
#   catalogue or one found on Hugging Face, pause it and go on, delete one, and
#   choose the model that the speech service uses (#779,
#   deploy/docker/speech-models.json).
#
#   WHO DOES WHAT. The Coordinator can only read the models.
#   scripts/model-console.py runs on the server and comes for the orders
#   (server_orders.py). While it downloads, it comes every few seconds. The
#   catalogue comes with its report, so there is one, launcher/model-catalog.json.
#
#   100% SOVEREIGN AI. Nothing is downloaded unless an administrator asks for it
#   here, and it is recorded who did. The same goes for a search: its words go
#   to Hugging Face, from the server's program, once for each time that somebody
#   presses Search.
#
#   DELETING. A model that a cluster or an engine of the server is set to is not
#   deleted. That is looked at twice: when it is asked for, and when the server
#   takes the order with it.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import re
import secrets
from typing import Any, Optional

from psycopg.rows import dict_row

import notifications
import server_orders
from server_orders import Conflict, Invalid

ORDERS = ("search", "files", "get", "pause", "go_on", "cancel", "delete", "speech")
_PART = r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}"
REPO = re.compile(f"{_PART}/{_PART}")
# A file of a repository, as in scripts/model-console.py.
FOUND = re.compile(rf"{_PART}/{_PART}/([A-Za-z0-9][A-Za-z0-9._-]{{0,200}}\.gguf)")
MAX_WORDS = 100
SILENT_AFTER = dt.timedelta(minutes=15)
LINK = "/admin?tab=store"
_desk = server_orders.Desk("nettrades_model_store")


def _is_report(report: dict) -> bool:
    going = report["download"]
    return (
        all(
            isinstance(m["file"], str) and isinstance(m["used_by"], list)
            for m in report["models"]
        )
        and all(
            isinstance(m["id"], str) and isinstance(m["file"], str)
            for m in report["catalogue"]
        )
        and (going is None or isinstance(going["state"], str))
        and isinstance(report["speech"]["on"], bool)
        and all(isinstance(m["id"], str) for m in report["speech"]["models"])
    )


def read_report(raw: bytes) -> dict:
    return server_orders.read_report(raw, "model-console.py", _is_report)


async def _clusters(cur) -> dict[str, str]:
    """The clusters that are set to a file: {file: names}."""
    await cur.execute(
        "SELECT model_file, string_agg(name, ', ' ORDER BY name) AS names"
        " FROM nettrades_rpc_cluster WHERE model_file <> '' GROUP BY model_file"
    )
    return {row["model_file"]: row["names"] for row in await cur.fetchall()}


def _report(row: dict) -> Optional[dict]:
    """The server's last report. One from before an update can lack a part; the
    next one comes within a minute."""
    report = row["report"]
    return report if report and "speech" in report else None


def _of(report: Optional[dict], file: Any) -> Optional[dict]:
    models = (report or {}).get("models", [])
    return next((m for m in models if m["file"] == file), None)


async def report(pool) -> Optional[dict]:
    """What the server said last about its models."""
    async with pool.connection() as conn:
        return (await _desk.row(conn.cursor(row_factory=dict_row)))["report"]


async def overview(pool) -> dict:
    """Everything the screen shows."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        row, clusters = await _desk.row(cur), await _clusters(cur)
    report, at = _report(row), row["reported_at"]
    for model in (report or {}).get("models", []):
        model["cluster"] = clusters.get(model["file"])
    now = dt.datetime.now(dt.timezone.utc)
    return {
        "server": report is not None,
        "silent": at is not None and now - at > SILENT_AFTER,
        "reported_at": at and at.isoformat(),
        "report": report,
        "result": row["result"],
        "asked": await server_orders.shown(pool, row, "model", "words"),
    }


def _why_not(report: dict, what: str, model: Any, clusters: dict) -> str:
    """Why the order can't be done now, or nothing."""
    going = report["download"]
    if what == "search":
        if model is not None:
            raise Invalid("search needs words and no model")
    elif what == "files":
        if not isinstance(model, str) or not REPO.fullmatch(model):
            raise Invalid("model must be a repository, such as owner/name")
    elif what == "get":
        known = next((m for m in report["catalogue"] if m["id"] == model), None)
        found = FOUND.fullmatch(model) if isinstance(model, str) else None
        if known is None and found is None:
            raise Invalid("this is no model of the catalogue and no file of a search")
        if going:
            return "one model is downloaded at a time"
        if _of(report, known["file"] if known else found[1]):
            return "a model with this file name is on the server already"
    elif what == "speech":
        speech = report["speech"]
        if model not in [m["id"] for m in speech["models"]]:
            raise Invalid("this model isn't in the list")
        if going:
            return "one model is downloaded at a time"
        if not speech["on"]:
            return "speech to text is turned off on the server"
        if model == speech["model"]:
            return "the speech service uses this model already"
    elif what == "delete":
        there = _of(report, model)
        if there is None:
            raise Invalid("this model isn't on the server")
        if model in clusters:
            return f"it is the model of a cluster: {clusters[model]}"
        if there["used_by"]:
            return "an engine of the server loads it at its start"
    else:
        if model is not None:
            raise Invalid(f"{what} needs no model")
        if not going:
            return "nothing is being downloaded"
        if going["state"] == "starts":
            return "its files are here, and the speech service starts with them"
        if what == "pause" and going["state"] != "runs":
            return "the download has stopped already"
        if what == "go_on" and going["state"] == "runs":
            return "the download is going on already"
    return ""


def _words(what: str, words: Any) -> dict:
    if what != "search":
        if words is not None:
            raise Invalid(f"{what} needs no words")
        return {}
    words = " ".join(words.split()) if isinstance(words, str) else ""
    if not 1 <= len(words) <= MAX_WORDS or not words.isprintable():
        raise Invalid(f"words must be 1 to {MAX_WORDS} characters")
    return {"words": words}


async def ask(
    pool, what: Any, *, model: Any = None, words: Any = None, changed_by: str
) -> None:
    """The order for the server's next visit."""
    if what not in ORDERS:
        raise Invalid("what must be one of: " + ", ".join(ORDERS))
    more = _words(what, words)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.row(cur, lock=True)
        report = _report(row)
        if report is None:
            raise Conflict("the model program of the server hasn't come yet")
        if row["asked"]:
            raise Conflict("the server has an order already")
        if why := _why_not(report, what, model, await _clusters(cur)):
            raise Conflict(why)
        order = {"id": secrets.token_hex(8), "what": what, "model": model, **more}
        await _desk.ask(cur, order, changed_by)
        target = model or more.get("words") or report["download"]["model"]
        await _desk.record(cur, what, target, {}, changed_by)


async def take_back(pool, *, changed_by: str) -> None:
    """Takes back an order that the server hasn't come for."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.row(cur, lock=True)
        if not row["asked"]:
            raise Conflict("there is no order")
        await _desk.record(cur, "take_back", row["asked"]["what"], {}, changed_by)
        await _desk.done(cur)


async def _tell(cur, before: Optional[dict], going: Optional[dict]) -> None:
    """A download can take hours: the administrators hear once that it failed."""
    was = (before or {}).get("download") or {}
    if not going or going["state"] != "failed" or was.get("state") == "failed":
        return
    await notifications.notify(
        cur,
        kind="job_failed",
        severity="warning",
        title=(
            "The speech service didn't start with the new model"
            if going.get("code") == "speech_fails"
            else "A model wasn't downloaded"
        ),
        body=str(going.get("name") or going.get("model") or "")[:200],
        link=LINK,
        roles=["admin"],
    )


async def exchange(pool, report: dict) -> dict:
    """Keeps the server's report, and returns its order."""
    result = report.pop("result", None)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _desk.came(cur, report)
        if result and row["asked"] and row["asked"]["id"] == result.get("id"):
            await _desk.result(cur, result)
            await _desk.done(cur)
        await _tell(cur, row["report"], report["download"])
        order = await _desk.order(cur)
        if order and order["what"] == "delete":
            used = (await _clusters(cur)).get(order["model"])
            if used:
                now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                why = {"ok": False, "code": "in_use", "detail": used, "at": now}
                await _desk.result(cur, {**order, **why})
                await _desk.done(cur)
                order = None
    return {"order": order}
