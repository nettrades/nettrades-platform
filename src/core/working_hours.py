# =============================================================================
# FILE: src/core/working_hours.py
# PURPOSE:
#   When the organisation works (#174, docs/developer/node-host-safety.md
#   section 6). What needs a lot of the computers waits for the time outside
#   these hours. It is about the organisation and never about a person: who
#   works when is asked and kept nowhere.
#
#       {"time_zone": "Europe/London",
#        "week": {"mon": [["08:00", "18:00"]], "fri": [["22:00", "06:00"]]},
#        "closed": [{"first": "2026-12-24", "last": "2027-01-02",
#                    "name": "Winter break"}],
#        "holidays": {"country": "GB", "part": "ENG"}}
#
#   - A day that isn't in "week" is free. Several times a day are possible. One
#     that ends before it begins goes on into the next day, and "24:00" is the
#     end of a day.
#   - A closure is whole days, the first and the last one included. It counts
#     by the date of the moment, so a night shift ends at midnight before it.
#   - "holidays" may be left out. With it, the public holidays of a country, or
#     of a part of it, are closures too: those of every year, so that nobody
#     has to add them again. They come from the package "holidays", which is
#     part of the program and asks nothing on the internet.
#   - Everything is the local time of the time zone. The clocks going forward
#     and back is the time-zone database's work: 08:00 stays 08:00.
#
#   Nothing is set at first. Then nothing waits, as without this file.
#
#   Stored as one setting (nettrades_setting, "organisation.working_hours"),
#   and recorded with the changes of the settings.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import functools
import logging
import re
import time
import zoneinfo
from typing import Any, Optional

import holidays as public_holidays
from psycopg.rows import dict_row

import settings

_logger = logging.getLogger(__name__)

KEY = "organisation.working_hours"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # as weekday() counts
TIMES_MAX = 6  # in one day
CLOSED_MAX = 400
CLOSED_DAYS_MAX = 366  # one closure
NAME_MAX = 100
# How far into the future the next change is looked for.
LOOK_DAYS = CLOSED_DAYS_MAX + 8
_TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
_DAY_MINUTES = 24 * 60
# The background jobs ask with every look at their queue.
REMEMBER_SECONDS = 30.0


class Invalid(ValueError):
    """Hours that can't be; the text says why."""


# -----------------------------------------------------------------------------
# Checking what somebody typed
# -----------------------------------------------------------------------------
@functools.cache
def time_zones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


def _minutes(text: Any, *, end: bool = False) -> int:
    if end and text == "24:00":
        return _DAY_MINUTES
    if not isinstance(text, str) or not _TIME.fullmatch(text):
        raise Invalid("a time is written as 08:00")
    return int(text[:2]) * 60 + int(text[3:])


def _date(text: Any) -> dt.date:
    try:
        day = dt.date.fromisoformat(text)
        if text == day.isoformat():
            return day
    except (TypeError, ValueError):
        pass
    raise Invalid("a day is written as 2026-12-24")


def _spans(week: dict) -> list[tuple[int, int]]:
    """The times as minutes of the week, in order. Those that go into the next
    day end later than their day does, on Sunday later than the week."""
    out = []
    for n, day in enumerate(DAYS):
        for start, end in week.get(day, ()):
            a, b = _minutes(start), _minutes(end, end=True)
            if a == b:
                raise Invalid(f"{day}: a time begins and ends at {start}")
            out.append((n * _DAY_MINUTES + a, (n + (b < a)) * _DAY_MINUTES + b))
    return sorted(out)


def validate(hours: Any) -> dict:
    """The hours, checked and in order. Raises Invalid."""
    needed = {"time_zone", "week", "closed"}
    if not isinstance(hours, dict) or set(hours) - {"holidays"} != needed:
        raise Invalid("exactly time_zone, week and closed are needed, and holidays")
    zone, week, closed = hours["time_zone"], hours["week"], hours["closed"]
    if not isinstance(zone, str) or zone not in time_zones():
        raise Invalid("time_zone is a name such as Europe/London")
    if not isinstance(week, dict) or not set(week) <= set(DAYS):
        raise Invalid(f"week has the days {', '.join(DAYS)}")
    clean = {}
    for day in DAYS:
        times = week.get(day, [])
        if not isinstance(times, list) or len(times) > TIMES_MAX:
            raise Invalid(f"{day}: at most {TIMES_MAX} times")
        if not all(isinstance(t, list) and len(t) == 2 for t in times):
            raise Invalid(f"{day}: each time is [from, to]")
        if times:
            clean[day] = sorted(times, key=lambda t: _minutes(t[0]))
    spans = _spans(clean)
    if not spans:
        raise Invalid("no day has working hours")
    # The first one of the week follows the last one of the week before.
    whole = len(DAYS) * _DAY_MINUTES
    after = [*spans[1:], (spans[0][0] + whole, 0)]
    for (_, end), (start, _) in zip(spans, after):
        if start < end:
            raise Invalid("two times overlap")
    if not isinstance(closed, list) or len(closed) > CLOSED_MAX:
        raise Invalid(f"at most {CLOSED_MAX} closures")
    out = {"time_zone": zone, "week": clean, "closed": _closures(closed)}
    if hours.get("holidays") is not None:
        out["holidays"] = _place(hours["holidays"])
    return out


def _place(place: Any) -> dict:
    """The country, and the part of it, whose public holidays count."""
    if not isinstance(place, dict) or set(place) != {"country", "part"}:
        raise Invalid("holidays needs exactly country and part")
    country, part = place["country"], place["part"]
    if not isinstance(country, str) or country not in countries():
        raise Invalid("country is a code of two letters, such as GB")
    if part is not None and part not in [p["code"] for p in countries()[country]]:
        raise Invalid(f"this part of {country} isn't known")
    return {"country": country, "part": part}


def _closures(closed: list) -> list[dict]:
    out = []
    for c in closed:
        if not isinstance(c, dict) or set(c) != {"first", "last", "name"}:
            raise Invalid("each closure needs exactly first, last and name")
        first, last, name = _date(c["first"]), _date(c["last"]), c["name"]
        if not 0 <= (last - first).days < CLOSED_DAYS_MAX:
            raise Invalid(
                f"a closure ends on its first day or later, {CLOSED_DAYS_MAX} days at most"
            )
        if not isinstance(name, str) or len(name) > NAME_MAX or not name.isprintable():
            raise Invalid(f"the name of a closure has {NAME_MAX} characters at most")
        out.append({"first": c["first"], "last": c["last"], "name": name.strip()})
    return sorted(out, key=lambda c: (c["first"], c["last"]))


# -----------------------------------------------------------------------------
# Public holidays
# -----------------------------------------------------------------------------
@functools.cache
def countries() -> dict[str, list[dict]]:
    """Every country whose holidays are known, by its code of two letters
    (ISO 3166-1), with the parts that have holidays of their own."""
    out = {}
    for code, parts in public_holidays.list_supported_countries(
        include_aliases=False
    ).items():
        names = public_holidays.country_holidays(code).get_subdivision_aliases()
        found = [{"code": p, "name": (names.get(p) or [p])[0]} for p in parts]
        out[code] = sorted(found, key=lambda p: p["name"])
    return out


# Asked with every look at the working hours, for this year and the next.
@functools.lru_cache(maxsize=256)
def holidays_of(country: str, part: Optional[str], year: int) -> dict[str, str]:
    """{"2027-01-01": "New Year's Day"}: the public holidays of a year."""
    found = public_holidays.country_holidays(
        country, subdiv=part, years=year, language="en_US"
    )
    return {day.isoformat(): name for day, name in sorted(found.items())}


def next_holidays(country: str, part: Optional[str], today: dt.date) -> list[dict]:
    """The public holidays of the twelve months from today, in order."""
    place = _place({"country": country, "part": part})
    end = (today + dt.timedelta(days=365)).isoformat()
    return [
        {"day": day, "name": name}
        for year in (today.year, today.year + 1)
        for day, name in holidays_of(place["country"], place["part"], year).items()
        if today.isoformat() <= day < end
    ]


# -----------------------------------------------------------------------------
# What a moment is
# -----------------------------------------------------------------------------
def working(hours: dict, at: dt.datetime) -> bool:
    """Whether the organisation works at this moment (which has a time zone)."""
    local = at.astimezone(zoneinfo.ZoneInfo(hours["time_zone"]))
    today = local.date().isoformat()
    if any(c["first"] <= today <= c["last"] for c in hours["closed"]):
        return False
    place = hours.get("holidays")
    if place and today in holidays_of(place["country"], place["part"], local.year):
        return False
    minute = local.weekday() * _DAY_MINUTES + local.hour * 60 + local.minute
    whole = len(DAYS) * _DAY_MINUTES
    # Sunday's night shift ends on Monday, in the next week.
    return any(
        a <= m < b for a, b in _spans(hours["week"]) for m in (minute, minute + whole)
    )


def next_change(hours: dict, at: dt.datetime) -> Optional[dt.datetime]:
    """When that ends which is now: the first moment from which working() says
    something else. None when it is further away than anybody plans."""
    zone = zoneinfo.ZoneInfo(hours["time_zone"])
    now, first = working(hours, at), at.astimezone(zone).date()
    minutes = {0}  # closures and holidays begin and end at midnight
    for a, b in _spans(hours["week"]):
        minutes |= {a % _DAY_MINUTES, b % _DAY_MINUTES}
    for n in range(LOOK_DAYS):
        day = first + dt.timedelta(days=n)
        moments = set()
        for m in minutes:
            wall = dt.datetime.combine(day, dt.time(m // 60, m % 60), zone)
            # An hour that comes twice has the time twice. One that the clocks
            # leave out is as good as the end of the gap, a day has only one.
            moments |= {
                wall.replace(fold=fold).astimezone(dt.timezone.utc) for fold in (0, 1)
            }
        moments |= _jumps(zone, day)
        for moment in sorted(moments):
            if moment > at and working(hours, moment) != now:
                return moment
    return None


def _jumps(zone: zoneinfo.ZoneInfo, day: dt.date) -> set[dt.datetime]:
    """The moments of a day at which the clocks change."""
    moment, end = (
        dt.datetime.combine(d, dt.time(), zone).astimezone(dt.timezone.utc)
        for d in (day, day + dt.timedelta(days=1))
    )
    out, offset = set(), moment.astimezone(zone).utcoffset()
    while (moment := moment + dt.timedelta(minutes=15)) <= end:
        if (now := moment.astimezone(zone).utcoffset()) != offset:
            out.add(moment)
            offset = now
    return out


# -----------------------------------------------------------------------------
# Store
# -----------------------------------------------------------------------------
async def read(pool) -> dict:
    """{"hours", "changed_by", "changed_at"}; hours is None when nothing is
    set. Raises psycopg.Error when it can't be read."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT value AS hours, changed_by, changed_at"
                " FROM nettrades_setting WHERE key = %s",
                (KEY,),
            )
            row = await cur.fetchone()
    return row or {"hours": None, "changed_by": None, "changed_at": None}


async def change(pool, hours: Optional[dict], *, changed_by: str) -> None:
    """Set the hours; None: there are none any more. Raises Invalid, or
    psycopg.Error if they could not be saved; nothing has changed then."""
    global _known
    new = None if hours is None else validate(hours)
    await settings.store(pool, KEY, new, changed_by=changed_by)
    _known = None
    _logger.warning("the working hours were changed by %s", changed_by)


_known: Optional[tuple[float, Optional[dict]]] = None


def forget() -> None:
    """Read them again with the next question: a test starts."""
    global _known
    _known = None


async def quiet_now(pool) -> bool:
    """Whether something big may start now: outside the working hours, or when
    there are none. Read again after REMEMBER_SECONDS."""
    global _known
    if _known is None or time.monotonic() >= _known[0]:
        hours = (await read(pool))["hours"]
        _known = (time.monotonic() + REMEMBER_SECONDS, hours)
    hours = _known[1]
    return hours is None or not working(hours, dt.datetime.now(dt.timezone.utc))
