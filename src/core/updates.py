# =============================================================================
# FILE: src/core/updates.py
# PURPOSE:
#   The updates of this Coordinator, for its administrator (#602, ADR-041), on
#   the tables of migration 0039.
#
#   Patches and minor versions install by themselves. A new major version can
#   change how something works, so it waits until an administrator approves it
#   here, or on the server with "nettrades updates approve".
#
#   WHO DOES WHAT. The updater runs on the server, outside of the containers.
#   Every few minutes it brings its report and takes the administrator's
#   choices with it: exchange(), called by update_console.py. The Coordinator
#   has no way to the server, and what it says can't name a file, a release or
#   a command. The updater installs only what NETTRADES signed.
#
#   What the policy file on the server fixes (/etc/nettrades/updater.json)
#   can't be changed here: the report says so.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Optional

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import notifications
import tenancy

CHANNELS = ("stable", "early")
MAX_DEFER_DAYS = 30
MAX_REPORT = 256 * 1024
# The updater comes every five minutes. After an hour something is wrong.
SILENT_AFTER = dt.timedelta(hours=1)
WISHES = ("check", "install")
LINK = "/admin?tab=updates"
_TIME = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
_VERSION = re.compile(r"^(\d{1,6})\.\d{1,6}\.\d{1,6}([.+-][0-9A-Za-z.+-]{1,40})?$")
# How the updater's results are called in the change record.
_ACTIONS = {
    "installed": "installed",
    "went back": "went_back",
    "not started": "not_started",
    "needs help": "needs_help",
}


class Invalid(ValueError):
    """A value that can't be; the text says why (422)."""


class Conflict(RuntimeError):
    """It doesn't fit to how things are now; the text says why (409)."""


def major_of(version: Any) -> int:
    """The major version of "2.1.0", or 0 for something else."""
    m = _VERSION.match(version) if isinstance(version, str) else None
    return int(m[1]) if m else 0


async def installed_major(pool) -> int:
    """The major version of this Coordinator, as its updater said last; 0 while
    no updater said anything."""
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT report ->> 'installed' FROM nettrades_update")
        row = await cur.fetchone()
    return major_of(row and row[0])


def check_settings(given: dict) -> dict:
    """The settings, if each can be. The updater checks them again."""
    for name, value in given.items():
        if name == "automatic":
            good, how = isinstance(value, bool), "true or false"
        elif name == "channel":
            good, how = value in CHANNELS, " or ".join(CHANNELS)
        elif name in ("window_start", "window_end"):
            good = isinstance(value, str) and bool(_TIME.match(value))
            how = "a time such as 02:00"
        elif name == "defer_days":
            good = type(value) is int and 0 <= value <= MAX_DEFER_DAYS
            how = f"0 to {MAX_DEFER_DAYS}"
        else:
            raise Invalid(f"unknown: {name[:40]!r}")
        if not good:
            raise Invalid(f"{name} must be {how}")
    return given


# -----------------------------------------------------------------------------
# The screen
# -----------------------------------------------------------------------------
async def _row(cur, *, lock: bool = False) -> dict:
    await cur.execute("SELECT * FROM nettrades_update" + " FOR UPDATE" * lock)
    return await cur.fetchone()


def _decision(row: dict) -> Optional[dict]:
    """What counts for a new major version: what was said last, here or on the
    server. None when nobody said anything."""
    here = row["approved_at"] and {
        "major": row["approved_major"],
        "by": row["approved_by"],
        "at": row["approved_at"].isoformat(),
        "where": "here",
    }
    there = (row["report"] or {}).get("approval")
    if there and (here is None or _moment(there["at"]) > row["approved_at"]):
        return {k: there[k] for k in ("major", "by", "at")} | {"where": "server"}
    return here


def _moment(text: Any) -> dt.datetime:
    # Go writes up to nine digits of a second; Python reads six.
    return dt.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", str(text)))


async def overview(pool) -> dict:
    """Everything the screen shows."""
    async with pool.connection() as conn:
        row = await _row(conn.cursor(row_factory=dict_row))
    report = row["report"]
    decision = _decision(row)
    names = await tenancy.names_of(
        pool, {by for by in (row["approved_by"], row["asked_by"]) if by}
    )
    if decision and decision["where"] == "here":
        decision["by"] = names.get(decision["by"]) or decision["by"]
    asked = None
    # A wish is open until the updater came after it.
    if row["asked"] and (
        not row["reported_at"] or row["asked_at"] > row["reported_at"]
    ):
        asked = {
            "what": row["asked"],
            "by": names.get(row["asked_by"]) or row["asked_by"],
            "at": row["asked_at"].isoformat(),
        }
    now = dt.datetime.now(dt.timezone.utc)
    return {
        "updater": report is not None,
        "silent": report is not None and now - row["reported_at"] > SILENT_AFTER,
        "reported_at": row["reported_at"] and row["reported_at"].isoformat(),
        "report": report,
        "settings": row["settings"],
        "decision": decision,
        "asked": asked,
    }


async def _record(cur, action, target, detail, changed_by, at=None) -> None:
    await cur.execute(
        "INSERT INTO nettrades_update_change (action, target, detail, changed_by,"
        " changed_at) VALUES (%s, %s, %s, %s, coalesce(%s, now()))",
        (action, target, Jsonb(detail), changed_by, at),
    )


async def change_settings(pool, given: dict, *, changed_by: str) -> None:
    """Changes what is given. None as a value: the updater's default again."""
    check_settings({k: v for k, v in given.items() if v is not None})
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur, lock=True)
        report = row["report"]
        if report is None:
            raise Conflict("no updater has reported from this Coordinator's server")
        fixed = sorted(set(given) & set(report["fixed"]))
        if fixed:
            raise Conflict(f"{fixed[0]} is set on the server, in its updater.json")
        before = row["settings"]
        after = {k: v for k, v in (before | given).items() if v is not None}
        # What the updater would use, with its defaults for the rest.
        counts = {"window_start": "02:00", "window_end": "04:00"} | after
        for name in report["fixed"]:
            if name in counts:
                counts[name] = report["policy"].get(name)
        if counts["window_start"] == counts["window_end"]:
            raise Invalid("the hours begin and end at the same time")
        if after == before:
            return
        await cur.execute("UPDATE nettrades_update SET settings = %s", (Jsonb(after),))
        await _record(
            cur, "settings", "updates", {"previous": before, "now": after}, changed_by
        )


async def decide(pool, major: int, *, changed_by: str) -> None:
    """Approves this major version; 0 takes the approval back. Only one that is
    there can be approved, so nobody agrees to something they can't read."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur, lock=True)
        waiting = (row["report"] or {}).get("next") or {}
        decision = _decision(row) or {"major": 0}
        there = major_of(waiting.get("version"))
        if major == 0 and decision["major"] != (there or -1):
            raise Conflict("no new major version is approved")
        if major and major != there:
            raise Conflict(
                f"the new major version is {there}, not {major}"
                if there
                else "there is no new major version"
            )
        if major and decision["major"] == major:
            return
        await cur.execute(
            "UPDATE nettrades_update SET approved_major = %s, approved_by = %s,"
            " approved_at = clock_timestamp()",
            (major, changed_by),
        )
        await _record(
            cur,
            "approve" if major else "withdraw",
            f"version {major or decision['major']}",
            {"version": waiting["version"]} if major else {},
            changed_by,
        )


async def ask(pool, what: str, *, changed_by: str) -> None:
    """Asks the updater to look, or to update, the next time it comes."""
    if what not in WISHES:
        raise Invalid("what must be one of: " + ", ".join(WISHES))
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur, lock=True)
        if row["report"] is None:
            raise Conflict("no updater has reported from this Coordinator's server")
        if row["report"].get("installing"):
            raise Conflict("an update is being installed now")
        await cur.execute(
            "UPDATE nettrades_update SET asked = %s, asked_by = %s,"
            " asked_at = clock_timestamp()",
            (what, changed_by),
        )
        if what == "install":
            await _record(
                cur, "ask", "update now", {}, changed_by
            )  # a look changes nothing


# -----------------------------------------------------------------------------
# The updater
# -----------------------------------------------------------------------------
def read_report(raw: bytes) -> dict:
    """The report, if it has the parts that are used here."""
    if len(raw) > MAX_REPORT:
        raise Invalid("the report is too large")
    try:
        report = json.loads(raw)
        waiting, said = report.get("next") or {}, report.get("approval") or {}
        texts = [report["installed"], *report["fixed"], *(waiting.get("changes") or [])]
        for a in report["history"]:
            _moment(a["at"])
            texts += [a["result"], a["to"]]
        if waiting:
            texts.append(waiting["version"])
        if said:
            _moment(said["at"])
            texts.append(said["by"])
        good = (
            all(isinstance(text, str) for text in texts)
            and isinstance(report["policy"], dict)
            and type(said.get("major", 0)) is int
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        good = False
    if not good:
        raise Invalid("this is not a report of the updater")
    return report


async def _tell(cur, row: dict, report: dict) -> None:
    """Records the updates since the last report, and tells the administrators
    about a new major version and about an update that didn't work."""
    until = row["told_until"]
    news = [a for a in report["history"] if until is None or _moment(a["at"]) > until]
    for a in sorted(news, key=lambda a: _moment(a["at"])):
        detail = {k: a[k] for k in ("from", "reason", "by_hand") if a.get(k)}
        action = _ACTIONS.get(a["result"], "other")
        await _record(cur, action, a["to"], detail, "system", _moment(a["at"]))
    failed = [a for a in news if a["result"] != "installed" and not a.get("by_hand")]
    if failed and until is not None:
        last = max(failed, key=lambda a: _moment(a["at"]))
        stuck = last["result"] == "needs help"
        await notifications.notify(
            cur,
            kind="update",
            severity="critical" if stuck else "warning",
            title=f"The update to version {last['to']} didn't work",
            body=(
                "The version before it doesn't start either. Look at the server."
                if stuck
                else f"Version {report['installed']} goes on working."
            ),
            link=LINK,
            roles=["admin"],
        )
    waiting = report.get("next")
    version = waiting["version"] if waiting else row["told_version"]
    if version != row["told_version"] and (_decision(row) or {}).get("major") != (
        major_of(version)
    ):
        await notifications.notify(
            cur,
            kind="update",
            title=f"Version {version} is there and waits for you",
            body="A new major version can change how something works, so it is"
            " installed only when you approve it.",
            link=LINK,
            roles=["admin"],
        )
    if news:
        until = max(_moment(a["at"]) for a in news)
    elif until is None:
        until = dt.datetime.now(dt.timezone.utc)
    await cur.execute(
        "UPDATE nettrades_update SET told_version = %s, told_until = %s",
        (version, until),
    )


async def exchange(pool, report: dict) -> dict:
    """Keeps the updater's report, and returns what the administrator chose."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _row(cur, lock=True)
        await cur.execute(
            "UPDATE nettrades_update SET report = %s, reported_at = clock_timestamp()",
            (Jsonb(report),),
        )
        await _tell(cur, row | {"report": report}, report)
    names = await tenancy.names_of(
        pool, {by for by in (row["approved_by"], row["asked_by"]) if by}
    )

    def who(by: str) -> str:
        return names.get(by) or by

    return {
        "settings": row["settings"] or None,
        "approval": row["approved_at"]
        and {
            "major": row["approved_major"],
            "at": row["approved_at"].isoformat(),
            "by": who(row["approved_by"]),
        },
        "asked": row["asked_at"]
        and {
            "what": row["asked"],
            "at": row["asked_at"].isoformat(),
            "by": who(row["asked_by"]),
        },
    }
