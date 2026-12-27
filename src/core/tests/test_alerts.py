"""#624: the alerts of the monitoring reach administrators and operators.

Alertmanager is a stand-in here that answers like API v2. Covered: what is told
and when, in one notification for each name; an end is told only when the alert
stays away; nothing is lost when Alertmanager is away; without the module
nobody is asked; and the files of the platform fit together."""

from __future__ import annotations

import datetime as dt

import httpx
import pytest
import yaml

import alerts
import jobs
import mail
import notifications
from conftest import REPO
from test_application_keys import execute, infra, rows, run

__all__ = ["infra"]
START = dt.datetime(2026, 12, 1, 12, tzinfo=dt.timezone.utc)
DOCKER = REPO / "deploy" / "docker"


def alert(name, instance="", severity="warning", summary="", **annotations):
    return {
        "fingerprint": f"{name}-{instance}",
        "labels": {"alertname": name, "severity": severity, "instance": instance},
        "annotations": {"summary": summary or f"{name} is wrong"} | annotations,
        "startsAt": "2026-12-01T12:00:00Z",
        "status": {"state": "active", "silencedBy": [], "inhibitedBy": []},
    }


class Alertmanager:
    def __init__(self):
        self.active, self.status, self.asked = [], 200, []

    def answer(self, request):
        self.asked.append(request.url)
        if self.status is None:
            raise httpx.ConnectError("no route to 10.9.8.7")
        return httpx.Response(self.status, json=self.active)


@pytest.fixture
def manager():
    made = Alertmanager()
    alerts.configure("http://alertmanager:9093", httpx.MockTransport(made.answer))
    yield made
    alerts.configure(None)


def look(dsn, minutes=0):
    now = START + dt.timedelta(minutes=minutes)
    run(dsn, lambda p: alerts.look(p, now=now))


def told(dsn):
    """What people were told since the last call."""
    found = rows(
        dsn,
        "SELECT kind, severity, title, body FROM nettrades_notification"
        " ORDER BY created_at, title",
    )
    execute(dsn, "DELETE FROM nettrades_notification")
    return found


def test_a_new_alert_is_told_once_and_so_is_its_end(infra, manager):
    manager.active = [
        alert("DiskAlmostFull", "server-1", description="4% free on server-1")
    ]
    look(infra)
    assert dict(manager.asked[0].params) == {
        "active": "true",
        "silenced": "true",
        "inhibited": "false",
    }
    assert told(infra) == [
        ("alert", "warning", "DiskAlmostFull is wrong", "4% free on server-1")
    ]
    for minute in range(1, 4):
        look(infra, minute)
    assert told(infra) == []
    manager.active = []
    look(infra, 4)
    look(infra, 8)
    assert told(infra) == []  # it may only have started again
    look(infra, 9)
    assert told(infra) == [("alert_over", "info", "Over: DiskAlmostFull is wrong", "")]
    look(infra, 10)
    assert told(infra) == []
    look(infra, 60 * 25)
    assert rows(infra, "SELECT * FROM nettrades_alert") == []


def test_a_restart_of_alertmanager_ends_nothing(infra, manager):
    manager.active = there = [alert("PostgresDown", severity="critical")]
    look(infra)
    told(infra)
    manager.active = []
    look(infra, 1)
    manager.active = there
    for minute in (2, 3, 30):
        look(infra, minute)
    assert told(infra) == []


def test_many_of_one_name_are_one_notification(infra, manager):
    manager.active = [alert("TargetDown", f"gpu-{i:02}:9100") for i in range(12)]
    look(infra)
    ((_, _, title, body),) = told(infra)
    assert title == "TargetDown is wrong (and 11 more)"
    assert body.count("\n") == 10 and body.endswith("And 2 more.")
    assert "gpu-00:9100: TargetDown is wrong" in body
    # Another one: after an hour, with the new one first.
    manager.active.append(alert("TargetDown", "a-new-one"))
    look(infra, 59)
    assert told(infra) == []
    look(infra, 60)
    ((_, _, title, body),) = told(infra)
    assert body.startswith("a-new-one: ") and "12 more" in title


def test_one_that_comes_and_goes_is_told_once_an_hour(infra, manager):
    there, minute = [alert("PostgresRestart")], 0
    for _ in range(3):
        for manager.active, minutes in ((there, 2), ([], 8)):
            for _ in range(minutes):
                look(infra, minute)
                minute += 1
    assert [kind for kind, *_ in told(infra)] == ["alert", "alert_over"]
    manager.active = there
    look(infra, 61)
    assert [kind for kind, *_ in told(infra)] == ["alert"]


def test_a_silenced_alert_is_neither_told_nor_over(infra, manager):
    def silenced(*args, **kw):
        one = alert(*args, **kw)
        return one | {"status": {"state": "suppressed", "silencedBy": ["id"]}}

    manager.active = [silenced("DiskAlmostFull")]
    look(infra)
    manager.active = [alert("BackupTooOld", severity="critical")]
    look(infra)
    assert [t for _, _, t, _ in told(infra)] == ["BackupTooOld is wrong"]
    manager.active = [silenced("BackupTooOld", severity="critical")]
    for minute in (1, 30, 60 * 30):
        look(infra, minute)
    assert told(infra) == []
    # The silence ends, and it is still there a day later.
    manager.active = [alert("BackupTooOld", severity="critical")]
    look(infra, 60 * 31)
    assert [t for _, _, t, _ in told(infra)] == ["BackupTooOld is wrong"]


def test_only_a_critical_one_is_told_again_after_a_day(infra, manager):
    manager.active = [
        alert("BackupTooOld", severity="critical"),
        alert("DiskAlmostFull", severity="warning"),
    ]
    look(infra)
    assert [s for _, s, _, _ in told(infra)] == ["critical", "warning"]
    look(infra, 24 * 60 - 1)
    assert told(infra) == []
    look(infra, 24 * 60)
    assert [t for _, _, t, _ in told(infra)] == ["BackupTooOld is wrong"]


@pytest.mark.parametrize("status", [None, 503])
def test_when_alertmanager_is_away_the_job_says_it(infra, manager, status):
    manager.active = [alert("TargetDown")]
    look(infra)
    told(infra)
    manager.status = status
    with pytest.raises(jobs.JobFailed) as e:
        look(infra, 1)
    assert "Alertmanager" in str(e.value) and "10.9.8.7" not in str(e.value)
    manager.status = 200
    look(infra, 90)
    assert told(infra) == []


def test_what_an_alert_lacks_does_not_stop_the_others(infra, manager):
    manager.active = [
        {},
        "nonsense",
        {"labels": None, "annotations": 5, "fingerprint": None},
        alert("TargetDown", summary="x" * 900 + "\n"),
    ]
    look(infra)
    assert [t[:5] for _, _, t, _ in told(infra)] == ["Alert", "xxxxx"]


def test_without_the_module_nobody_is_asked(infra):
    env = {"ALERTMANAGER_URL": "http://alertmanager:9093"}
    try:
        alerts.configure_from(env | {"NETTRADES_MODULES": "models,monitoring"})
        assert alerts._url == "http://alertmanager:9093"
        for without in (env | {"NETTRADES_MODULES": "models"}, {}):
            alerts.configure_from(without)
            assert alerts._url is None
            look(infra)
    finally:
        alerts.configure(None)


def test_the_files_fit_together():
    """What the rules give is what is told, and Alertmanager sends nothing to
    somebody else."""
    rules = yaml.safe_load((DOCKER / "prometheus/rules/nettrades.yml").read_text())
    for rule in (r for g in rules["groups"] for r in g["rules"]):
        assert rule["annotations"]["summary"] and rule["annotations"]["description"]
        assert rule["labels"]["severity"] in notifications.SEVERITIES
    kept = yaml.safe_load((DOCKER / "alertmanager.yml").read_text())
    assert kept["receivers"] == [{"name": kept["route"]["receiver"]}]
    services = yaml.safe_load((DOCKER / "docker-compose.yaml").read_text())["services"]
    env = dict(e.split("=", 1) for e in services["langgraph-server"]["environment"])
    assert env["ALERTMANAGER_URL"] == "http://alertmanager:9093"
    assert "internal" in services["alertmanager"]["networks"]
    assert {"alert", "alert_over"} <= set(mail.KINDS)
    assert "alert" in mail.AT_FIRST and "alert_over" not in mail.AT_FIRST
