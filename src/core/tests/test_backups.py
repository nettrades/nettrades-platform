"""#636: the backups of the Coordinator, for its administrator.

The program on the server is tested in test_backup_console.py. Here:
  - what is entered is encrypted for the server and can't be read back;
  - one order at a time, which can be taken back, and is forgotten after a day;
  - in 100% Sovereign AI backups stay on the organisation's own computers;
  - who may see and who may change, and what is recorded.
"""

from __future__ import annotations

import base64
import json

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

import backups
import server_orders
import test_application_keys as keys
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in
from test_connections import set_mode

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
KEY = rsa.generate_private_key(public_exponent=65537, key_size=4096)
PUBLIC = (
    KEY.public_key()
    .public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    .decode()
)
OWN, AWAY = "/mnt/drive/nettrades", "s3:https://storage.example.org/nettrades"
SECRET = "the-secret-of-the-storage"


def report(**changed):
    return {
        "key": PUBLIC,
        "backups": [{"name": "nettrades-backup-1.tar.gz", "bytes": 1, "at": "x"}],
        "place": None,
        "running": None,
        "result": None,
    } | changed


def come(dsn, **changed):
    said = backups.read_report(json.dumps(report(**changed)).encode())
    return run(dsn, lambda p: backups.exchange(p, said))


def done(dsn, order, ok=True, **more):
    result = {"id": order["id"], "what": order["what"], "ok": ok, **more}
    return come(dsn, result=result, place=order.get("place"))


@pytest.fixture
def console(coordinator):
    client, dsn = coordinator
    ada, _ = sign_in(client, dsn, "ada", "admin")
    return client, dsn, ada


def order(client, headers, status=202, **body):
    r = client.post("/backups/orders", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json() if status == 202 else r.json()["detail"]


def recorded(dsn):
    return rows(
        dsn,
        "SELECT action, target FROM nettrades_audit WHERE domain = 'backup'"
        " ORDER BY entry",
    )


def test_before_the_server_has_come(console):
    client, _, ada = console
    now = client.get("/backups", headers=ada).json()
    assert (now["server"], now["silent"], now["report"]) == (False, False, None)
    assert "hasn't come yet" in order(client, ada, 409, what="run")


def test_only_the_server_can_read_what_was_entered(console):
    client, dsn, ada = console
    come(dsn)
    said = order(
        client, ada, what="use", place=AWAY, own=True, user="me", secret=SECRET
    )
    assert (said["asked"]["what"], said["asked"]["place"]) == ("use", AWAY)
    assert "key" not in said["report"] and "sealed" not in json.dumps(said)
    kept = str(rows(dsn, "SELECT * FROM nettrades_backup"))
    assert SECRET not in kept
    given = come(dsn)["order"]
    text = KEY.decrypt(
        base64.b64decode(given["sealed"]),
        padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None),
    )
    entered = json.loads(text)
    assert (entered["user"], entered["secret"]) == ("me", SECRET)
    # When it is done, it is gone here too.
    done(dsn, given)
    assert rows(dsn, "SELECT asked, place, place_own FROM nettrades_backup") == [
        (None, AWAY, True)
    ]
    assert recorded(dsn) == [("use", AWAY)]


@pytest.mark.parametrize(
    "body",
    [
        {"what": "restore"},
        {"what": "run", "place": OWN},
        {"what": "use"},
        {"what": "use", "place": OWN},
        {"what": "use", "place": OWN, "own": "yes"},
        {"what": "use", "place": "relative", "own": True},
        {"what": "use", "place": "/mnt/../etc", "own": True},
        {"what": "use", "place": "/mnt/$(id)", "own": True},
        {"what": "use", "place": "/mnt/a b", "own": True},
        {"what": "use", "place": "/mnt/a\nX=1", "own": True},
        {"what": "use", "place": "rest:http://x.example.org/a", "own": True},
        {"what": "use", "place": "rest:https://me:pw@x.example.org/a", "own": True},
        {"what": "use", "place": "rclone:x:y", "own": True},
        {"what": "use", "place": "sftp:-oProxyCommand=x@h:/a", "own": True},
        {"what": "use", "place": AWAY, "own": True, "user": "me"},
        {"what": "use", "place": OWN, "own": True, "user": "me", "secret": "x"},
        {"what": "use", "place": OWN, "own": True, "password": "it's"},
        {"what": "use", "place": OWN, "own": True, "password": "a\nB=1"},
        {"what": "use", "place": OWN, "own": True, "password": "x" * 129},
        {"what": "use", "place": OWN, "own": True, "command": "id"},
    ],
)
def test_orders_that_cannot_be(console, body):
    client, dsn, ada = console
    come(dsn)
    r = client.post("/backups/orders", headers=ada, json=body)
    assert r.status_code == 422, r.text
    assert come(dsn)["order"] is None and recorded(dsn) == []


def test_everything_that_may_be_entered_fits(console):
    client, dsn, ada = console
    come(dsn)
    long = {"password": "p" * 128, "user": "u" * 64, "secret": "s" * 100}
    order(client, ada, what="test", place=AWAY, own=True, **long)


def test_one_order_at_a_time_that_can_be_taken_back(console):
    client, dsn, ada = console
    come(dsn)
    order(client, ada, what="run")
    assert "an order already" in order(client, ada, 409, what="run")
    assert client.delete("/backups/orders", headers=ada).json()["asked"] is None
    assert client.delete("/backups/orders", headers=ada).status_code == 409
    order(client, ada, what="run")
    given = come(dsn)["order"]
    come(dsn, running={"what": "run", "since": "2026-12-27T01:00:00+00:00"})
    r = client.delete("/backups/orders", headers=ada)
    assert (r.status_code, "doing it already" in r.text) == (409, True)
    done(dsn, given)
    now = client.get("/backups", headers=ada).json()
    assert (now["asked"], now["result"]["ok"]) == (None, True)
    assert recorded(dsn) == [
        ("run", "backups"),
        ("cancel", "run"),
        ("run", "backups"),
    ]


def test_a_test_is_not_a_change(console):
    client, dsn, ada = console
    come(dsn)
    order(client, ada, what="test", place=OWN, own=True)
    done(dsn, come(dsn)["order"])
    assert recorded(dsn) == []
    assert rows(dsn, "SELECT place FROM nettrades_backup") == [(None,)]


def test_an_answer_to_another_order_changes_nothing(console):
    client, dsn, ada = console
    come(dsn)
    order(client, ada, what="run")
    come(dsn, result={"id": "older", "what": "run", "ok": True})
    assert come(dsn)["order"]["what"] == "run"


def test_an_order_that_nobody_came_for_is_forgotten(console):
    client, dsn, ada = console
    come(dsn)
    order(client, ada, what="run")
    execute(dsn, "UPDATE nettrades_backup SET asked_at = now() - interval '25 hours'")
    assert come(dsn)["order"] is None
    assert client.get("/backups", headers=ada).json()["asked"] is None


def test_a_backup_that_did_not_work_is_told(console):
    client, dsn, ada = console
    come(dsn)
    order(client, ada, what="run")
    done(dsn, come(dsn)["order"], ok=False, code="backup_failed", detail="it is full")
    told = "SELECT title, body, roles::text FROM nettrades_notification"
    assert rows(dsn, told + " WHERE kind = 'job_failed'") == [
        ("The backup that you asked for didn't work", "it is full", "{admin}")
    ]


def test_sovereign_backups_stay_on_own_computers(console):
    client, dsn, ada = console
    set_mode(dsn, "hybrid")
    come(dsn)
    order(client, ada, what="use", place=AWAY, own=False)
    done(dsn, come(dsn)["order"])
    assert come(dsn, place=AWAY)["uploads"] is True
    set_mode(dsn, "sovereign")
    assert come(dsn, place=AWAY)["uploads"] is False
    assert "stay on your own computers" in order(
        client, ada, 409, what="test", place=AWAY, own=False
    )
    set_mode(dsn, "hybrid")
    assert come(dsn, place=AWAY)["uploads"] is True
    # A place of their own is always used, and one from the server's file is
    # the server's matter: nobody said here whose it is.
    set_mode(dsn, "sovereign")
    assert come(dsn, place="/mnt/other")["uploads"] is True
    now = client.get("/backups", headers=ada).json()
    assert (now["own"], now["sovereign"]) == (None, True)
    order(client, ada, what="use", place=OWN, own=True)
    done(dsn, come(dsn)["order"])
    assert come(dsn, place=OWN)["uploads"] is True


def test_forgetting_a_place(console):
    client, dsn, ada = console
    come(dsn)
    assert "aren't sent anywhere" in order(client, ada, 409, what="forget")
    order(client, ada, what="use", place=OWN, own=True)
    done(dsn, come(dsn)["order"])
    order(client, ada, what="forget")
    done(dsn, come(dsn, place=OWN)["order"])
    assert rows(dsn, "SELECT place, place_own FROM nettrades_backup") == [(None, None)]
    assert recorded(dsn) == [("use", OWN), ("forget", OWN)]


@pytest.mark.parametrize(
    "running, hours, silent",
    [(False, 0.1, False), (False, 1, True), (True, 11, False), (True, 13, True)],
)
def test_a_server_that_says_nothing_any_more(console, running, hours, silent):
    client, dsn, ada = console
    come(dsn, running={"what": "run", "since": "x"} if running else None)
    execute(
        dsn,
        "UPDATE nettrades_backup SET reported_at = now() - %s * interval '1 hour'",
        hours,
    )
    assert client.get("/backups", headers=ada).json()["silent"] is silent


def test_who_may(console):
    client, dsn, ada = console
    come(dsn)
    for role, sees in (("operator", 200), ("auditor", 200), ("member", 403)):
        who, _ = sign_in(client, dsn, role, role)
        r = client.get("/backups", headers=who)
        assert r.status_code == sees
        assert sees == 403 or r.json()["may_change"] is False
        assert (
            client.post(
                "/backups/orders", headers=who, json={"what": "run"}
            ).status_code
            == 403
        )
        assert client.delete("/backups/orders", headers=who).status_code == 403
    assert client.get("/backups").status_code == 401
    assert client.get("/backups", headers=ada).json()["may_change"] is True
    assert client.get("/backups", headers=SERVICE).status_code == 200


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"[]",
        b"{}",
        b'{"key": 1, "backups": []}',
        json.dumps(report(backups=[{}])).encode(),
        json.dumps(report(result={"ok": "yes"})).encode(),
        json.dumps(report(running=True)).encode(),
        b" " * (server_orders.MAX_REPORT + 1),
    ],
)
def test_what_is_not_a_report_is_refused(raw):
    with pytest.raises(backups.Invalid):
        backups.read_report(raw)
