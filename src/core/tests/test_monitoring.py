"""The dashboards and alerts that come with the platform.

A panel or an alert that asks for a measurement nobody provides stays empty,
or silent, for ever, and nobody notices. So every name in them is looked up:
the platform's own in what the Coordinator's modules register, the others in
lists taken from the programs of the release (data/metrics/*.txt). After an
update of such a program, take its list again:

    curl -s http://<address>:<port>/metrics | grep -oE '^[a-zA-Z_:][a-zA-Z0-9_:]*' | sort -u
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from prometheus_client import REGISTRY, generate_latest

import jobs
import node_health
import router_metrics

REPO = Path(__file__).resolve().parents[3]
DOCKER = REPO / "deploy" / "docker"
DASHBOARDS = sorted((DOCKER / "grafana" / "dashboards").glob("*.json"))
RULES = yaml.safe_load((DOCKER / "prometheus" / "rules" / "nettrades.yml").read_text())
SCRAPE = yaml.safe_load((DOCKER / "prometheus.yml").read_text())["scrape_configs"]
COMPOSE = yaml.safe_load((DOCKER / "docker-compose.yaml").read_text())["services"]
LISTS = Path(__file__).parent / "data" / "metrics"

# What Prometheus makes itself, and what scripts/backup.sh writes.
OWN = {"up", "ALERTS"}
BACKUP = {"nettrades_backup_last_success_timestamp", "nettrades_backup_size_bytes"}
WORDS = {"by", "on", "and", "or", "unless", "ignoring", "without", "bool", "offset"}
WORDS |= {"group_left"}


def asked_for(expr: str) -> set[str]:
    """The names of the measurements in a PromQL expression."""
    expr = re.sub(r'"(\\.|[^"\\])*"', '""', expr)
    expr = re.sub(r"\{[^}]*\}|\[[^\]]*\]", " ", expr)
    expr = re.sub(r"\b(by|on|without|ignoring|group_left)\s*\([^)]*\)", " ", expr)
    names = re.findall(r"(?<![\w:.])([a-zA-Z_:][\w:]*)(?!\s*\(|[\w:])", expr)
    return set(names) - WORDS


def provided() -> set[str]:
    names = set(OWN) | BACKUP
    for file in LISTS.glob("*.txt"):
        names |= {n for n in file.read_text().split("\n") if n and n[0] != "#"}
    for family in REGISTRY.collect():
        ends = {
            "counter": ["_total"],
            "histogram": ["_bucket", "_sum", "_count"],
        }.get(family.type, [""])
        names |= {family.name + end for end in ends}
    return names


def panels():
    for file in DASHBOARDS:
        for panel in json.loads(file.read_text())["panels"]:
            if panel["type"] != "row":
                yield pytest.param(panel, id=f"{file.stem}: {panel['title']}")


def alerts():
    return [r for g in RULES["groups"] for r in g["rules"]]


def test_the_names_are_found_in_an_expression():
    expr = (
        'sum by (le) (rate(a_bucket{x="b c"}[5m])) / (max(d:e_total) > 0)'
        " and on() (up == 1) or vector(0)"
    )
    assert asked_for(expr) == {"a_bucket", "d:e_total", "up"}


def test_there_are_dashboards():
    assert {f.stem for f in DASHBOARDS} == {
        "overview",
        "engines",
        "router",
        "database",
        "server",
    }


@pytest.mark.parametrize("panel", list(panels()))
def test_a_panel_asks_only_for_what_there_is(panel):
    assert panel["targets"]
    for target in panel["targets"]:
        names = asked_for(target["expr"])
        assert names and names <= provided(), names - provided()


@pytest.mark.parametrize("panel", list(panels()))
def test_a_panel_without_data_says_why(panel):
    defaults = panel["fieldConfig"]["defaults"]
    assert len(defaults["noValue"]) > 5
    # Grafana colours "no data" like the lowest step: neither good nor bad.
    if "thresholds" in defaults:
        assert defaults["thresholds"]["steps"][0] == {"color": "text", "value": None}


@pytest.mark.parametrize("rule", alerts(), ids=lambda r: r["alert"])
def test_an_alert_asks_only_for_what_there_is(rule):
    names = asked_for(rule["expr"])
    assert names and names <= provided(), names - provided()


def test_jobs_in_the_rules_and_panels_are_jobs_of_prometheus():
    jobs_there = {s["job_name"] for s in SCRAPE}
    text = json.dumps(RULES) + "".join(f.read_text() for f in DASHBOARDS)
    named = set(re.findall(r'job=\\+"([^"\\]+)', text))
    assert named and named <= jobs_there


def test_every_target_is_a_service_that_gives_measurements():
    for job in SCRAPE:
        if "dns_sd_configs" in job:
            hosts = job["dns_sd_configs"][0]["names"]
        else:
            hosts = [t.split(":")[0] for t in job["static_configs"][0]["targets"]]
        for host in hosts:
            assert host in COMPOSE, host
    # Both need an option for what is asked of them.
    assert "--metrics" in str(COMPOSE["llama-cpp"]["command"])
    assert "--collector.postmaster" in COMPOSE["postgres-exporter"]["command"]


def test_grafana_reads_the_dashboards_and_the_data_source():
    provider = yaml.safe_load((DOCKER / "grafana" / "dashboards.yaml").read_text())
    (provider,) = provider["providers"]
    mounts = dict(v.split(":")[1::-1] for v in COMPOSE["grafana"]["volumes"])
    assert mounts[provider["options"]["path"]] == "./grafana/dashboards"
    assert (
        mounts["/etc/grafana/provisioning/dashboards/nettrades.yaml"]
        == "./grafana/dashboards.yaml"
    )
    env = dict(e.split("=", 1) for e in COMPOSE["grafana"]["environment"])
    home = env["GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH"]
    assert home == provider["options"]["path"] + "/overview.json"
    # Nobody can change them there, so an update loses nothing.
    assert provider["allowUiUpdates"] is False
    uid = "nettrades-prometheus"
    assert f"uid: {uid}\n" in (REPO / "scripts" / "phase-deploy.sh").read_text()
    for file in DASHBOARDS:
        used = set(
            re.findall(r'"type": "prometheus",\s*"uid": "([^"]+)"', file.read_text())
        )
        assert used == {uid}


def test_grafana_asks_no_other_website():
    env = dict(e.split("=", 1) for e in COMPOSE["grafana"]["environment"])
    assert not [k for k in env if "INSTALL_PLUGINS" in k]
    for off in (
        "GF_ANALYTICS_REPORTING_ENABLED",
        "GF_ANALYTICS_CHECK_FOR_UPDATES",
        "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES",
        "GF_NEWS_NEWS_FEED_ENABLED",
        "GF_SNAPSHOTS_EXTERNAL_ENABLED",
    ):
        assert env[off] == "false", off
    assert env["GF_PLUGINS_PREINSTALL_DISABLED"] == "true"
    assert env["GF_SECURITY_DISABLE_GRAVATAR"] == "true"
    for file in DASHBOARDS:
        assert "http" not in file.read_text()


# ---- the Coordinator's own measurements --------------------------------------
@pytest.fixture
def monitor(monkeypatch):
    monitor = node_health.NodeHealthMonitor()
    monkeypatch.setattr(node_health, "_health_monitor", monitor)
    return monitor


def measured(name: str) -> dict[tuple, float]:
    return {
        tuple(s.labels.values()): s.value
        for f in REGISTRY.collect()
        for s in f.samples
        if s.name == name
    }


def test_the_state_of_the_nodes_is_measured(monitor):
    monitor.record_heartbeat(
        "n1",
        hostname="office",
        vram_total_mb=1000,
        gpu_count=1,
        gpu_utilization=40,
        memory_utilization=25,
        role="gpu_worker",
    )
    monitor._nodes["n1"].is_healthy = True
    assert measured("nettrades_node_up") == {("n1", "office", "gpu_worker"): 1}
    assert measured("nettrades_node_gpu_utilization") == {("n1", "0"): 40}
    assert measured("nettrades_node_gpu_memory_used_mb") == {("n1", "0"): 250}
    assert measured("nettrades_node_gpu_memory_total_mb") == {("n1",): 1000}
    # A sign of life says nothing about the processor: no number, not 0.
    assert measured("nettrades_node_cpu_utilization") == {}


def test_a_node_that_stops_is_away_and_its_last_sign_gets_older(monitor):
    monitor.record_heartbeat("n1", hostname="office")
    node = monitor._nodes["n1"]
    node.is_healthy = False
    node.last_heartbeat = datetime.now(timezone.utc) - timedelta(seconds=90)
    assert list(measured("nettrades_node_up").values()) == [0]
    (age,) = measured("nettrades_node_heartbeat_age_seconds").values()
    assert 90 <= age < 100


def test_a_removed_node_is_gone_from_the_measurements(monitor):
    monitor.record_heartbeat("n1", hostname="office", vram_total_mb=1000)
    monitor.unregister_node("n1")
    assert measured("nettrades_node_up") == {}
    assert measured("nettrades_node_gpu_memory_total_mb") == {}


def test_the_measurements_can_be_written(monitor):
    monitor.record_heartbeat("n1", hostname="office")
    text = generate_latest(REGISTRY).decode()
    assert 'nettrades_node_up{hostname="office",node_id="n1"' in text
    for metric in (router_metrics.REQUESTS, jobs.RUNS):
        assert metric._name in text


# ---- the backup's measurements -----------------------------------------------
def test_the_exporter_can_read_when_the_last_backup_was(tmp_path):
    """backup.sh works with umask 077, and the exporter is another user."""
    script = (REPO / "scripts" / "backup.sh").read_text()
    start = script.index("METRIC_DIR=")
    part = script[start : script.index("log_info", start)]
    (tmp_path / "b.tar.gz").write_bytes(b"x" * 42)
    folder = tmp_path / "deploy/docker/node-exporter-textfile"
    folder.mkdir(parents=True)
    env = {
        "PATH": os.environ["PATH"],
        "PROJECT_ROOT": str(tmp_path),
        "BACKUP_DIR": str(tmp_path),
        "ARCHIVE": "b.tar.gz",
    }
    subprocess.run(
        ["bash", "-c", "set -euo pipefail; umask 077\n" + part], env=env, check=True
    )
    (file,) = folder.iterdir()
    assert file.name == "nettrades_backup.prom"
    assert stat.S_IMODE(file.stat().st_mode) == 0o644
    lines = dict(line.split() for line in file.read_text().splitlines())
    assert set(lines) == BACKUP
    assert lines["nettrades_backup_size_bytes"] == "42"
