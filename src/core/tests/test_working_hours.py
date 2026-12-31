"""#174: when the organisation works, and what waits for the end of it.

Covered here:
  - moments: several times a day, night shifts, closures, other time zones,
    and the two days a year on which the clocks change;
  - next_change() agrees with working() minute by minute;
  - hours that can't be are refused with the reason;
  - a big background job waits until the hours are over, a day at most, and
    can still be started by hand;
  - the API: who may do what, and the change record.
"""

from __future__ import annotations

import copy
import datetime as dt

import pytest

import jobs
import test_jobs
import working_hours as wh
from test_application_keys import SERVICE, rows, sign_in

infra, add, coordinator = test_jobs.infra, test_jobs.add, test_jobs.coordinator
UTC = dt.timezone.utc
OFFICE = {
    "time_zone": "Europe/London",
    "week": {d: [["08:00", "12:30"], ["13:30", "18:00"]] for d in wh.DAYS[:5]},
    "closed": [{"first": "2026-12-24", "last": "2027-01-03", "name": "Winter"}],
}
NIGHTS = {
    "time_zone": "Asia/Kolkata",
    "week": {"wed": [["22:00", "06:00"]], "sun": [["20:00", "04:00"]]},
    "closed": [],
}


@pytest.fixture(autouse=True)
def fresh():
    wh.forget()
    yield
    wh.forget()


def at(text, zone="Europe/London", fold=0):
    local = dt.datetime.fromisoformat(text).replace(
        tzinfo=wh.zoneinfo.ZoneInfo(zone), fold=fold
    )
    return local.astimezone(UTC)


# -----------------------------------------------------------------------------
# Moments
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "moment, works",
    [
        ("2026-12-07T07:59", False),  # a Monday
        ("2026-12-07T08:00", True),
        ("2026-12-07T12:30", False),
        ("2026-12-07T13:30", True),
        ("2026-12-07T18:00", False),
        ("2026-12-12T10:00", False),  # Saturday
        ("2026-12-23T10:00", True),
        ("2026-12-24T10:00", False),  # closed, the first day
        ("2027-01-01T10:00", False),
        ("2027-01-04T10:00", True),
        ("2026-07-06T08:00", True),  # in summer it is 08:00 there too
        ("2026-07-06T07:59", False),
    ],
)
def test_an_office(moment, works):
    assert wh.working(OFFICE, at(moment)) is works


@pytest.mark.parametrize(
    "moment, works",
    [
        ("2026-12-09T21:59", False),
        ("2026-12-09T22:00", True),
        ("2026-12-10T05:59", True),
        ("2026-12-10T06:00", False),
        ("2026-12-13T23:00", True),  # Sunday
        ("2026-12-14T03:59", True),  # and on into the next week
        ("2026-12-14T04:00", False),
    ],
)
def test_a_night_shift_goes_on_into_the_next_day(moment, works):
    assert wh.working(NIGHTS, at(moment, "Asia/Kolkata")) is works


def test_a_closure_ends_the_night_at_midnight():
    hours = {
        **NIGHTS,
        "closed": [{"first": "2026-12-10", "last": "2026-12-10", "name": ""}],
    }
    assert wh.working(hours, at("2026-12-09T23:59", "Asia/Kolkata"))
    assert not wh.working(hours, at("2026-12-10T00:00", "Asia/Kolkata"))


def test_what_is_now_ends_when_it_says():
    assert wh.next_change(OFFICE, at("2026-12-07T09:00")) == at("2026-12-07T12:30")
    assert wh.next_change(OFFICE, at("2026-12-11T18:00")) == at("2026-12-14T08:00")
    assert wh.next_change(OFFICE, at("2026-12-23T18:00")) == at("2027-01-04T08:00")


def test_who_always_works_has_no_next_change():
    always = {
        "time_zone": "UTC",
        "week": {d: [["00:00", "24:00"]] for d in wh.DAYS},
        "closed": [],
    }
    assert wh.validate(always) == always
    assert wh.next_change(always, at("2026-12-07T09:00")) is None


@pytest.mark.parametrize(
    "zone, day",
    [
        ("Europe/London", "2026-03-29"),  # an hour is left out
        ("Europe/London", "2026-10-25"),  # an hour comes twice
        ("Australia/Lord_Howe", "2026-04-05"),  # half an hour does
        ("Africa/Cairo", "2026-04-24"),  # the clocks change at midnight
        ("America/New_York", "2026-11-01"),
    ],
)
def test_when_the_clocks_change_both_agree_minute_by_minute(zone, day):
    """A shift that begins in the hour that is left out or comes twice."""
    name = wh.DAYS[dt.date.fromisoformat(day).weekday()]
    hours = {
        "time_zone": zone,
        "week": {name: [["00:15", "00:45"], ["01:30", "02:15"], ["03:00", "05:00"]]},
        "closed": [],
    }
    assert wh.validate(hours) == hours
    start = at(f"{day}T00:00", zone) - dt.timedelta(hours=2)
    minutes = [start + dt.timedelta(minutes=n) for n in range(10 * 60)]
    states = [wh.working(hours, m) for m in minutes]
    changes = [m for m, a, b in zip(minutes[1:], states, states[1:]) if a != b]
    assert len(changes) >= 4
    found, now = [], start
    while (now := wh.next_change(hours, now)) <= minutes[-1]:
        found.append(now)
    assert found == changes


# -----------------------------------------------------------------------------
# What can't be
# -----------------------------------------------------------------------------
def test_the_times_of_a_day_are_put_in_order():
    given = copy.deepcopy(OFFICE)
    given["week"]["mon"].reverse()
    assert wh.validate(given) == OFFICE


@pytest.mark.parametrize(
    "change, says",
    [
        ({"time_zone": "Mars/Olympus"}, "Europe/London"),
        ({"time_zone": "../../etc/passwd"}, "Europe/London"),
        ({"week": {}}, "no day"),
        ({"week": {"Monday": [["08:00", "18:00"]]}}, "mon, tue"),
        ({"week": {"mon": [["8:00", "18:00"]]}}, "written as 08:00"),
        ({"week": {"mon": [["24:00", "06:00"]]}}, "written as 08:00"),
        ({"week": {"mon": [["08:00", "08:00"]]}}, "begins and ends"),
        ({"week": {"mon": [["08:00", "12:00"], ["11:00", "13:00"]]}}, "overlap"),
        (
            {"week": {"mon": [["22:00", "06:00"]], "tue": [["05:00", "09:00"]]}},
            "overlap",
        ),
        (
            {"week": {"sun": [["22:00", "06:00"]], "mon": [["05:00", "09:00"]]}},
            "overlap",
        ),
        ({"week": {"mon": [["08:00", "18:00", "x"]]}}, "[from, to]"),
        ({"week": {"mon": [["01:00", "02:00"]] * 7}}, "at most 6"),
        (
            {"closed": [{"first": "2026-12-24", "last": "2026-12-23", "name": ""}]},
            "first day or later",
        ),
        ({"closed": [{"first": "24.12.2026", "last": "", "name": ""}]}, "2026-12-24"),
        (
            {"closed": [{"first": "2026-12-24", "last": "2026-12-24", "name": "a\nb"}]},
            "name",
        ),
        ({"who": "ada"}, "exactly"),
    ],
)
def test_hours_that_can_not_be_are_refused_with_the_reason(change, says):
    with pytest.raises(wh.Invalid) as e:
        wh.validate({**OFFICE, **change})
    assert says in str(e.value)


# -----------------------------------------------------------------------------
# What waits
# -----------------------------------------------------------------------------
ENGLAND = {"country": "GB", "part": "ENG"}


def test_public_holidays_are_closed_in_every_year():
    hours = wh.validate({**OFFICE, "holidays": ENGLAND})
    assert hours["holidays"] == ENGLAND
    for monday in ("2026-04-06", "2027-03-29", "2035-03-26"):  # Easter Monday
        assert not wh.working(hours, at(f"{monday} 10:00"))
        assert wh.working(wh.validate(OFFICE), at(f"{monday} 10:00"))
    # Scotland works on that day.
    scotland = wh.validate({**OFFICE, "holidays": {"country": "GB", "part": "SCT"}})
    assert wh.working(scotland, at("2027-03-29 10:00"))


def test_the_day_of_a_holiday_is_that_of_the_time_zone():
    # Christmas Day has begun in Auckland while it is Christmas Eve in London.
    always = {day: [["00:00", "24:00"]] for day in wh.DAYS}
    hours = {"time_zone": "Pacific/Auckland", "week": always, "closed": []}
    hours = wh.validate({**hours, "holidays": {"country": "NZ", "part": None}})
    assert not wh.working(hours, at("2029-12-24 12:00"))
    assert wh.working(hours, at("2029-12-24 10:00"))
    until = wh.next_change(hours, at("2029-12-24 10:00"))
    assert until == at("2029-12-25 00:00", "Pacific/Auckland")


@pytest.mark.parametrize(
    "place, says",
    [
        ({"country": "GB"}, "exactly country and part"),
        ("GB", "exactly country and part"),
        ({"country": "gb", "part": None}, "two letters"),
        ({"country": ["GB"], "part": None}, "two letters"),
        ({"country": "XX", "part": None}, "two letters"),
        ({"country": "GB", "part": "BY"}, "this part of GB isn't known"),
        ({"country": "GB", "part": ["ENG"]}, "this part of GB isn't known"),
    ],
)
def test_a_place_that_nobody_knows_is_refused(place, says):
    with pytest.raises(wh.Invalid, match=says):
        wh.validate({**OFFICE, "holidays": place})


def test_no_place_is_the_same_as_none():
    assert wh.validate({**OFFICE, "holidays": None}) == wh.validate(OFFICE)


def test_every_country_and_part_can_be_chosen():
    known = wh.countries()
    assert len(known) > 200
    assert {"code": "ENG", "name": "England"} in known["GB"]
    for country, parts in known.items():
        for part in [None, *(p["code"] for p in parts)]:
            assert isinstance(wh.holidays_of(country, part, 2027), dict)


def test_the_next_holidays_are_those_of_twelve_months():
    days = wh.next_holidays("GB", "ENG", dt.date(2026, 12, 26))
    assert days[0] == {"day": "2026-12-26", "name": "Boxing Day"}
    assert days[-1]["day"] == "2027-12-25"
    assert [d["day"] for d in days] == sorted(d["day"] for d in days)


def _round_the_clock(works):
    """Hours in which it is working time now, or isn't, whenever this runs."""
    today = dt.datetime.now(UTC).date()
    closed = {
        "first": str(today - dt.timedelta(days=1)),
        "last": str(today + dt.timedelta(days=1)),
        "name": "",
    }
    return {
        "time_zone": "UTC",
        "week": {d: [["00:00", "24:00"]] for d in wh.DAYS},
        "closed": [] if works else [closed],
    }


def _look(infra, add, hours, late="0 hours"):
    """What one look at the queue starts, of a big job and an ordinary one."""

    @add("big.job", "", every=3600, quiet=True)
    async def big(w):
        """Nothing to do."""

    @add("small.job", "", every=3600)
    async def small(w):
        """Nothing to do."""

    async def main(pool):
        if hours:
            await wh.change(pool, hours, changed_by="ada")
        r = test_jobs.runner(pool, slots=0)
        await r._know_the_jobs()
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE nettrades_job SET next_run_at = now() - %s::interval", (late,)
            )
        await r._housekeeping()
        started = []
        for name in ("big.job", "small.job"):
            if await test_jobs.states(pool, name):
                started.append(name)
        by_hand = "big.job" in started or await jobs.run_now(pool, "big.job")
        return started, by_hand

    return test_jobs.with_pool(infra, main)


def test_without_hours_nothing_waits(infra, add):
    assert _look(infra, add, None) == (["big.job", "small.job"], True)


def test_a_big_job_waits_for_the_end_of_the_hours(infra, add):
    # and an administrator can start it all the same
    assert _look(infra, add, _round_the_clock(True)) == (["small.job"], True)


def test_outside_the_hours_it_runs(infra, add):
    assert _look(infra, add, _round_the_clock(False))[0] == ["big.job", "small.job"]


def test_it_waits_a_day_at_most(infra, add):
    found = _look(infra, add, _round_the_clock(True), late="25 hours")
    assert found[0] == ["big.job", "small.job"]


def test_when_the_hours_can_not_be_read_the_jobs_run(infra, add, monkeypatch):
    async def broken(pool):
        raise OSError("away")

    monkeypatch.setattr(wh, "read", broken)
    assert _look(infra, add, None)[0] == ["big.job", "small.job"]


def test_big_jobs_are_marked(coordinator):
    client, _ = coordinator
    found = client.get("/jobs", headers=SERVICE).json()
    big = {j["name"] for j in found if j["quiet"]}
    assert {"audit.check", "conversations.expire", "ratings.prune"} <= big
    # Somebody waits for these.
    assert not {"people.erase", "mail.send", "monitoring.alerts"} & big


# -----------------------------------------------------------------------------
# The API
# -----------------------------------------------------------------------------
def test_the_api(coordinator):
    client, dsn = coordinator
    path = "/working-hours"
    nothing = client.get(path, headers=SERVICE).json()
    assert nothing["hours"] is None and nothing["until"] is None
    admin, ada = sign_in(client, dsn, "ada", "admin")
    said = client.put(path, json={"hours": OFFICE}, headers=admin)
    assert said.status_code == 200, said.text
    said = said.json()
    assert said["hours"] == OFFICE and said["changed_by"] == ada
    assert said["working_now"] in (True, False) and said["until"]
    assert said["may_change"] is True
    there = client.get(f"{path}/holidays", headers=admin).json()["countries"]
    assert {"code": "ENG", "name": "England"} in there["GB"]
    next_ones = client.get(f"{path}/holidays/GB?part=ENG", headers=admin).json()
    assert "Christmas Day" in {d["name"] for d in next_ones["days"]}
    unknown = client.get(f"{path}/holidays/GB?part=BY", headers=admin)
    assert unknown.status_code == 422 and "isn't known" in unknown.json()["detail"]
    bad = {**OFFICE, "time_zone": "Nowhere"}
    refused = client.put(path, json={"hours": bad}, headers=admin)
    assert refused.status_code == 422 and "Europe/London" in refused.json()["detail"]
    assert client.get(path, headers=admin).json()["hours"] == OFFICE
    # It isn't among the numbers of the settings, and not lost there either.
    listed = client.get("/settings", headers=admin).json()["settings"]
    assert wh.KEY not in {s["key"] for s in listed}
    assert client.put(f"/settings/{wh.KEY}", json={"value": 1}, headers=admin).status_code == 404  # fmt: skip
    gone = client.put(path, json={"hours": None}, headers=admin)
    assert gone.json()["hours"] is None
    record = rows(
        dsn,
        "SELECT previous, value FROM nettrades_setting_change WHERE key = %s"
        " ORDER BY id",
        wh.KEY,
    )
    assert [tuple(r) for r in record] == [(None, OFFICE), (OFFICE, None)]


@pytest.mark.parametrize("role, reads", [("member", 403), ("auditor", 200)])
def test_only_an_administrator_changes_them(coordinator, role, reads):
    client, dsn = coordinator
    who, _ = sign_in(client, dsn, "bob", role)
    said = client.get("/working-hours", headers=who)
    assert said.status_code == reads
    if reads == 200:
        assert said.json()["may_change"] is False
    for path in ("/working-hours/holidays", "/working-hours/holidays/GB"):
        assert client.get(path, headers=who).status_code == reads
    changed = client.put("/working-hours", json={"hours": None}, headers=who)
    assert changed.status_code == 403
    assert client.get("/working-hours").status_code == 401
