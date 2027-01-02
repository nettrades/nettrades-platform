"""The state in which the installer leaves the Coordinator's computer.

LOOK FOR: the difference between "the installer said so" and "it is so". These
tests ask the system.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

import pytest
from target import DEPLOY, ROOT

pytestmark = pytest.mark.on_host

# The settings whose value is a secret, by the end of their name
SECRET_NAMES = ("PASSWORD", "API_KEY", "SECRET", "TOKEN", "PRIVATE_KEY")


@pytest.mark.scenario("host.services")
def test_every_service_runs_and_stays_up(target):
    listing = target.run(
        "bash", ROOT / "scripts" / "compose.sh", "ps", "-a", "--format", "json"
    ).stdout
    services = [json.loads(x) for x in listing.splitlines() if x.startswith("{")]
    assert services
    wrong = {}
    for s in services:
        finished = s["State"] == "exited" and s["ExitCode"] == 0
        if s["Health"] == "unhealthy" or not (s["State"] == "running" or finished):
            wrong[s["Service"]] = s["Status"]
    assert wrong == {}


@pytest.mark.scenario("host.services")
def test_the_api_is_ready(target):
    assert target.service_api("GET", "/health").status == 200
    assert target.service_api("GET", "/ready").status == 200


@pytest.mark.scenario("host.services")
def test_the_server_reports_its_services(target):
    """The administrator sees on the web console what the test above sees here."""
    for _ in range(50):
        said = target.service_api("GET", "/service-desk").json()
        if said["server"] and not said["silent"]:
            break
        time.sleep(3)
    assert said["server"] and not said["silent"], "the server doesn't report"
    there = {s["service"]: s for s in said["services"]}
    assert there["postgres"]["state"] == "running"
    assert there["postgres"]["may"] == ["restart"], "nobody could start it again"


@pytest.mark.scenario("host.services")
def test_the_diagnosis_finds_no_fault(target):
    """What an administrator reads on the page Diagnosis, on a server where the
    tests above have found nothing wrong either. The server tells once a minute
    how its services are. Restoring a backup (test_data.py) started all of them
    again, so what it said last can be from when they were starting."""
    of_the_server = ("server.programs", "server.services")
    for _ in range(50):
        page = target.service_api("GET", "/diagnosis").json()
        found = {c["id"]: c for c in page["checks"]}
        if all(found[name]["outcome"] == "works" for name in of_the_server):
            break
        time.sleep(3)
    for name in ("coordinator.database", "coordinator.conversations"):
        assert found[name]["outcome"] == "works", found[name]
    for name in of_the_server:
        one = found[name]
        # In words of its own: pytest cuts a long answer before the reason.
        why = [f"{i['title']}: {i['text']}" for i in one["items"]]
        assert one["outcome"] == "works", f"{name}: {one['text']} {why}"
    assert page["details"] is None and "technical" not in found["nodes"]


@pytest.mark.scenario("host.services")
@pytest.mark.changes_data
def test_a_service_is_started_again_from_the_console(target):
    """From the order to the result, through the program on the server."""

    def look():
        said = target.service_api("GET", "/service-desk").json()
        return said, {s["service"]: s for s in said["services"]}["valkey"]["since"]

    _, before = look()
    order = {"what": "restart", "service": "valkey"}
    r = target.service_api("POST", "/service-desk/orders", order)
    assert r.status == 202, r.text
    for _ in range(80):
        time.sleep(3)
        said, since = look()
        if said["asked"] is None:
            break
    assert said["asked"] is None, "the server didn't come for the order"
    assert said["result"]["ok"], said["result"]
    assert since != before


@pytest.mark.scenario("host.models")
def test_the_server_reports_its_models(target):
    """A program of the server comes to the Coordinator once a minute."""
    for _ in range(50):
        said = target.service_api("GET", "/model-store").json()
        if said["server"] and not said["silent"]:
            break
        time.sleep(3)
    assert said["server"] and not said["silent"], "the server doesn't report"
    installed = str(target.settings["MODEL_FILE"])
    assert installed in [model["file"] for model in said["report"]["models"]]


@pytest.mark.scenario("host.training")
def test_training_is_offered_and_not_installed(target):
    """Training is optional: a new installation says what it needs, or why this
    server can't, and has nothing of it."""
    for _ in range(50):
        said = target.service_api("GET", "/training").json()
        if said["server"] and not said["silent"]:
            break
        time.sleep(3)
    assert said["server"] and not said["silent"], "the server doesn't report"
    report = said["report"]
    assert report["models"] and report["download_gb"] > 0
    assert report["work"] is None and report["stopped"] == []
    if not report["installed"]:  # a person may have added it since
        images = target.run("docker", "image", "ls", "-q", "nettrades/training")
        assert images.stdout.strip() == "" or report["why_not"]


@pytest.mark.scenario("host.firewall")
def test_the_firewall_is_on(target):
    if target.run("sudo", "-n", "true", check=False).returncode:
        pytest.skip("needs sudo without a password")
    status = target.run("sudo", "-n", "ufw", "status").stdout.splitlines()
    # "Status: inactive" contains the word "active": compare the whole line
    assert status[0].strip() == "Status: active"
    assert any(x.startswith("443/tcp") and "ALLOW" in x for x in status)


@pytest.mark.scenario("host.checkout-clean")
def test_the_installation_changed_no_tracked_file(target):
    if not (ROOT / ".git").exists():
        pytest.skip("installed from a release, not from a checkout")
    changed = target.run("git", "status", "--porcelain", "--untracked-files=no").stdout
    assert changed == "", "git refuses to update a checkout with local changes"


@pytest.mark.scenario("host.secret-files")
def test_only_the_owner_reads_the_secrets():
    def open_to_others(path):
        return stat.S_IMODE(path.stat().st_mode) & 0o077

    assert not open_to_others(DEPLOY / ".env")
    folders = [p for p in (DEPLOY / "secrets").iterdir() if p.is_dir()]
    assert folders
    assert [p.name for p in folders if open_to_others(p)] == []


@pytest.mark.scenario("host.secret-files")
def test_the_installer_logged_no_secret(target):
    log = os.environ.get("NETTRADES_INSTALL_LOG")
    if not log:
        pytest.skip("set NETTRADES_INSTALL_LOG to the installer's output")
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    shown = [
        name
        for name, value in target.settings.items()
        if name.endswith(SECRET_NAMES) and len(value) >= 12 and value in text
    ]
    assert shown == []


@pytest.mark.scenario("host.vault")
@pytest.mark.changes_data
def test_the_vault_opens_by_itself_after_a_restart(target):
    compose = ["bash", ROOT / "scripts" / "compose.sh"]
    target.run(*compose, "restart", "openbao")
    for _ in range(40):
        time.sleep(3)
        status = target.run(
            *compose, "exec", "-T", "openbao", "bao", "status", "-format=json",
            check=False,
        ).stdout  # fmt: skip
        if status.startswith("{") and json.loads(status)["sealed"] is False:
            return
    pytest.fail("the vault was still sealed after two minutes")
