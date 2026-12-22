"""Issue #248: node_health heartbeat timestamps are timezone-aware."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NH = ROOT / "src/core/node_health.py"


def test_no_utcnow_in_node_health():
    src = NH.read_text()
    assert ".utcnow()" not in src, "node_health.py still uses datetime.utcnow()"


def test_timezone_imported_in_node_health():
    src = NH.read_text()
    assert "from datetime import datetime, timedelta, timezone" in src


def test_aware_now_is_used_for_heartbeat_and_probe():
    src = NH.read_text()
    # Two occurrences: last_heartbeat assignment and _probe_all's now.
    assert src.count("datetime.now(timezone.utc)") >= 2
