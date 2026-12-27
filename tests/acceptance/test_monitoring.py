"""The administrator sees how busy the Coordinator is, and is warned.

LOOK FOR: a dashboard without data looks the same as a quiet system. These tests
ask whether the numbers arrive.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import base64
import time

import pytest
from target import ROOT, Browser

pytestmark = pytest.mark.on_host

ask = Browser(follow=False).ask


@pytest.fixture(scope="module", autouse=True)
def _is_on(target):
    said = target.run("bash", ROOT / "scripts" / "nettrades", "modules").stdout
    if "monitoring  on" not in said:
        pytest.skip("the module monitoring is off")


def _signed_in(target, setting) -> dict:
    who = f"admin:{target.settings[setting]}".encode()
    return {"Authorization": f"Basic {base64.b64encode(who).decode()}"}


def _prometheus(target, path) -> dict:
    me = _signed_in(target, "PROMETHEUS_PASSWORD")
    said = ask("GET", f"http://127.0.0.1:9090/api/v1/{path}", headers=me)
    assert said.status == 200, said.status
    return said.json()["data"]


@pytest.mark.scenario("monitoring.numbers")
def test_the_numbers_need_a_password(target):
    assert ask("GET", "http://127.0.0.1:9090/api/v1/targets").status == 401


@pytest.mark.scenario("monitoring.numbers")
def test_every_service_that_is_watched_answers(target):
    for _ in range(20):  # the first round after a start takes a minute
        targets = _prometheus(target, "targets?state=active")["activeTargets"]
        away = {
            t["labels"]["job"]: t["lastError"] for t in targets if t["health"] != "up"
        }
        if targets and not away:
            return
        time.sleep(5)
    assert targets
    assert away == {}


@pytest.mark.scenario("monitoring.dashboards")
def test_the_dashboards_reach_the_numbers(target):
    me = _signed_in(target, "GRAFANA_PASSWORD")
    grafana = "http://127.0.0.1:3001/api"
    sources = ask("GET", f"{grafana}/datasources", headers=me)
    assert sources.status == 200, sources.status
    assert sources.json()
    for source in sources.json():
        path = f"{grafana}/datasources/uid/{source['uid']}/health"
        assert ask("GET", path, headers=me).json()["status"] == "OK", source["name"]
    assert ask("GET", f"{grafana}/search?type=dash-db", headers=me).json()


@pytest.mark.scenario("monitoring.alerts")
def test_the_rules_for_alerts_are_loaded_and_reach_the_sender(target):
    rules = _prometheus(target, "rules")["groups"]
    assert [r["name"] for g in rules for r in g["rules"] if r["type"] == "alerting"]
    assert _prometheus(target, "alertmanagers")["activeAlertmanagers"]
    assert ask("GET", "http://127.0.0.1:9093/-/ready").status == 200
