"""Shared set-up of the acceptance tests. Read README.md in this folder first.

FOR AI AGENTS
- These tests run against an installed Coordinator, not against the source.
- "not tested" is a result. A test that can't run says why, the summary lists
  it, and with NETTRADES_ACCEPTANCE_STRICT=1 it fails the run unless its
  scenario is in NETTRADES_ACCEPTANCE_MAY_SKIP. Never turn a failure into a skip.
- Every test names the scenario it covers: @pytest.mark.scenario("area.what").
  surface.yml maps each part of the platform to these names.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import persons
import pytest
from target import ROOT, Target

OPTIONS = {"changes_data": "--changes-data", "slow": "--slow"}
RESULTS = []


def pytest_configure(config):
    for line in (
        "scenario(name): what this test covers, as listed in surface.yml",
        "on_host: needs the Coordinator's own computer (its .env and Docker)",
        "changes_data: changes or restores data, so never on a system in use",
        "slow: takes more than about five minutes",
    ):
        config.addinivalue_line("markers", line)


def pytest_addoption(parser):
    parser.addoption(
        "--changes-data",
        action="store_true",
        help="also run the tests that change data (never on a system in use)",
    )
    parser.addoption("--slow", action="store_true", help="also run the slow tests")


def pytest_collection_modifyitems(config, items):
    # Marked before anything starts: a fixture that signs in must not run either
    here = Target().is_here
    for item in items:
        if item.get_closest_marker("scenario") is None:
            raise pytest.UsageError(f"{item.nodeid} names no scenario")
        reasons = [
            f"needs {option}"
            for mark, option in OPTIONS.items()
            if item.get_closest_marker(mark) and not config.getoption(option)
        ]
        if item.get_closest_marker("on_host") and not here:
            reasons.append("needs the Coordinator's own computer")
        if reasons:
            item.add_marker(pytest.mark.skip(reason=reasons[0]))


@pytest.fixture(scope="session")
def target() -> Target:
    t = Target()
    if not t.address:
        pytest.exit(
            "no Coordinator: run this in its checkout, or set NETTRADES_TARGET",
            returncode=2,
        )
    return t


@pytest.fixture(scope="session")
def person(target):
    """A browser in which the first administrator is signed in."""
    return persons.first_administrator(target)


@pytest.fixture(scope="session")
def colleague(target, person):
    """Somebody whom the first administrator invited: a member, no more."""
    return persons.invite(target, person, ("Grace", "Example"))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if report.when == "call" or report.outcome != "passed":
        reason = ""
        if report.skipped and isinstance(report.longrepr, tuple):
            reason = report.longrepr[2].removeprefix("Skipped: ")
        RESULTS.append(
            {
                "scenario": item.get_closest_marker("scenario").args[0],
                "test": item.nodeid,
                "result": "not tested" if report.skipped else report.outcome,
                "reason": reason,
                "seconds": round(report.duration, 1),
            }
        )


def pytest_sessionfinish(session, exitstatus):
    if not RESULTS:
        return
    if path := os.environ.get("NETTRADES_ACCEPTANCE_REPORT"):
        commit = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        report = {"commit": commit, "finished": int(time.time()), "results": RESULTS}
        Path(path).write_text(json.dumps(report, indent=1), encoding="utf-8")
    may_skip = os.environ.get("NETTRADES_ACCEPTANCE_MAY_SKIP", "").split(",")
    missing = {r["scenario"] for r in RESULTS if r["result"] == "not tested"}
    if exitstatus == 0 and missing - set(may_skip):
        if os.environ.get("NETTRADES_ACCEPTANCE_STRICT") == "1":
            session.exitstatus = 1


def pytest_terminal_summary(terminalreporter):
    # One line for each result that isn't "passed", made to be found with grep.
    for r in RESULTS:
        if r["result"] != "passed":
            line = f"{r['result'].upper()} {r['scenario']} {r['reason']}"
            terminalreporter.write_line(line.rstrip())
