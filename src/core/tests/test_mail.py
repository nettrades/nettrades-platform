"""#624: notifications by e-mail.

The mails go through the real gateway code to a small mail server
(mail_server.py), so both sides are tested together.

  - the server: it is tried before it is used, always over an encrypted
    connection; its password goes to OpenBao and is never read back, shown or
    logged; in 100% Sovereign AI only a server on own computers;
  - who gets a mail: whoever can see the notification and chose its kind, unless
    it was read meanwhile; a title and a link, never the text;
  - once: after every kind of failure, nobody gets the same mail twice."""

from __future__ import annotations

import email
import email.policy
import json
import logging

import httpx
import pytest

import connections
import jobs
import mail
import notifications
import tenancy
import test_application_keys as keys
from mail_server import PASSWORD, USER, MailServer
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in
from test_connections import World, set_mode

from adapters import smtp  # isort: skip

base_coordinator = keys.coordinator
__all__ = ["infra"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY_FILE", str(tmp_path / "key"))
    monkeypatch.setenv("NETTRADES_JOB_SLOTS", "0")
    monkeypatch.setenv("NETTRADES_WEB_URL", "https://ai.example.org")
    monkeypatch.setattr(smtp, "TIMEOUT", 3.0)
    yield World(tmp_path)
    connections.configure(None, None)


@pytest.fixture
def post(tmp_path, monkeypatch):
    """Starts mail servers, on whatever ports are free."""
    made = []

    def start(**how):
        made.append(MailServer(tmp_path, **how))
        ports = tuple(s.port for s in made)
        monkeypatch.setattr(smtp, "PORTS", ports)
        monkeypatch.setattr(mail, "PORTS", ports)
        return made[-1]

    yield start
    for server in made:
        server.close()


@pytest.fixture
def coordinator(base_coordinator, world, tmp_path):
    client, dsn = base_coordinator
    again = World(tmp_path)  # the start of the service has set up its own
    ada, ada_id = sign_in(client, dsn, "ada", "admin")
    return client, dsn, ada, ada_id, again


def spec(server, **change):
    return {
        "host": "127.0.0.1",
        "port": server.port,
        "security": "starttls",
        "username": USER,
        "password": PASSWORD,
        "ca": server.ca,
        "place": "own",
        "sender": "nettrades@example.org",
        "sender_name": "NETTRADES",
        "enabled": True,
    } | change


def enter(client, headers, server, **change):
    r = client.put("/mail/server", headers=headers, json=spec(server, **change))
    assert r.status_code == 200, r.text
    return r.json()


def tell(dsn, **what):
    what = {"kind": "node_offline", "title": "NODE gpu is offline"} | what
    what |= {"body": "THE BODY", "link": "/admin?tab=nodes"}
    if not {"principal_id", "workspace_id"} & set(what):
        what.setdefault("roles", ["admin", "operator"])
    return run(dsn, lambda p: notifications.notify(p, **what))


def work(dsn, notification_id, attempt=1):
    """Do the run that was queued for it."""
    one = {"notification_id": notification_id}
    run(dsn, lambda p: mail._send(jobs.Work(p, 1, attempt, one)))


def queued(dsn):
    return [
        r[0]["notification_id"]
        for r in rows(
            dsn, "SELECT payload FROM nettrades_job_run WHERE job = 'mail.send'"
        )
    ]


def states(dsn):
    return sorted(s for (s,) in rows(dsn, "SELECT state FROM nettrades_mail_sent"))


def read(text: bytes):
    return email.message_from_bytes(text, policy=email.policy.default)


# -----------------------------------------------------------------------------
# The server
# -----------------------------------------------------------------------------
@pytest.mark.parametrize("security", ["starttls", "tls"])
def test_enter_test_switch_and_remove(coordinator, post, security, caplog):
    client, dsn, ada, _, w = coordinator
    caplog.set_level(logging.DEBUG)
    server = post(tls=security == "tls")
    assert client.get("/mail", headers=ada).json() == {
        "server": None,
        "may_change": True,
        "sign_in": {"state": "off", "why": ""},
    }
    assert client.post("/mail/test", headers=ada).status_code == 404

    made = enter(client, ada, server, security=security)
    assert (made["host"], made["status"], made["enabled"]) == ("127.0.0.1", "ok", True)
    assert w.secrets() == [
        "nettrades-connections/nettrades-mail/access",
        "nettrades-connections/nettrades-mail/rules",
    ]
    # Neither the password nor a mail went over an open connection.
    assert not {"AUTH (open)", "MAIL (open)"} & set(server.commands)
    assert "AUTH" in server.commands and not server.mails

    r = client.post("/mail/test", headers=ada).json()
    assert r == {"to": "ada@example.org", "error": ""}
    ((to, text),) = server.mails
    message = read(text)
    assert to == "ada@example.org" and message["To"] == to
    assert message["From"] == "NETTRADES <nettrades@example.org>"
    assert message["Auto-Submitted"] == "auto-generated"

    r = client.put(
        "/mail/sender",
        headers=ada,
        json={"sender": "it@example.org", "sender_name": "", "enabled": False},
    )
    assert r.status_code == 200 and not r.json()["enabled"]
    assert client.post("/mail/test", headers=ada).status_code == 422
    assert len(server.mails) == 1

    assert client.delete("/mail/server", headers=ada).status_code == 204
    assert client.delete("/mail/server", headers=ada).status_code == 404
    assert w.secrets() == []
    changes = client.get("/audit?domain=connection", headers=ada).json()["changes"]
    assert [c["action"] for c in changes] == [
        "mail_remove",
        "mail_change",
        "mail_server",
    ]
    # The password is nowhere but in OpenBao.
    stored = json.dumps(rows(dsn, "SELECT detail FROM nettrades_connection_change"))
    said = json.dumps([made, changes]) + stored + caplog.text
    assert PASSWORD not in said
    left = rows(dsn, "SELECT purpose FROM nettrades_egress_audit ORDER BY id")
    assert [r[0] for r in left] == ["connection.test", "mail.test"]


@pytest.mark.parametrize(
    "change, how, reason",
    [
        ({"password": "wrong-password"}, {}, "refuses the user name or the password"),
        ({"ca": ""}, {}, "certificate of the mail server isn't trusted"),
        ({}, {"starttls": False}, "offers no encrypted connection"),
        ({"security": "tls"}, {}, "no encrypted connection"),
        ({"port": 1}, {}, "port must be one of"),
        ({"port": "587"}, {}, "port must be one of"),
        ({"host": "mail.example.org/x"}, {}, "host must be"),
        ({"host": "a@b"}, {}, "host must be"),
        ({"security": "none"}, {}, "security must be one of"),
        ({"password": ""}, {}, "a user name and a password, or neither"),
        ({"sender": "a@example.org\r\nBcc: x@example.org"}, {}, "sender must be"),
        ({"sender_name": "a\nb"}, {}, "one line"),
        ({"ca": "nothing"}, {}, "certificate in PEM"),
        ({"place": "here"}, {}, "place must be"),
        ({"enabled": 1}, {}, "enabled must be"),
        ({"more": 1}, {}, "only these fields"),
    ],
)
def test_a_server_that_does_not_work_is_not_used(
    coordinator, post, change, how, reason
):
    client, dsn, ada, _, w = coordinator
    server = post(**how)
    r = client.put("/mail/server", headers=ada, json=spec(server, **change))
    assert r.status_code == 422 and reason in r.json()["detail"], r.text
    assert PASSWORD not in r.text and "wrong-password" not in r.text
    assert (
        w.secrets() == [] and client.get("/mail", headers=ada).json()["server"] is None
    )
    assert not {"AUTH (open)", "MAIL (open)"} & set(server.commands)


def test_the_server_from_before_stays_when_the_new_one_fails(coordinator, post):
    client, _, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    r = client.put("/mail/server", headers=ada, json=spec(server, password="wrong"))
    assert r.status_code == 422
    assert client.post("/mail/test", headers=ada).json()["error"] == ""


def test_a_server_that_knows_this_computer_needs_no_password(coordinator, post):
    client, _, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server, username="", password="")
    assert client.post("/mail/test", headers=ada).json()["error"] == ""
    assert "AUTH" not in server.commands


def test_only_own_computers_in_sovereign_mode(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    server = post()
    set_mode(dsn, "sovereign")
    r = client.put("/mail/server", headers=ada, json=spec(server, place="cloud"))
    assert r.status_code == 422 and server.sessions == 0
    set_mode(dsn, "hybrid")
    enter(client, ada, server, place="cloud")
    notification = tell(dsn)
    set_mode(dsn, "sovereign")
    work(dsn, notification)
    assert client.post("/mail/test", headers=ada).status_code == 422
    assert server.mails == [] and states(dsn) == []


def test_who_may_do_what(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    sender = {"sender": "a@example.org", "sender_name": "", "enabled": True}
    changes = [
        lambda h: client.put("/mail/server", headers=h, json=spec(server)),
        lambda h: client.put("/mail/sender", headers=h, json=sender),
        lambda h: client.post("/mail/test", headers=h),
        lambda h: client.delete("/mail/server", headers=h),
    ]
    for role, reads in (("operator", 200), ("auditor", 200), ("member", 403)):
        h, _ = sign_in(client, dsn, role, role)
        assert client.get("/mail", headers=h).status_code == reads
        assert [c(h).status_code for c in changes] == [403] * 4
    # A machine has no address to send a test to.
    machine = SERVICE
    assert client.post("/mail/test", headers=machine).status_code == 422


def test_agents_can_not_reach_the_mail_server(coordinator, post, infra, world):
    """It isn't a business system: not on the list, not to be asked, and its
    name can't be taken."""
    client, dsn, ada, _, w = coordinator
    server = post()
    enter(client, ada, server)
    r = client.get("/connections", headers=ada).json()
    assert r["connections"] == [] and r["kinds"] == [
        "odoo",
        "postgresql",
        "web-brave",
        "web-searxng",
    ]
    erp = {
        "name": "nettrades-mail",
        "title": "x",
        "kind": "odoo",
        "endpoint": "https://erp.example.org",
        "place": "own",
        "api_key": "READER00",
    }
    assert client.post("/connections", headers=ada, json=erp).status_code == 422
    smtp_kind = erp | {"name": "x", "kind": "smtp"}
    assert client.post("/connections", headers=ada, json=smtp_kind).status_code == 422

    async def through(_):
        gateway = connections._ready()[1]
        with pytest.raises(connections._Failed) as asked:
            await gateway.call("nettrades-mail", "contacts.search", {"text": "x"})
        return asked.value.kind

    assert run(dsn, through) == "not_allowed"


# -----------------------------------------------------------------------------
# Who gets what
# -----------------------------------------------------------------------------
def test_nothing_is_queued_without_a_server(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    tell(dsn)
    assert queued(dsn) == []
    enter(client, ada, post(), enabled=False)
    tell(dsn)
    assert queued(dsn) == []


def test_a_title_and_a_link_to_those_who_can_see_it(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    for who, role in (("olga", "owner"), ("otto", "operator"), ("mia", "member")):
        sign_in(client, dsn, who, role)
    execute(dsn, "DELETE FROM nettrades_job_run")
    notification = tell(dsn, title="Rechner „gpu“ ist aus")
    assert queued(dsn) == [notification]
    # Not at once: somebody who is at the page reads it there.
    ((waits,),) = rows(
        dsn, "SELECT run_after > now() + interval '50 seconds' FROM nettrades_job_run"
    )
    assert waits
    work(dsn, notification)
    # An owner sees what every role sees. A member doesn't see it.
    assert sorted(to for to, _ in server.mails) == [
        "ada@example.org",
        "olga@example.org",
        "otto@example.org",
    ]
    assert server.sessions == 2  # one to try it, one for all mails
    message = read(server.mails[0][1])
    assert message["Subject"] == "Rechner „gpu“ ist aus"
    text = message.get_content()
    assert "https://ai.example.org/admin?tab=nodes" in text
    assert "THE BODY" not in text and "THE BODY" not in server.mails[0][1].decode()
    ids = {read(t)["Message-ID"] for _, t in server.mails}
    assert len(ids) == 3 and all("prn_" not in i for i in ids)
    # Done again, for example after a crash, nobody gets a second one.
    work(dsn, notification, attempt=2)
    assert len(server.mails) == 3 and states(dsn) == ["sent"] * 3
    assert rows(
        dsn,
        "SELECT purpose, protocol, failed, records FROM nettrades_egress_audit"
        " WHERE initiated_by = 'system'",
    ) == [("mail.send", "smtp", False, 3)]


def test_everybody_chooses(coordinator, post):
    client, dsn, ada, ada_id, _ = coordinator
    server = post()
    assert client.get("/notifications/mail", headers=ada).json()["on"] is False
    enter(client, ada, server)
    mia, mia_id = sign_in(client, dsn, "mia", "member")
    r = client.get("/notifications/mail", headers=ada).json()
    assert r["on"] and r["address"] == "ada@example.org"
    wanted = {k["kind"] for k in r["kinds"] if k["wanted"]}
    assert "node_offline" in wanted and "node_online" not in wanted
    # Only what a member can get at all.
    own = client.get("/notifications/mail", headers=mia).json()["kinds"]
    assert {k["kind"] for k in own} == {
        "review_asked",
        "review_answered",
        "key_ending",
        "security",
    }
    put = client.put("/notifications/mail", headers=ada, json={"kinds": ["update"]})
    assert [k["kind"] for k in put.json()["kinds"] if k["wanted"]] == ["update"]
    work(dsn, tell(dsn))
    assert server.mails == []
    work(dsn, tell(dsn, kind="review_answered", principal_id=mia_id))
    assert [to for to, _ in server.mails] == ["mia@example.org"]
    client.put("/notifications/mail", headers=mia, json={"kinds": []})
    work(dsn, tell(dsn, kind="review_answered", principal_id=mia_id))
    assert len(server.mails) == 1
    bad = client.put("/notifications/mail", headers=mia, json={"kinds": ["x"]})
    assert bad.status_code == 422
    assert client.get("/notifications/mail", headers=SERVICE).status_code == 403


def test_every_kind_can_be_chosen():
    assert set(mail.KINDS) == set(notifications.KINDS)


def test_not_to_whoever_has_read_it_or_is_gone(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    _, otto = sign_in(client, dsn, "otto", "operator")
    notification = tell(dsn)
    client.post(f"/notifications/{notification}/read", headers=ada)
    execute(
        dsn,
        "UPDATE nettrades_principal SET disabled_at = now(), disabled_by = 'test'"
        " WHERE principal_id = %s",
        otto,
    )
    work(dsn, notification)
    assert server.mails == []


def test_a_workspace(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    _, mia = sign_in(client, dsn, "mia", "member")
    made = run(dsn, lambda p: tenancy.create_workspace(p, "R", changed_by="test"))
    ws = made["workspace_id"]
    execute(
        dsn, "DELETE FROM nettrades_workspace_membership WHERE workspace_id = %s", ws
    )
    run(dsn, lambda p: tenancy.add_member(p, ws, mia, "member", changed_by="test"))
    work(dsn, tell(dsn, kind="security", workspace_id=ws))
    assert [to for to, _ in server.mails] == ["mia@example.org"]


def test_many_people_in_portions(coordinator, post, monkeypatch):
    client, dsn, ada, _, _ = coordinator
    monkeypatch.setattr(mail, "PORTION", 2)
    server = post()
    enter(client, ada, server)
    for i in range(4):
        sign_in(client, dsn, f"op{i}", "operator")
    execute(  # some hold two of the roles
        dsn,
        "INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)"
        " SELECT principal_id, 'owner', 'test' FROM nettrades_tenant_role"
        " WHERE role = 'operator' ORDER BY principal_id DESC LIMIT 2",
    )
    work(dsn, tell(dsn))
    assert len({to for to, _ in server.mails}) == len(server.mails) == 5
    assert server.sessions == 1 + 3


# -----------------------------------------------------------------------------
# Never twice
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "trouble, fixed",
    [
        ({"sender": "451 later"}, {"sender": "250 ok"}),
        ({"data": "451 later"}, {"data": "354 go on"}),
        ({"taken": "452 full"}, {"taken": "250 taken"}),
        ({"rcpt": {"ada@example.org": "450 greylisted"}}, {"rcpt": {}}),
        ({"sender": "553 not yours"}, {"sender": "250 ok"}),
    ],
)
def test_tried_again_after_a_failure(coordinator, post, trouble, fixed):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    sign_in(client, dsn, "otto", "operator")
    notification = tell(dsn)
    vars(server).update(trouble)
    with pytest.raises(jobs.JobFailed):
        work(dsn, notification)
    assert "sending" not in states(dsn)
    vars(server).update(fixed)
    work(dsn, notification, attempt=2)
    assert sorted(to for to, _ in server.mails) == [
        "ada@example.org",
        "otto@example.org",
    ]
    assert states(dsn) == ["sent", "sent"]


def test_when_nobody_knows_it_is_not_sent_again(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    notification = tell(dsn)
    server.taken = None  # the connection breaks after the text
    work(dsn, notification)
    server.taken = "250 taken"
    work(dsn, notification, attempt=2)
    assert server.mails == [] and states(dsn) == ["sending"]


def test_an_address_that_the_server_refuses(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    sign_in(client, dsn, "otto", "operator")
    server.rcpt = {"ada@example.org": "550 unknown"}
    notification = tell(dsn)
    work(dsn, notification)
    work(dsn, notification, attempt=2)
    assert [to for to, _ in server.mails] == ["otto@example.org"]
    assert states(dsn) == ["refused", "sent"]


def test_the_server_or_the_gateway_is_away(coordinator, post):
    client, dsn, ada, _, w = coordinator
    server = post()
    enter(client, ada, server)
    notification = tell(dsn)
    w.up = False
    with pytest.raises(jobs.JobFailed, match="Gateway can't be reached"):
        work(dsn, notification)
    w.up = True
    server.close()
    with pytest.raises(jobs.JobFailed, match="mail server"):
        work(dsn, notification, attempt=2)
    assert states(dsn) == []
    r = client.get("/mail", headers=ada).json()["server"]
    assert r["status"] == "failed" and r["last_test_error"]


def test_the_gateway_took_it_and_did_not_answer(coordinator, post, monkeypatch):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    notification = tell(dsn)
    gateway = connections._ready()[1]
    asked = gateway._client.request

    async def request(*a, **kw):
        await asked(*a, **kw)
        raise httpx.ReadTimeout("no answer")

    monkeypatch.setattr(gateway._client, "request", request)
    with pytest.raises(jobs.JobFailed):
        work(dsn, notification)
    monkeypatch.undo()
    assert len(server.mails) == 1 and states(dsn) == ["sending"]


def test_a_notification_that_was_deleted_or_a_server_that_was_removed(
    coordinator, post
):
    client, dsn, ada, _, _ = coordinator
    server = post()
    enter(client, ada, server)
    first, second = tell(dsn), tell(dsn)
    execute(dsn, "DELETE FROM nettrades_notification WHERE notification_id = %s", first)
    work(dsn, first)
    client.delete("/mail/server", headers=ada)
    work(dsn, second)
    assert server.mails == []


def test_queued_with_the_change_or_not_at_all(coordinator, post):
    client, dsn, ada, _, _ = coordinator
    enter(client, ada, post())

    async def fails(pool):
        async with pool.connection() as conn, conn.transaction():
            async with conn.cursor() as cur:
                await notifications.notify(
                    cur, kind="security", title="x", roles=["admin"]
                )
            raise RuntimeError

    with pytest.raises(RuntimeError):
        run(dsn, fails)
    assert queued(dsn) == []
