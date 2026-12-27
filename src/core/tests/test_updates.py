"""#602: the updates of the Coordinator, for its administrator.

Covered here, with a real database:
  - the updater's report goes in, and the administrator's choices come out,
    through the program that the updater starts;
  - only a new major version that is there can be approved; what was said last
    counts, here or on the server;
  - settings: each is checked, and what the server's file fixes stays;
  - administrators are told once about a new major version and about an update
    that didn't work; every update and every choice is recorded;
  - who may see and who may change.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import test_application_keys as keys
import updates
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
CORE = Path(updates.__file__).parent
LONG_AGO = "2026-01-02T03:04:05.123456789Z"  # as Go writes it
REPORT = {
    "installed": "1.4.0",
    "available": "1.4.0",
    "result": "it is installed already",
    "checked_at": LONG_AGO,
    "policy": {
        "automatic": True,
        "channel": "stable",
        "window_start": "02:00",
        "window_end": "04:00",
        "defer_days": 0,
    },
    "fixed": [],
    "time_zone": "UTC",
    "history": [],
}
NEXT = {
    "version": "2.0.0",
    "published": LONG_AGO,
    "changes": ["Sign-in looks different."],
    "result": "it is a new major version, which an administrator approves first",
}


def report(**changed):
    return copy.deepcopy(REPORT | changed)


def tell(dsn, **changed):
    return run(dsn, lambda p: updates.exchange(p, report(**changed)))


def look(dsn):
    return run(dsn, updates.overview)


def decide(dsn, major, by="ada"):
    run(dsn, lambda p: updates.decide(p, major, changed_by=by))


def change(dsn, by="ada", **given):
    run(dsn, lambda p: updates.change_settings(p, given, changed_by=by))


def told(dsn):
    sql = (
        "SELECT severity, title, roles FROM nettrades_notification ORDER BY created_at"
    )
    return rows(dsn, sql)


def recorded(dsn):
    return rows(
        dsn,
        "SELECT action, target, changed_by FROM nettrades_audit"
        " WHERE domain = 'update' ORDER BY entry",
    )


def attempt(result, to="1.5.0", minutes=0, **more):
    at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes)
    return {
        "at": at.isoformat(),
        "from": "1.4.0",
        "to": to,
        "result": result,
        "seconds": 60,
        "by_hand": False,
        **more,
    }


def test_without_an_updater(infra):
    found = look(infra)
    assert (found["updater"], found["report"], found["decision"]) == (False, None, None)
    for work in (
        lambda: decide(infra, 2),
        lambda: change(infra, automatic=False),
        lambda: run(infra, lambda p: updates.ask(p, "check", changed_by="ada")),
    ):
        with pytest.raises(updates.Conflict):
            work()


def console(dsn, raw: str):
    return subprocess.run(
        [sys.executable, "update_console.py"],
        input=raw,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=CORE,
        env={"PATH": os.environ["PATH"], "INFRA_DATABASE_URL": dsn},
    )


def test_the_program_that_the_updater_starts(infra):
    done = console(infra, json.dumps(report(next=NEXT)))
    assert (done.returncode, done.stderr) == (0, "")
    assert json.loads(done.stdout) == {
        "settings": None,
        "approval": None,
        "asked": None,
    }
    decide(infra, 2)
    change(infra, window_start="01:30")
    run(infra, lambda p: updates.ask(p, "install", changed_by="service:Ada"))
    answer = json.loads(console(infra, json.dumps(report(next=NEXT))).stdout)
    assert answer["settings"] == {"window_start": "01:30"}
    assert (answer["approval"]["major"], answer["asked"]["what"]) == (2, "install")
    assert answer["asked"]["by"] == "Ada"
    assert dt.datetime.fromisoformat(answer["approval"]["at"]).tzinfo

    for wrong in ("", "[]", "{}", '{"installed": 1}', json.dumps(report(history=[{}]))):
        done = console(infra, wrong)
        assert (done.returncode, done.stdout) == (1, ""), wrong
        assert "not a report" in done.stderr
    # What is wrong with the database is not said with its address.
    away = "postgresql://ada:secret@127.0.0.1:1/x?connect_timeout=1"
    done = console(away, json.dumps(report()))
    assert done.returncode == 1 and "secret" not in done.stderr


def test_only_what_is_there_can_be_approved(infra):
    tell(infra)
    with pytest.raises(updates.Conflict, match="no new major version"):
        decide(infra, 2)
    tell(infra, next=NEXT)
    with pytest.raises(updates.Conflict, match="is 2, not 3"):
        decide(infra, 3)
    with pytest.raises(updates.Conflict, match="is approved"):
        decide(infra, 0)
    decide(infra, 2)
    decide(infra, 2, by="bob")  # it is approved already
    assert look(infra)["decision"]["by"] == "ada"
    decide(infra, 0, by="bob")
    assert look(infra)["decision"]["major"] == 0
    assert tell(infra, next=NEXT)["approval"]["major"] == 0
    assert recorded(infra) == [
        ("approve", "version 2", "ada"),
        ("withdraw", "version 2", "bob"),
    ]


def test_what_was_said_last_counts(infra):
    now = dt.datetime.now(dt.timezone.utc)
    there = {"major": 2, "by": "root", "at": now.isoformat()}
    tell(infra, next=NEXT, approval=there)
    assert look(infra)["decision"] == there | {"where": "server"}
    decide(infra, 0)
    assert look(infra)["decision"]["where"] == "here"
    decide(infra, 2)
    later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=5)).isoformat()
    tell(infra, next=NEXT, approval={"major": 0, "by": "root", "at": later})
    assert look(infra)["decision"] == {
        "major": 0,
        "by": "root",
        "at": later,
        "where": "server",
    }


def test_settings(infra):
    tell(infra, fixed=["channel", "window_end"])
    change(infra, automatic=False, defer_days=3)
    change(infra, automatic=None)  # the default again
    change(infra, defer_days=3)  # nothing new
    assert tell(infra, fixed=["channel", "window_end"])["settings"] == {"defer_days": 3}
    for given in (
        {"automatic": 1},
        {"channel": "x"},
        {"window_start": "24:00"},
        {"window_start": "2:00"},
        {"defer_days": 31},
        {"defer_days": True},
        {"feed": "https://example.org"},
        {"window_start": "04:00"},  # when the hours of the server's file end
    ):
        with pytest.raises(updates.Invalid):
            change(infra, **given)
    with pytest.raises(updates.Conflict, match="channel is set on the server"):
        change(infra, channel="early", automatic=False)
    assert look(infra)["settings"] == {"defer_days": 3}
    assert len(recorded(infra)) == 2


def test_a_wish_is_open_until_the_updater_came(infra):
    tell(infra)
    run(infra, lambda p: updates.ask(p, "check", changed_by="ada"))
    assert look(infra)["asked"]["what"] == "check"
    assert tell(infra)["asked"]["what"] == "check"
    assert look(infra)["asked"] is None
    tell(infra, installing="1.5.0")
    with pytest.raises(updates.Conflict, match="being installed"):
        run(infra, lambda p: updates.ask(p, "install", changed_by="ada"))


def test_administrators_are_told_once(infra):
    old = attempt("went back", minutes=-600)
    tell(infra, history=[old])  # from before there was this screen
    assert told(infra) == []
    for _ in range(3):
        tell(infra, history=[old], next=NEXT)
    assert told(infra) == [
        ("info", "Version 2.0.0 is there and waits for you", ["admin"])
    ]
    decide(infra, 2)
    tell(infra, history=[old], next=NEXT | {"version": "2.0.1"})
    assert len(told(infra)) == 1  # version 2 is approved

    failed = attempt("went back", reason="health gate: no answer")
    good = attempt("installed", to="1.5.1", minutes=1)
    by_hand = attempt("went back", to="1.4.0", minutes=2, by_hand=True)
    for history in ([failed, old], [failed, old], [by_hand, good, failed, old]):
        tell(infra, history=history)
    assert told(infra)[1:] == [
        ("warning", "The update to version 1.5.0 didn't work", ["admin"])
    ]
    tell(infra, history=[attempt("needs help", to="1.6.0", minutes=3)])
    assert told(infra)[-1][0] == "critical"
    assert [r for r in recorded(infra) if r[2] == "system"] == [
        ("went_back", "1.5.0", "system"),
        ("went_back", "1.5.0", "system"),
        ("installed", "1.5.1", "system"),
        ("went_back", "1.4.0", "system"),
        ("needs_help", "1.6.0", "system"),
    ]


def test_an_updater_that_does_not_come(infra):
    tell(infra)
    assert not look(infra)["silent"]
    execute(
        infra, "UPDATE nettrades_update SET reported_at = now() - interval '2 hours'"
    )
    assert look(infra)["silent"]


def test_the_api(coordinator):
    c, dsn = coordinator
    tell(dsn, next=NEXT)
    operator, _ = sign_in(c, dsn, "oli", "operator")
    member, _ = sign_in(c, dsn, "mia", "member")
    admin, _ = sign_in(c, dsn, "ada", "admin")
    found = c.get("/updates", headers=operator).json()
    assert found["report"]["next"]["version"] == "2.0.0"
    assert found["may_change"] is False
    assert c.get("/updates", headers=member).status_code == 403
    assert c.get("/updates").status_code == 401
    approve = {"major": 2}
    r = c.put("/updates/approval", json=approve, headers=operator)
    assert r.status_code == 403

    assert c.get("/updates", headers=admin).json()["may_change"] is True
    r = c.put("/updates/approval", json=approve, headers=admin)
    assert r.status_code == 200 and r.json()["decision"]["major"] == 2
    assert not r.json()["decision"]["by"].startswith("prn_")
    r = c.delete("/updates/approval", headers=admin)
    assert r.json()["decision"]["major"] == 0
    assert c.delete("/updates/approval", headers=admin).status_code == 409
    r = c.put("/updates/settings", json={"window_start": "01:00"}, headers=SERVICE)
    assert r.json()["settings"] == {"window_start": "01:00"}
    for wrong in ({"window_start": "9"}, {"pin": "1.0.0"}, {"automatic": "yes"}):
        r = c.put("/updates/settings", json=wrong, headers=admin)
        assert r.status_code == 422, wrong
    r = c.post("/updates/requests", json={"what": "check"}, headers=admin)
    assert (r.status_code, r.json()["asked"]["what"]) == (202, "check")
    r = c.post("/updates/requests", json={"what": "rm"}, headers=admin)
    assert r.status_code == 422
