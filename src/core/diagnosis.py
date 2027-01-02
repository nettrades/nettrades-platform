# =============================================================================
# FILE: src/core/diagnosis.py
# PURPOSE:
#   What works and what doesn't, for an administrator: what it means for people
#   and what to do about it (#891). The page is launcher/diagnosis-admin.js.
#
#   FIXED CHECKS. CHECKS is the whole list. Each has an ID that never changes:
#   other programs and the support file name a check by it. A check is a
#   function that looks and says one of OUTCOMES. Never a model: the page is
#   needed most when no model runs.
#
#   IT ONLY READS. What a check says comes from where it is kept already: the
#   programs of the server report once a minute, the connected systems are
#   tested by a background job, NODEs send signs of life. So opening the page
#   asks no other system, and it costs the same with one Coordinator replica or
#   ten. Only the databases and this computer's own engine are asked at that
#   moment. check_again() queues the job that tests the connected systems, and
#   asks the server for the checks of the installation. Each runs once, however
#   many people press the button.
#
#   NOT KNOWN is an outcome of its own, never shown as good or as bad: for a
#   check that takes too long, one that fails itself, and one that needs
#   something that doesn't work.
#
#   ONE CAUSE, ONE LINE. A check names what it needs. When that doesn't work,
#   the check isn't done and says "because" with the ID, and the page puts it
#   under the cause.
#
#   MORE DETAIL, for developers: times, versions and the technical answer. An
#   administrator switches it on, it ends by itself after an hour, and it is in
#   the record of changes. It changes no right and no protection.
#
#   NEVER SHOWN: a credential, and text that another system sent. Names that
#   people of the organisation chose, such as the title of a connection, are.
#
#   A NEW CHECK: write its function, add it to CHECKS, describe it in
#   docs/developer/diagnosis.md. test_diagnosis.py compares the two.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import platform
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from psycopg.rows import dict_row

import backups
import connection_steps
import connections
import inference_providers
import jobs
import keycloak_mail
import mail
import operational_mode
import placement
import platform_modules
import service_desk
import tenancy
import updates
from node_health import get_health_monitor

_logger = logging.getLogger(__name__)

WORKS = "works"
LIMITED = "limited"  # works, with a limit
FAILS = "fails"
NOT_KNOWN = "not_known"
NOT_USED = "not_used"  # doesn't apply here
OUTCOMES = (WORKS, LIMITED, FAILS, NOT_KNOWN, NOT_USED)

SECONDS = 3.0  # for one check; then it isn't known
ALTOGETHER = 8.0  # for all of them: the web pages wait ten for an answer
DATABASE_SECONDS = 2.0  # one that answers later is as good as away
AT_ONCE = 4  # checks that look at the same time, so that requests go on
SHOWN = 20  # of the things that one check names
DETAILS_FOR = dt.timedelta(hours=1)
NODE_AWAY = dt.timedelta(minutes=3)  # a sign of life is kept once a minute
JOB_LATE = dt.timedelta(minutes=15)
BACKUP_OLD = dt.timedelta(hours=36)  # one is made every night
# Without one of these, people can't work with the platform at all.
CORE = ("keycloak", "langgraph-server", "nettrades-ui", "openbao", "postgres")
CORE += ("traefik", "valkey")


@dataclass
class Found:
    """What a check says. items: the things that need somebody, each with a
    title, a text and perhaps what to do. button: what an administrator can do
    about it there, {"do": restart, start, test or run, "name": of what}. Each
    is an operation that has a page of its own, with the same right (#892).
    technical: for more detail only."""

    outcome: str
    text: str
    todo: str = ""
    items: list[dict] = field(default_factory=list)
    more: int = 0  # items that aren't named
    at: Optional[dt.datetime] = None  # when it was looked at; None: now
    technical: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    means: str  # for people, when it doesn't work
    look: Callable[["Here"], Awaitable[Found]]
    needs: tuple[str, ...] = ()


@dataclass
class Here:
    """What a check may use."""

    pools: Any  # db.Pools
    now: dt.datetime

    @property
    def pool(self):
        return self.pools.infra

    async def rows(self, sql: str, args: tuple = ()) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(sql, args)
            return await cur.fetchall()


def _n(count: int, one: str, many: str = "") -> str:
    """ "1 service", "3 services" """
    return f"{count:,} {one if count == 1 else many or one + 's'}"


# -----------------------------------------------------------------------------
# The checks
# -----------------------------------------------------------------------------
ON_THE_SERVER = "On the server, run: ./scripts/nettrades doctor"


async def _answers(pool) -> bool:
    async def probe() -> None:
        async with pool.connection() as conn:
            await conn.execute("SELECT 1")

    try:
        await asyncio.wait_for(probe(), DATABASE_SECONDS)
        return True
    except Exception as e:  # the kind only: a message can hold an address
        _logger.warning("the database %s: %s", pool.name, type(e).__name__)
        return False


async def _database(here: Here) -> Found:
    if await _answers(here.pools.infra):
        return Found(WORKS, "It answers.")
    return Found(FAILS, "It doesn't answer.", ON_THE_SERVER)


async def _conversations(here: Here) -> Found:
    if await _answers(here.pools.checkpoints):
        return Found(WORKS, "Their database answers.")
    return Found(FAILS, "Their database doesn't answer.", ON_THE_SERVER)


PROGRAMS = {
    "services": "Services",
    "backups": "Backups",
    "models": "Models on the server",
}


async def _programs(here: Here) -> Found:
    """The programs of the server come once a minute. The updater has a check
    of its own: a Coordinator from the source code has none."""
    rows = await here.rows(
        "SELECT 'services' AS program, reported_at, false AS busy"
        "  FROM nettrades_service_desk UNION ALL"
        " SELECT 'backups', reported_at, coalesce(report->'running', 'null') <> 'null'"
        "  FROM nettrades_backup UNION ALL"
        " SELECT 'models', reported_at, false FROM nettrades_model_store"
    )
    look = "On the server, run: systemctl list-timers 'nettrades-*'"
    seen = [r["reported_at"] for r in rows if r["reported_at"]]
    if not seen:
        text = "None has come yet. They come within a minute after the installation."
        return Found(NOT_KNOWN, text, look)
    silent = []
    for r in rows:
        at, name = r["reported_at"], PROGRAMS[r["program"]]
        most = backups.BUSY_AT_MOST if r["busy"] else service_desk.SILENT_AFTER
        if at is None:
            silent.append({"title": name, "text": "It hasn't come yet."})
        elif here.now - at > most:
            text = "It doesn't come any more."
            silent.append({"title": name, "text": text, "at": at.isoformat()})
    if not silent:
        return Found(WORKS, "They come every minute.", at=max(seen))
    if len(silent) == len(rows):
        return Found(FAILS, "None of them comes any more.", look, at=max(seen))
    text = f"{_n(len(silent), 'program')} of {len(rows)} can't be heard."
    return Found(LIMITED, text, look, items=silent, at=max(seen))


def _service_is(s: dict) -> tuple[str, str]:
    """How a service is: (outcome, words). As serviceState in
    launcher/services-admin.js."""
    state, code = s["state"], s.get("code", 0)
    if state == "running":
        return {
            "unhealthy": (FAILS, "It doesn't answer."),
            "starting": (LIMITED, "It is starting."),
        }.get(s["health"], (WORKS, ""))
    if state == "restarting":
        return FAILS, "It fails and starts again."
    if state == "exited" and code == 0 and s.get("once"):
        return WORKS, ""
    if state == "exited" and code:
        return FAILS, f"It ended with an error (code {code})."
    return LIMITED, "It isn't started."


async def _services(here: Here) -> Found:
    seen = await service_desk.overview(here.pool)
    if not seen["server"]:
        return Found(NOT_KNOWN, "The server hasn't said anything about them yet.")
    at = dt.datetime.fromisoformat(seen["reported_at"])
    if seen["silent"]:
        return Found(NOT_KNOWN, "The server doesn't say how they are.", at=at)
    there, bad, worst = seen["services"], [], WORKS
    for s in there:
        outcome, words = _service_is(s)
        if outcome == WORKS:
            continue
        one = {"title": s["service"], "text": words, "outcome": outcome}
        can = next((do for do in ("start", "restart") if do in s["may"]), None)
        # One that is starting needs time and not another start.
        if can and s["health"] != "starting":
            one["button"] = {"do": can, "name": s["service"]}
        bad.append(one)
        down = outcome == FAILS or s["state"] not in ("running", "restarting")
        worst = FAILS if worst == FAILS or (s["service"] in CORE and down) else LIMITED
    technical = {"images": {s["service"]: s.get("image", "") for s in there}}
    if not bad:
        text = f"All {len(there)} are as they should be."
        return Found(WORKS, text, at=at, technical=technical)
    bad.sort(key=lambda b: (b["outcome"] != FAILS, b["title"]))
    return Found(
        worst,
        f"{len(bad)} of {len(there)} need you.",
        "Open Services. There you can start one, or start it again.",
        items=bad,
        at=at,
        technical=technical,
    )


# A service that is away has its line under Services, which is newer.
_AWAY = re.compile(r"([\w-]+) (?:container|sidecar) is not running\b")


async def _installation(here: Here) -> Found:
    """The checks of scripts/verify-deployment.sh, which `nettrades doctor` runs
    too. service-console.py brings them every six hours or when asked."""
    said, _ = await service_desk.checks(here.pool)
    if said is None:
        text = "The server hasn't looked yet. It does so within some minutes."
        return Found(NOT_KNOWN, text)
    at = dt.datetime.fromisoformat(said["at"])
    services = (await service_desk.overview(here.pool))["services"]
    names = {s["service"] for s in services}
    found = []
    for f in said["found"]:
        away = _AWAY.match(f["text"])
        if not (away and away[1] in names):
            found.append(f)
    technical = {"passed": said["passed"], "found": said["found"]}
    failed = [f for f in found if f["outcome"] == "fail"]
    unsure = [f for f in found if f["outcome"] == "unknown"]
    there = [(f, "") for f in failed] + [(f, "Not known: ") for f in unsure]
    items = [
        {
            "title": "",
            "text": f"{before}{f['text']}",
            "todo": f["todo"] and f"On the server: {f['todo']}",
        }
        for f, before in there[:SHOWN]
    ]
    more = {"items": items, "more": _rest(there), "at": at, "technical": technical}
    if failed:
        text = f"{_n(len(failed), 'check')} failed, and {said['passed']:,} passed."
        return Found(FAILS, text, "Press Check now after a repair.", **more)
    if not said["complete"]:
        text = "The checks didn't come to their end."
        return Found(NOT_KNOWN, text, ON_THE_SERVER, **more)
    if unsure:
        text = f"{_n(len(unsure), 'check')} couldn't look."
        return Found(NOT_KNOWN, text, ON_THE_SERVER, **more)
    return Found(WORKS, f"{_n(said['passed'], 'check')} passed.", **more)


ENGINES = {"local": "This computer's own engine", "cluster": "The cluster"}
ENGINES["computers"] = "People's computers"


async def _models(here: Here) -> Found:
    there = await placement.nodes_there()
    found = placement.engines()
    providers = inference_providers.registry().providers
    off = {p["name"] for p in providers if not p["enabled"]}
    good, bad = [], []
    for e in found["engines"]:
        why = e["why_not"]
        if e["engine"] in off:
            continue  # an administrator switched it off
        if e["kind"] == "local":
            if placement.without_local_engine():
                continue
            if why is None and there is False:
                why = "it doesn't answer. A large model needs some minutes to start"
        name = ENGINES.get(e["kind"]) or e["engine"]
        if why is None:
            good.append((name, e["models"] or []))
        else:
            bad.append({"title": name, "text": f"{why[:1].upper()}{why[1:]}."})
    technical = {"engines": found["engines"], "unknown": found["unknown"]}
    if not good and not bad:
        text = "There is no model yet."
        todo = "Choose one under Models on the server, or connect an AI server."
        return Found(FAILS, text, todo, technical=technical)
    todo = (
        "Look under Services whether the engine runs, and under Cluster and AI models."
    )
    if not good:
        if found["unknown"]:
            text = "The Coordinator has just started and is still looking."
            return Found(NOT_KNOWN, text, technical=technical)
        text = "None can answer now."
        return Found(FAILS, text, todo, items=bad, technical=technical)
    names = sorted({m for _, models in good for m in models})
    said = ", ".join(names[:3]) + (" and more" if len(names) > 3 else "")
    text = f"{said or 'A model'} can answer."
    if bad:
        return Found(LIMITED, text, todo, items=bad, technical=technical)
    return Found(WORKS, text, technical=technical)


async def _nodes(here: Here) -> Found:
    """A computer that is switched off isn't a fault. Those with an address of
    their own are asked by the Coordinator, the others send signs of life."""
    (row,) = await here.rows(
        "SELECT count(*) AS nodes, count(*) FILTER (WHERE"
        " last_heartbeat > now() - %s) AS there,"
        " coalesce(array_agg(node_key) FILTER (WHERE endpoint LIKE 'http%%'"
        " AND (last_heartbeat > now() - %s) IS NOT TRUE), '{}') AS asked"
        " FROM nettrades_rpc_node WHERE state = 'active' AND node_key IS NOT NULL",
        (NODE_AWAY, NODE_AWAY),
    )
    nodes = row["nodes"]
    if not nodes:
        return Found(NOT_USED, "No computer has joined yet.")
    monitor = get_health_monitor()
    there = row["there"] + sum(monitor.is_node_healthy(k) for k in row["asked"])
    if there == nodes:
        return Found(WORKS, f"{_n(nodes, 'computer')}, and all of them answer.")
    text = f"{there:,} of {_n(nodes, 'computer')} answer."
    if there:
        return Found(WORKS, text + " One that is switched off isn't a fault.")
    todo = "Are they switched on? Nodes says when each was last heard of."
    return Found(LIMITED, text, todo)


async def _connections(here: Here) -> Found:
    """As the last test left them (connections.CHECK_JOB)."""
    sovereign = (
        operational_mode.normalise((await operational_mode.read(here.pool))["mode"])
        == operational_mode.SOVEREIGN
    )
    # In 100% Sovereign AI a system at a provider isn't asked, so it has no result.
    asked = "enabled AND (place = 'own' OR NOT %s)"
    (row,) = await here.rows(
        f"SELECT count(*) FILTER (WHERE {asked}) AS asked,"
        f" count(*) FILTER (WHERE {asked} AND status = 'failed') AS failed,"
        f" min(last_test_at) FILTER (WHERE {asked}) AS at FROM nettrades_connection",
        (sovereign,) * 3,
    )
    count, failed = row["asked"], row["failed"]
    if not count:
        return Found(NOT_USED, "No business system is connected and switched on.")
    _, problem = await connections.what_can_be_asked()
    if problem:
        text = "The part of NETTRADES that asks business systems doesn't work."
        todo = "Look at connector-gateway under Services."
        return Found(FAILS, text, todo, technical={"answer": problem})
    if not failed:
        text = f"{_n(count, 'system')}, and all of them answered."
        return Found(WORKS, text, at=row["at"])
    items, technical = [], {}
    for c in await here.rows(
        "SELECT name, title, last_test_at, last_test_error, last_test_step"
        f" FROM nettrades_connection WHERE {asked} AND status = 'failed'"
        " ORDER BY title, name LIMIT %s",
        (sovereign, SHOWN),
    ):
        again = {"do": "test", "name": c["name"]}
        items.append({"title": c["title"], **_why(c), "button": again})
        technical[c["name"]] = c["last_test_error"]
    return Found(
        FAILS if failed == count else LIMITED,
        f"{failed:,} of {_n(count, 'system')} didn't answer.",
        "Press Check now after you have changed something.",
        items=items,
        more=failed - len(items),
        at=row["at"],
        technical=technical,
    )


def _why(row: dict) -> dict:
    """What is wrong with another system, and what to do about it."""
    step = connection_steps.STEPS.get(row["last_test_step"])
    return {
        "text": step.wrong if step else "It didn't answer.",
        "todo": step.todo if step else "Open Connections and press Test.",
        "at": row["last_test_at"] and row["last_test_at"].isoformat(),
    }


async def _mail(here: Here) -> Found:
    row = await mail.server(here.pool)
    if row is None:
        text = "No mail server is set up. People see everything under the bell."
        return Found(NOT_USED, text)
    if not row["enabled"]:
        return Found(NOT_USED, "It is switched off.")
    if row["status"] == "ok":
        return Found(
            WORKS, "The mail server took the last one.", at=row["last_test_at"]
        )
    why = _why(row)
    technical = {"answer": row["last_test_error"]}
    at = row["last_test_at"]
    return Found(FAILS, why["text"], why["todo"], at=at, technical=technical)


async def _forgot_password(here: Here) -> Found:
    now = await keycloak_mail.state(here.pool)
    return {
        "on": Found(WORKS, "People can get a link by e-mail."),
        "off": Found(
            NOT_USED,
            "It isn't offered: there is no mail server for it, or it is switched"
            " off. An administrator gives a new password under People.",
        ),
        "waiting": Found(LIMITED, "It is being set up. That takes a minute or two."),
        "failed": Found(
            FAILS,
            now["why"] or "It couldn't be set up.",
            "It is tried again by itself. Look at the mail server under Connections.",
        ),
        "away": Found(
            LIMITED,
            "The program on the server that sets it up doesn't come.",
            "On the server, run:"
            " systemctl status nettrades-keycloak-mail-console.timer",
        ),
    }[now["state"]]


async def _backups(here: Here) -> Found:
    seen = await backups.overview(here.pool)
    report = seen["report"]
    if report is None:
        return Found(NOT_KNOWN, "The server hasn't said anything about them yet.")
    at = dt.datetime.fromisoformat(seen["reported_at"])
    if seen["silent"]:
        return Found(NOT_KNOWN, "The server doesn't say how they are.", at=at)
    if not report["backups"]:
        text, todo = "There is none yet.", "Open Backup & Restore and make one."
        return Found(LIMITED, text, todo, at=at)
    last = dt.datetime.fromisoformat(report["backups"][0]["at"])
    if last.tzinfo is None:
        last = last.replace(tzinfo=dt.timezone.utc)
    said = [{"title": "The last one", "text": "", "at": last.isoformat()}]
    if not report.get("next_at"):
        text = "None is made by itself: the server has no timer for it."
        todo = "On the server, run the installer again with --upgrade. It sets it up."
        return Found(LIMITED, text, todo, items=said, at=at)
    if here.now - last > BACKUP_OLD:
        text = "The last one is more than a day old."
        todo = "Open Backup & Restore. It says why, or make one now."
        return Found(LIMITED, text, todo, items=said, at=at)
    return Found(WORKS, "The last one is complete.", items=said, at=at)


async def _updates(here: Here) -> Found:
    seen = await updates.overview(here.pool)
    report = seen["report"]
    if report is None:
        text = "This Coordinator was installed from the source code."
        return Found(NOT_USED, text)
    at = dt.datetime.fromisoformat(seen["reported_at"])
    technical = {"installed": report["installed"]}
    history = report["history"]
    last = history[0] if history else None
    if last and last["result"] == "needs help":
        text = f"The update to version {last['to']} didn't work, and the version"
        text += " before it doesn't pass its checks either."
        return Found(FAILS, text, ON_THE_SERVER, at=at, technical=technical)
    if seen["silent"]:
        text = "The updater doesn't come any more."
        todo = "On the server, run: systemctl status nettrades-updater.timer"
        return Found(FAILS, text, todo, at=at, technical=technical)
    text = f"Version {report['installed']} is installed."
    if last and last["result"] != "installed" and not last.get("by_hand"):
        text += f" The update to version {last['to']} didn't work."
        return Found(LIMITED, text, "Open Updates.", at=at, technical=technical)
    waiting = report.get("next")
    if waiting and not seen["decision"]:
        text += f" Version {waiting['version']} waits for you, under Updates."
    return Found(WORKS, text, at=at, technical=technical)


async def _jobs(here: Here) -> Found:
    there = [
        j for j in await jobs.overview(here.pool) if j["enabled"] and j["every_seconds"]
    ]
    # A quiet one waits for the evening. One that runs now is due until its end.
    late = [
        j
        for j in there
        if j["next_run_at"]
        and here.now - j["next_run_at"] > JOB_LATE
        and not j["quiet"]
        and j["last_state"] != "running"
    ]
    if late:
        text = f"{_n(len(late), 'job')} should have started and didn't."
        todo = "On the server, start the AI Router again, under Services."
        return Found(FAILS, text, todo, items=_of_jobs(late), more=_rest(late))
    failed = [j for j in there if j["failures"]]
    if failed:
        text = f"{_n(len(failed), 'job')} didn't work the last time."
        todo = "They are tried again by themselves. Background jobs says more."
        technical = {j["name"]: j["last_error"] for j in failed}
        items, more = _of_jobs(failed), _rest(failed)
        for i in items:
            i["button"] = {"do": "run", "name": i["text"]}
        return Found(LIMITED, text, todo, items=items, more=more, technical=technical)
    return Found(WORKS, f"{_n(len(there), 'job')}, and all of them work.")


def _of_jobs(some: list[dict]) -> list[dict]:
    return [{"title": j["about"], "text": j["name"]} for j in some[:SHOWN]]


def _rest(some: list) -> int:
    return max(0, len(some) - SHOWN)


async def _alerts(here: Here) -> Found:
    if not platform_modules.on("monitoring"):
        return Found(NOT_USED, "The module monitoring is off.")
    there = await here.rows(
        "SELECT name, title, told_at FROM nettrades_alert"
        " WHERE missing_since IS NULL AND told <> '{}' ORDER BY told_at DESC"
    )
    if not there:
        return Found(WORKS, "There is no alert.")
    items = [
        {
            "title": a["title"],
            "text": "",
            "at": a["told_at"] and a["told_at"].isoformat(),
        }
        for a in there[:SHOWN]
    ]
    text = f"{_n(len(there), 'alert')} at the moment."
    todo = "The bell says for each what to do."
    return Found(LIMITED, text, todo, items=items, more=_rest(there))


_DB = "coordinator.database"
# In the order of the page. An ID stays as it is for good.
CHECKS = (
    Check(_DB, "Database", "Nothing can be read or kept.", _database),
    Check(
        "coordinator.conversations",
        "Conversations",
        "People can't go on with a conversation.",
        _conversations,
        (_DB,),
    ),
    Check("models", "Models", "Nobody gets an answer.", _models, (_DB,)),
    Check(
        "server.programs",
        "Programs on the server",
        "The Coordinator doesn't know how its server is, and can't ask it for anything.",
        _programs,
        (_DB,),
    ),
    Check(
        "server.services",
        "Services",
        "A part of the platform is away.",
        _services,
        (_DB, "server.programs"),
    ),
    Check(
        "server.installation",
        "Installation on the server",
        "Something may stop working, or is protected less than it should be.",
        _installation,
        (_DB, "server.programs"),
    ),
    Check(
        "server.backups",
        "Backups",
        "After a loss, what is newer than the last backup is gone.",
        _backups,
        (_DB, "server.programs"),
    ),
    Check(
        "server.updates",
        "Updates",
        "Security repairs don't arrive by themselves.",
        _updates,
        (_DB,),
    ),
    Check(
        "coordinator.jobs",
        "Background jobs",
        "What is done by itself waits, such as clean-ups and notifications.",
        _jobs,
        (_DB,),
    ),
    Check(
        "nodes",
        "Computers (NODEs)",
        "Work that needs them waits or goes elsewhere.",
        _nodes,
        (_DB,),
    ),
    Check(
        "connections",
        "Connected systems",
        "The AI can't ask these systems.",
        _connections,
        (_DB,),
    ),
    Check(
        "mail",
        "Notifications by e-mail",
        "People hear of something only when they are signed in.",
        _mail,
        (_DB,),
    ),
    Check(
        "mail.forgot_password",
        "Forgot password",
        "Who forgot their password needs an administrator.",
        _forgot_password,
        (_DB, "mail"),
    ),
    Check(
        "monitoring.alerts",
        "Alerts of the monitoring",
        "The monitoring has found something.",
        _alerts,
        (_DB,),
    ),
)


# -----------------------------------------------------------------------------
# The page
# -----------------------------------------------------------------------------
async def _look(
    check: Check, here: Here, free: asyncio.Semaphore, end: float
) -> tuple[Found, int]:
    """One check, in its time. It never fails: then it isn't known."""
    async with free:
        began = time.monotonic()
        try:
            seconds = max(0.0, min(SECONDS, end - began))
            found = await asyncio.wait_for(check.look(here), seconds)
        except TimeoutError:
            found = Found(NOT_KNOWN, "It took too long to look.")
            found.technical = {"error": "no result in time"}
        except Exception as e:  # the kind only: a message can hold an address
            _logger.warning("check %s: %s", check.id, type(e).__name__, exc_info=True)
            found = Found(NOT_KNOWN, "It couldn't be looked at.")
            found.technical = {"error": type(e).__name__}
        return found, round((time.monotonic() - began) * 1000)


async def _look_at_all(here: Here) -> dict[str, tuple[Found, int, Optional[str]]]:
    """{ID: (what was found, milliseconds, the ID of the cause or None)}. In
    rounds: a check waits for what it needs."""
    said: dict[str, tuple[Found, int, Optional[str]]] = {}
    free, end = asyncio.Semaphore(AT_ONCE), time.monotonic() + ALTOGETHER
    left = list(CHECKS)
    while left:
        ready = [c for c in left if all(need in said for need in c.needs)]
        todo = []
        for c in ready:
            # The cause itself, not what stands between.
            cause = next(
                (
                    said[need][2] or need
                    for need in c.needs
                    if said[need][0].outcome == FAILS or said[need][2]
                ),
                None,
            )
            if cause:
                said[c.id] = (Found(NOT_KNOWN, ""), 0, cause)
            else:
                todo.append(c)
        results = await asyncio.gather(*(_look(c, here, free, end) for c in todo))
        for c, (found, took) in zip(todo, results):
            said[c.id] = (found, took, None)
        left = [c for c in left if c.id not in said]
    return said


async def _details(here: Here) -> Optional[dict]:
    """Until when the page shows more, and who switched it on. None: it
    doesn't."""
    (row,) = await here.rows(
        "SELECT details_until, details_by FROM nettrades_diagnosis"
    )
    if row["details_until"] is None or row["details_until"] <= here.now:
        return None
    names = await tenancy.names_of(here.pool, {row["details_by"]})
    by = names.get(row["details_by"]) or row["details_by"]
    return {"until": row["details_until"].isoformat(), "by": by}


async def _versions(here: Here) -> dict:
    (row,) = await here.rows(
        "SELECT current_setting('server_version') AS postgres,"
        " (SELECT max(version) FROM nettrades_schema_migrations) AS migration"
    )
    return {**row, "python": platform.python_version(), "replica": os.uname().nodename}


async def page(pools) -> dict:
    """Everything that the page shows."""
    here = Here(pools, dt.datetime.now(dt.timezone.utc))
    said = await _look_at_all(here)
    details = versions = None
    checking = False
    if said[_DB][0].outcome == WORKS:
        details = await _details(here)
        versions = await _versions(here) if details else None
        # There is none yet while the Coordinator starts for the first time.
        for job in await jobs.overview(here.pool, name=connections.CHECK_JOB):
            checking = job["last_state"] in ("queued", "running")
        checking = checking or (await service_desk.checks(here.pool))[1]
    checks = []
    for c in CHECKS:
        found, took, because = said[c.id]
        one = {
            "id": c.id,
            "title": c.title,
            "means": c.means,
            "outcome": found.outcome,
            "because": because,
            "text": found.text,
            "todo": found.todo,
            "items": found.items,
            "more": found.more,
            "at": (found.at or here.now).isoformat(),
        }
        if details:
            one |= {"took_ms": took, "technical": found.technical}
        checks.append(one)
    return {
        "checks": checks,
        "checking": checking,
        "details": details,
        "versions": versions,
    }


async def check_again(pool) -> bool:
    """Tests the connected systems and the installation now. False: the systems
    are being tested already."""
    await service_desk.ask_for_checks(pool)
    return await jobs.run_now(pool, connections.CHECK_JOB)


async def show_details(pool, on: bool, *, changed_by: str) -> None:
    """More detail for an hour from now on, or no more."""
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT details_until > now() AS shown FROM nettrades_diagnosis FOR UPDATE"
        )
        shown = bool((await cur.fetchone())["shown"])
        if not on and not shown:
            return  # it has ended by itself
        await cur.execute(
            "UPDATE nettrades_diagnosis SET details_until = CASE WHEN %s"
            " THEN now() + %s END, details_by = %s",
            (on, DETAILS_FOR, changed_by if on else None),
        )
        await cur.execute(
            "INSERT INTO nettrades_diagnosis_change (action, target, changed_by)"
            " VALUES (%s, 'more detail', %s)",
            ("show" if on else "hide", changed_by),
        )
