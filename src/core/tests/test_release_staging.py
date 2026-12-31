"""Staged rollout of NODE updates (ADR-041).

electron-updater reads `stagingPercentage` from the update feed
(latest*.yml) of the newest published release: missing means everyone,
0 means nobody, N means the installs whose stable random id falls under
N%. scripts/release/staging.py edits only that one line, so the feed's
checksums stay valid.
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "staging", REPO / "scripts/release/staging.py"
)
staging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(staging)

FEED = """\
version: 1.2.3
files:
  - url: NETTRADES-Launcher-1.2.3-linux-x86_64.AppImage
    sha512: Yln4cW9+piSttiUTurDjFlLkYG/WKZ07PnkuF45iD6zd3YHvN0Ap5KcTI27oWAQw3o23VOP81mI5d+W5aGB9Ow==
    size: 162095038
    blockMapSize: 167890
path: NETTRADES-Launcher-1.2.3-linux-x86_64.AppImage
sha512: Yln4cW9+piSttiUTurDjFlLkYG/WKZ07PnkuF45iD6zd3YHvN0Ap5KcTI27oWAQw3o23VOP81mI5d+W5aGB9Ow==
releaseDate: '2026-12-16T14:57:52.002Z'
"""


def test_set_adds_the_percentage_and_changes_nothing_else():
    out = staging.set_staging(FEED, 10)
    assert yaml.safe_load(out)["stagingPercentage"] == 10
    assert out.replace("stagingPercentage: 10\n", "") == FEED


def test_set_replaces_an_existing_percentage():
    out = staging.set_staging(staging.set_staging(FEED, 10), 50)
    assert out.count("stagingPercentage") == 1
    assert staging.get_staging(out) == 50


def test_100_removes_the_key_so_everyone_updates():
    out = staging.set_staging(staging.set_staging(FEED, 10), 100)
    assert "stagingPercentage" not in out
    assert out == FEED
    assert staging.get_staging(out) == 100


def test_0_pauses():
    assert staging.get_staging(staging.set_staging(FEED, 0)) == 0


@pytest.mark.parametrize("bad", [-1, 101, "10", 1.5, None, True])
def test_rejects_bad_percentages(bad):
    with pytest.raises(ValueError):
        staging.set_staging(FEED, bad)


def test_parse_percentage_from_user_input():
    assert staging.parse_percentage("10") == 10
    assert staging.parse_percentage(" 100 ") == 100
    for bad in ["", "abc", "-5", "101", "1e2", "10%"]:
        with pytest.raises(ValueError):
            staging.parse_percentage(bad)


def test_refuses_a_file_that_is_not_an_update_feed():
    with pytest.raises(ValueError, match="update feed"):
        staging.set_staging("name: something else\n", 10)


def test_ignores_an_indented_key_of_the_same_name():
    feed = FEED.replace(
        "    size: 162095038\n", "    size: 162095038\n    stagingPercentage: 3\n"
    )
    assert staging.get_staging(feed) == 100
    assert "    stagingPercentage: 3\n" in staging.set_staging(feed, 10)


T0 = datetime(2027, 1, 4, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "current,age_h,expected",
    [
        (10, 1, 10),  # day 0: 10%
        (10, 47, 10),
        (10, 48, 50),  # after 2 days: 50%
        (50, 100, 50),
        (10, 120, 100),  # after 5 days: everyone
        (50, 121, 100),
        (0, 500, 0),  # paused stays paused
        (100, 1, 100),  # already everyone
        (5, 1, 5),  # a lower manual setting is kept until the next step
        (70, 50, 70),  # a higher manual setting is never lowered
    ],
)
def test_automatic_schedule(current, age_h, expected):
    assert staging.next_percentage(current, T0, T0 + timedelta(hours=age_h)) == expected


# --- the workflows -----------------------------------------------------------

WF = REPO / ".github/workflows"


def load(name):
    return yaml.safe_load((WF / name).read_text())


def runs(wf):
    for job in wf["jobs"].values():
        for step in job.get("steps", []):
            if "run" in step:
                yield step["run"]


def test_release_starts_every_draft_staged():
    wf = load("release.yml")
    stage = wf["jobs"]["stage"]
    assert set(stage["needs"]) >= {"draft", "build"}
    # Windows/macOS builds fail until signing secrets exist; the feeds that
    # were built must still be staged, or publishing reaches everyone.
    assert "!cancelled()" in stage["if"]
    assert any(
        re.search(r'staging\.py"? set', r) for r in runs({"jobs": {"stage": stage}})
    )


def test_rollout_workflow_has_schedule_and_manual_control():
    wf = load("rollout.yml")
    on = wf[True] if True in wf else wf["on"]  # PyYAML reads `on:` as True
    assert "schedule" in on and "workflow_dispatch" in on
    assert set(on["workflow_dispatch"]["inputs"]) == {"tag", "percentage"}
    body = "\n".join(runs(wf))
    assert re.search(r'staging"? advance', body) and re.search(r'staging"? set', body)


@pytest.mark.parametrize(
    "name", ["release.yml", "rollout.yml", "coordinator-release.yml"]
)
def test_inputs_never_interpolated_into_shell(name):
    # ${{ inputs.* }} / ${{ github.event.* }} inside run: is script injection;
    # they must arrive through env: instead.
    for r in runs(load(name)):
        assert not re.search(r"\$\{\{\s*(inputs|github\.event)\.", r), r


def test_a_bad_feed_changes_no_feed(tmp_path):
    # Review follow-up: validate every feed before writing any, so one bad
    # file cannot leave the others half-updated.
    good, bad = tmp_path / "latest.yml", tmp_path / "latest-mac.yml"
    good.write_text(FEED)
    bad.write_text("not: a feed\n")
    assert staging.main(["set", "10", str(good), str(bad)]) == 1
    assert good.read_text() == FEED
    assert staging.main(["set", "10", str(good)]) == 0
    assert staging.get_staging(good.read_text()) == 10


# --- the Coordinator's list of releases -------------------------------------


@pytest.fixture
def listed(tmp_path):
    file = tmp_path / "coordinator-stable.json"
    releases = [
        {"version": "2.0.0", "percent": 10},
        {"version": "1.9.0", "percent": 100},
    ]
    file.write_text(json.dumps({"releases": releases}))
    return file


def shares(file):
    return {
        o["version"]: o["percent"] for o in json.loads(file.read_text())["releases"]
    }


def test_the_coordinators_share_grows_with_the_launchers(listed, tmp_path):
    feed = tmp_path / "latest.yml"
    feed.write_text(staging.set_staging(FEED, 10))
    ago = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    done = ["advance", "--published-at", ago, "--version", "2.0.0"]
    assert staging.main([*done, str(feed), str(listed)]) == 0
    assert staging.get_staging(feed.read_text()) == 50
    assert shares(listed) == {"2.0.0": 50, "1.9.0": 100}


def test_a_paused_coordinator_release_stays_paused(listed):
    assert staging.main(["set", "0", "--version", "2.0.0", str(listed)]) == 0
    done = ["advance", "--published-at", "2020-01-01T00:00:00Z", "--version", "2.0.0"]
    assert staging.main([*done, str(listed)]) == 0
    assert shares(listed) == {"2.0.0": 0, "1.9.0": 100}


@pytest.mark.parametrize("version", [[], ["--version", "3.0.0"]])
def test_a_version_that_is_not_in_the_list_changes_nothing(listed, tmp_path, version):
    feed = tmp_path / "latest.yml"
    feed.write_text(FEED)
    before = listed.read_text()
    assert staging.main(["set", "10", *version, str(feed), str(listed)]) == 1
    assert (listed.read_text(), feed.read_text()) == (before, FEED)


def test_the_rollout_covers_the_coordinator():
    body = "\n".join(runs(load("rollout.yml")))
    assert "feeds+=(coordinator-stable.json)" in body
    assert body.count('--version "${tag#v}"') == 2
