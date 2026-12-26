"""Issue #248: remaining UTC clock sites are aware and format-stable."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"


def _read(rel: str) -> str:
    return (SRC / rel).read_text()


def test_no_utcnow_anywhere_in_tracked_src():
    """Scan only tracked Python files under src/, excluding the tests.

    rglob would pick up .venv (third-party libraries still use utcnow) and
    the two new test files (which contain the string as an assertion).
    """
    out = subprocess.check_output(["git", "ls-files", "src/*.py"], cwd=ROOT, text=True)
    offenders = []
    for rel in out.splitlines():
        if rel.startswith("src/core/tests/"):
            continue
        if ".utcnow()" in (ROOT / rel).read_text():
            offenders.append(rel)
    assert not offenders, f"utcnow() still present in: {offenders}"


def test_supervisor_routing_event_keeps_z_suffix():
    src = _read("core/supervisor.py")
    assert "from datetime import datetime, timezone" in src
    assert 'datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")' in src


def test_app_heartbeat_wire_format_unchanged():
    src = _read("core/app.py")
    assert src.count(".last_heartbeat.replace(tzinfo=None).isoformat()") >= 3
