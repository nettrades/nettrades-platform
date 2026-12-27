"""#621: the administrator screen passes on what the panel "Is this record
complete?" asks (static/audit-check.js), as the person who is signed in."""

import pytest

from test_ui_experts import run, step
from test_ui_operational_mode import ADA
from test_ui_operational_mode import run as run_admin

AUD = {"id": "prn_aud", "name": "Aud", "roles": ["auditor"], "is_admin": False}
MIA = {**AUD, "id": "prn_mia", "roles": ["member"]}
TIMES = ("2026-11-01T00%3A00%3A00Z", "2026-12-01T00%3A00%3A00Z")
EXPORT = "/admin/api/audit/export?since={}&until={}".format(*TIMES)
API = "/admin/api/coordinator/audit"


@pytest.mark.parametrize("who", [ADA, AUD], ids=["administrator", "auditor"])
def test_the_file_comes_as_the_coordinator_writes_it(who):
    away = (503, {"detail": "the record can't be signed: OpenBao is away"})
    out, asked = run(
        step("GET", EXPORT, user=who), step("GET", EXPORT, user=who, answer=away)
    )
    assert [status for status, _, _ in out] == [200, 503]
    assert "OpenBao is away" in out[1][2]
    method, address, headers, _ = asked[0]
    assert (method, address) == (
        "GET",
        "http://coordinator:8000" + EXPORT.removeprefix("/admin/api"),
    )
    assert headers["authorization"] == f"Bearer token-of-{who['id']}"


def test_nobody_else_gets_the_file():
    out, asked = run(
        step("GET", EXPORT, user=None),
        step("GET", EXPORT, user=MIA),
        step("POST", EXPORT, user=ADA),
    )
    assert [status for status, _, _ in out] == [401, 403, 405] and asked == []


def test_the_panel_checks_and_explains():
    sent = [
        ("GET", f"{API}/check", None),
        ("POST", f"{API}/check", None),
        ("POST", f"{API}/explain", {"reason": "a backup was restored"}),
    ]
    out, asked = run_admin(*((ADA, m, b, (200, {}), p) for m, p, b in sent))
    assert [status for status, _ in out] == [200] * 3 and len(asked) == 3
    others = [("PUT", f"{API}/check"), ("GET", f"{API}/export")]
    out, asked = run_admin(*((ADA, m, None, (200, {}), p) for m, p in others))
    assert [status for status, _ in out] == [404, 404] and asked == []
