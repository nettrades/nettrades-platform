"""#893: the support file, ordered on the page Diagnosis.

scripts/support-file.py and what may be in the file are tested in
test_support_file.py. Here: the order reaches the real program of the server and
the file comes back; only administrators can order, read or delete it, and that
is recorded; one at a time; and it goes when its time is over.
"""

from __future__ import annotations

import json

import pytest

import service_desk
import support_files
import test_application_keys as keys
from server_orders import Invalid
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in
from test_service_console import Server

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
PATH = "/diagnosis/support-file"


def visit(dsn):
    """The program of the server comes. Returns what it is asked to make."""
    raw = service_desk.read_report(b'{"services": [], "result": null}')
    return run(dsn, lambda p: service_desk.exchange(p, raw))["support"]


def bring(dsn, id_, text):
    raw = support_files.read_report(json.dumps({"id": id_, "text": text}).encode())
    return run(dsn, lambda p: support_files.exchange(p, raw))["kept"]


@pytest.fixture
def page(coordinator):
    client, dsn = coordinator
    visit(dsn)
    return client, dsn, sign_in(client, dsn, "ada", "admin")[0]


def test_from_the_order_to_the_file(page):
    client, dsn, admin = page
    empty = client.get(PATH, headers=admin).json()
    assert (empty["waiting"], empty["file"], empty["keep_days"]) == (False, None, 14)
    assert visit(dsn) is None
    r = client.post(PATH, headers=admin, json={"logs": True})
    assert r.status_code == 202 and r.json()["waiting"] is True
    again = client.post(PATH, headers=admin, json={})
    assert again.status_code == 409 and "already" in again.json()["detail"]
    wanted = visit(dsn)
    assert wanted["logs"] is True
    assert bring(dsn, "another order", "x") is False
    assert bring(dsn, wanted["id"], "All of it: …\n") is True
    has = client.get(PATH, headers=admin).json()
    assert (has["waiting"], has["failed"], has["late"]) == (False, False, False)
    assert has["file"]["text"] == "All of it: …\n"
    assert visit(dsn) is None and bring(dsn, wanted["id"], "twice") is False
    # A new order takes its place at once.
    r = client.post(PATH, headers=admin, json={})
    assert r.json()["file"] is None and visit(dsn)["logs"] is False


def test_it_could_not_be_made_or_did_not_come(page):
    client, dsn, admin = page
    client.post(PATH, headers=admin, json={})
    bring(dsn, visit(dsn)["id"], None)
    has = client.get(PATH, headers=admin).json()
    assert (has["waiting"], has["failed"], has["file"]) == (False, True, None)
    assert client.post(PATH, headers=admin, json={}).json()["failed"] is False
    wanted = visit(dsn)
    execute(
        dsn,
        "UPDATE nettrades_support_file SET asked_at = now() - interval '16 min'",
    )
    has = client.get(PATH, headers=admin).json()
    assert (has["waiting"], has["late"]) == (False, True)
    assert visit(dsn) is None
    assert bring(dsn, wanted["id"], "late, and still good") is True
    assert client.get(PATH, headers=admin).json()["late"] is False


def test_nobody_waits_for_a_server_that_does_not_come(page):
    client, dsn, admin = page
    execute(
        dsn,
        "UPDATE nettrades_service_desk SET reported_at = now() - interval '1 h'",
    )
    r = client.post(PATH, headers=admin, json={})
    assert r.status_code == 409
    assert "nettrades support-file" in r.json()["detail"]
    assert client.get(PATH, headers=admin).json()["waiting"] is False


def test_only_administrators_and_it_is_recorded(page):
    client, dsn, admin = page
    for role in ("member", "operator", "auditor"):
        who = sign_in(client, dsn, role, role)[0]
        assert client.get(PATH, headers=who).status_code == 403
        assert client.post(PATH, headers=who, json={}).status_code == 403
        assert client.delete(PATH, headers=who).status_code == 403
    assert client.get(PATH).status_code == 401
    assert client.get(PATH, headers=SERVICE).status_code == 200
    for body in ({"logs": 1}, {"days": 3}, []):
        assert client.post(PATH, headers=admin, json=body).status_code == 422
    assert client.post(PATH, headers=admin, json={"logs": True}).status_code == 202
    bring(dsn, visit(dsn)["id"], "text")
    for _ in range(2):  # the second time there is nothing to delete
        assert client.delete(PATH, headers=admin).json()["file"] is None
    said = rows(
        dsn,
        "SELECT action, target, detail, changed_by LIKE 'prn_%%' AS person"
        " FROM nettrades_audit WHERE domain = 'diagnosis' ORDER BY id",
    )
    assert [tuple(r.values()) if isinstance(r, dict) else tuple(r) for r in said] == [
        ("make", "support file", {"logs": True}, True),
        ("delete", "support file", {}, True),
    ]


def test_it_goes_when_its_time_is_over(page):
    client, dsn, admin = page
    client.post(PATH, headers=admin, json={})
    bring(dsn, visit(dsn)["id"], "text")

    def delete_old():
        async def work(pool):
            await support_files._delete_old(type("Work", (), {"pool": pool})())

        run(dsn, work)
        return rows(dsn, "SELECT 1 FROM nettrades_support_file WHERE text IS NULL")

    older = "UPDATE nettrades_support_file SET made_at = now() - interval '{} days'"
    execute(dsn, older.format(13))
    assert not delete_old()
    assert client.get(PATH, headers=admin).json()["file"]
    execute(dsn, older.format(15))
    assert client.get(PATH, headers=admin).json()["file"] is None  # before the job
    assert delete_old()


def test_what_is_no_file():
    most = "…" * (support_files.MAX_TEXT // 3)
    raw = json.dumps({"id": "a", "text": most}).encode()
    assert support_files.read_report(raw)["text"] == most
    for wrong in (
        {"id": "a"},
        {"id": 1, "text": "x"},
        {"id": "a", "text": ""},
        {"id": "a", "text": 1},
        {"id": "a", "text": "a\0b"},
        {"id": "a", "text": most + "xxx"},
        [],
    ):
        with pytest.raises(Invalid):
            support_files.read_report(json.dumps(wrong).encode())


def test_the_server_makes_it_when_it_is_ordered(tmp_path, infra, monkeypatch):
    """The real service-console.py, with a stand-in for the program that makes
    the file."""
    server = Server(tmp_path, infra, monkeypatch)
    server.come()
    made = []

    def make(with_logs):
        made.append(with_logs)
        if len(made) == 2:
            raise RuntimeError("no room")
        return "the file"

    def ask(said, part="services"):
        if part == "support":
            return {"kept": bring(infra, said["id"], said["text"])}
        return server.ask(said)

    program = type("Program", (), {"make": staticmethod(make)})
    monkeypatch.setattr(server.program, "_support_program", lambda: program)
    monkeypatch.setattr(server.program, "ask", ask)
    order = lambda p: support_files.ask(p, logs=True, changed_by="ada")
    read = lambda: run(infra, support_files.overview)
    run(infra, order)
    server.come()
    server.come()
    assert made == [True] and read()["file"]["text"] == "the file"
    # When it can't be made, nobody goes on waiting.
    run(infra, order)
    server.come()
    assert len(made) == 2 and read()["failed"] is True and not read()["waiting"]
