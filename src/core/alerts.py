# =============================================================================
# FILE: src/core/alerts.py
# PURPOSE:
#   Tells administrators and operators of the alerts of the monitoring (#624),
#   under the bell and by e-mail, like everything else that concerns them.
#
#   Prometheus finds what is wrong and Alertmanager keeps it
#   (docs/developer/monitoring.md). The job monitoring.alerts asks Alertmanager
#   once a minute for the alerts that are active. One that somebody has silenced
#   there isn't told.
#   So Alertmanager needs neither a mail server nor a key of the Coordinator.
#
#   Alerts with the same name are one notification, however many computers they
#   are about. People hear of
#     - an alert that is new; one that comes and goes at most once an hour;
#     - a critical one again after a day, while it is still there;
#     - its end, when it was gone for some minutes. Alertmanager has forgotten
#       everything for a moment after a restart.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import logging
import os
from typing import Any, Optional

import httpx
from psycopg.rows import dict_row

import egress
import jobs
import notifications
import platform_modules

_logger = logging.getLogger(__name__)

JOB = "monitoring.alerts"
TIMEOUT = 10.0
QUIET = dt.timedelta(hours=1)  # between two notifications of one alert
AGAIN = dt.timedelta(days=1)  # a critical one that is still there
OVER_AFTER = dt.timedelta(minutes=5)
FORGET_AFTER = dt.timedelta(days=1)
LINES = 10  # computers or services that a notification names

_url: Optional[str] = None
_transport: Optional[httpx.AsyncBaseTransport] = None  # for the tests


def configure(url: Optional[str], transport=None) -> None:
    global _url, _transport
    _url, _transport = url, transport


def configure_from(env=os.environ) -> None:
    """Without the module monitoring there is nobody to ask."""
    on = platform_modules.on("monitoring", env)
    configure((env.get("ALERTMANAGER_URL") or None) if on else None)


async def _active() -> list[dict]:
    # The silenced ones too: they aren't over.
    asked = {"active": "true", "silenced": "true", "inhibited": "false"}
    try:
        async with egress.Client(
            installation=True, base_url=_url, transport=_transport, timeout=TIMEOUT
        ) as client:
            r = await client.get("/api/v2/alerts", params=asked)
            r.raise_for_status()
            found = r.json()
    except httpx.HTTPStatusError as e:
        raise jobs.JobFailed(
            f"Alertmanager answers with HTTP {e.response.status_code}"
        ) from None
    except (httpx.HTTPError, ValueError) as e:
        raise jobs.JobFailed(
            f"Alertmanager can't be asked: {type(e).__name__}"
        ) from None
    if not isinstance(found, list):
        raise jobs.JobFailed("Alertmanager's answer isn't a list of alerts")
    return [a for a in found if isinstance(a, dict)]


def _part(alert: dict, part: str, name: str) -> str:
    values = alert.get(part)
    value = values.get(name) if isinstance(values, dict) else None
    return value if isinstance(value, str) else ""


def _by_name(found: list[dict]) -> dict[str, list[dict]]:
    named: dict[str, list[dict]] = {}
    for alert in found:
        name = _part(alert, "labels", "alertname")[:200] or "Alert"
        named.setdefault(name, []).append(alert)
    return named


def _severity(alerts: list[dict]) -> str:
    said = {_part(a, "labels", "severity") for a in alerts}
    return next((s for s in ("critical", "warning") if s in said), "info")


def _title(name: str, alerts: list[dict]) -> str:
    said = _part(alerts[0], "annotations", "summary") or name
    return said if len(alerts) == 1 else f"{said} (and {len(alerts) - 1} more)"


def _body(alerts: list[dict]) -> str:
    lines = []
    for a in alerts[:LINES]:
        what = _part(a, "annotations", "description")
        what = what or _part(a, "annotations", "summary")
        where = _part(a, "labels", "instance")
        lines.append(f"{where}: {what}" if where and where not in what else what)
    if len(alerts) > LINES:
        lines.append(f"And {len(alerts) - LINES} more.")
    return "\n".join(line for line in lines if line)


async def _tell(cur, kind: str, severity: str, title: str, body: str) -> None:
    await notifications.notify(
        cur,
        kind=kind,
        severity=severity,
        title=title,
        body=body,
        link="/admin?tab=containers",
        roles=notifications.OPERATORS,
    )


def _silenced(alert: dict) -> bool:
    status = alert.get("status")
    return bool(status.get("silencedBy")) if isinstance(status, dict) else False


async def _is_there(cur, name: str, alerts: list[dict], was: dict, now) -> None:
    silenced = {str(a.get("fingerprint")) for a in alerts if _silenced(a)}
    alerts = [a for a in alerts if not _silenced(a)]
    if not alerts and not was:
        return
    alerts.sort(key=lambda a: str(a.get("fingerprint")))
    there = [str(a.get("fingerprint")) for a in alerts]
    told, told_at = was.get("told") or [], was.get("told_at")
    severity = _severity(alerts)
    age = now - told_at if told_at else None
    new = not set(there) <= set(told) and (age is None or age >= QUIET)
    again = severity == "critical" and age is not None and age >= AGAIN
    title = was.get("title") or ""
    told = [f for f in told if f in there or f in silenced]
    if alerts and (new or again):
        # Those that are new come first.
        alerts.sort(key=lambda a: str(a.get("fingerprint")) in told)
        told = there + [f for f in told if f in silenced]
        title, told_at = _title(name, alerts), now
        await _tell(cur, "alert", severity, title, _body(alerts))
    await cur.execute(
        "INSERT INTO nettrades_alert (name, told, title, told_at, missing_since)"
        " VALUES (%s, %s, %s, %s, NULL) ON CONFLICT (name) DO UPDATE SET"
        " told = excluded.told, title = excluded.title, told_at = excluded.told_at,"
        " missing_since = NULL",
        (name, told, title, told_at),
    )


async def _is_missing(cur, was: dict, now) -> None:
    since = was["missing_since"]
    if since is None:
        await cur.execute(
            "UPDATE nettrades_alert SET missing_since = %s WHERE name = %s",
            (now, was["name"]),
        )
    elif was["told"] and now - since >= OVER_AFTER:
        await _tell(cur, "alert_over", "info", f"Over: {was['title']}", "")
        await cur.execute(
            "UPDATE nettrades_alert SET told = '{}' WHERE name = %s", (was["name"],)
        )
    elif now - since >= FORGET_AFTER:
        await cur.execute("DELETE FROM nettrades_alert WHERE name = %s", (was["name"],))


async def look(pool: Any, *, now: Optional[dt.datetime] = None) -> None:
    """Ask Alertmanager, and tell what people don't know yet."""
    if _url is None:
        return
    found = _by_name(await _active())
    now = now or dt.datetime.now(dt.timezone.utc)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT name, told, title, told_at, missing_since FROM nettrades_alert"
            " FOR UPDATE"
        )
        known = {r["name"]: r for r in await cur.fetchall()}
        for name in sorted(found):
            await _is_there(cur, name, found[name], known.get(name, {}), now)
        for name in sorted(set(known) - set(found)):
            await _is_missing(cur, known[name], now)


@jobs.job(
    JOB,
    "Tells administrators and operators of the alerts of the monitoring",
    every=60,
    timeout=60,
    attempts=1,
)
async def _look(work: jobs.Work) -> None:
    await look(work.pool)
