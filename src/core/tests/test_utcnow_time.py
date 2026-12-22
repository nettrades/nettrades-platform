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


def test_auth_created_at_keeps_naive_utc_format():
    src = _read("core/odoo_proxy/auth.py")
    assert "from datetime import datetime, timedelta, timezone" in src
    assert (
        "datetime.now(timezone.utc).replace(tzinfo=None).isoformat()" in src
    ), "auth.py created_at should keep the old naive UTC string shape"


def test_odoo_proxy_main_rate_limiter_uses_aware_now():
    src = _read("core/odoo_proxy/main.py")
    assert "from datetime import datetime, timedelta, timezone" in src
    assert "now = datetime.now(timezone.utc)" in src


def test_rpc_scheduler_parses_odoo_last_seen_as_utc():
    src = _read("core/rpc_scheduler.py")
    compact = "".join(src.split())
    # Black may split the combined import into two lines; accept both forms.
    assert "fromdatetimeimportdatetimeas_dt,timezone" in compact or (
        "fromdatetimeimportdatetimeas_dt" in compact
        and "fromdatetimeimporttimezone" in compact
    ), "timezone must be imported for the aware last_seen check"
    assert "_now = _dt.now(timezone.utc)" in src
    assert ".replace(tzinfo=timezone.utc)" in compact


def test_supervisor_routing_event_keeps_z_suffix():
    src = _read("core/supervisor.py")
    assert "from datetime import datetime, timezone" in src
    assert 'datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")' in src


def test_app_heartbeat_wire_format_unchanged():
    src = _read("core/app.py")
    assert src.count(".last_heartbeat.replace(tzinfo=None).isoformat()") >= 3
