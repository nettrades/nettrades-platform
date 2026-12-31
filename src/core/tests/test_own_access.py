"""#844: a business system that is asked with the rights of each person.

The two keys belong to two people of the same recorded Odoo 19 (gateway_world):
READER may read everything, LITTLE has no right to leads and applicants. So
what differs between the answers is what the Odoo itself decided.

  - each gets what the system gives them, and nobody falls back to another
    credential: not the connection's, and not that of somebody else;
  - the gateway keeps to it too, whatever the Coordinator asks;
  - a key is tried, kept in the vault, and never read back;
  - it goes only to the address that it was given for;
  - what nobody needs any more is forgotten, also when the vault was away."""

from __future__ import annotations

import datetime as dt
import types

import httpx
import pytest

import connections
import own_access
import tenancy
import test_application_keys as keys
from gateway_world import KEY
from test_application_keys import (
    SERVICE,
    bearer,
    execute,
    infra,
    new_key,
    rows,
    run,
    sign_in,
)
from test_connections import (
    ASKED,
    LEADS,
    NEW,
    USE,
    World,
    base_coordinator,
    coordinator,
    world,
)

__all__ = ["base_coordinator", "coordinator", "infra", "world"]

JOBS = "jobs.search"
EACH = USE | {"asks_as": "each", "capabilities": [LEADS, JOBS]}


@pytest.fixture
def setup(coordinator):
    """One Odoo that is asked as each person, with two members."""
    client, dsn, ada, world = coordinator
    assert client.post("/connections", headers=ada, json=NEW).status_code == 201
    r = client.put("/connections/erp", headers=ada, json=EACH)
    assert r.status_code == 200 and r.json()["asks_as"] == "each", r.text
    ria, ria_is = sign_in(client, dsn, "ria", "member")
    lee, lee_is = sign_in(client, dsn, "lee", "member")
    return types.SimpleNamespace(**locals())


def connect(s, who, key, status=204, name="erp", **more):
    r = s.client.put(
        f"/my-connections/{name}", headers=who, json={"api_key": key} | more
    )
    assert r.status_code == status, r.text
    assert key not in r.text
    return r


def asks(s, person, capability=LEADS, arguments=ASKED):
    return run(
        s.dsn,
        lambda p: connections.ask(
            p,
            capability,
            arguments,
            workspace_id=None,
            asked_by=person or "test",
            person=person,
        ),
        max_size=8,
    )


def read_again(s):
    """The gateway remembers what it read for some seconds; they are over."""
    for c in s.world.gateway_connections._open.values():
        c.read_at = -1e9


def mine(s, who):
    r = s.client.get("/my-connections", headers=who)
    assert r.status_code == 200, r.text
    return r.json()["connections"]


def test_two_people_ask_the_same_and_each_gets_what_they_may_see(setup, caplog):
    s = setup
    connect(s, s.ria, "READER00")
    connect(s, s.lee, "LITTLE00")
    (answer,) = asks(s, s.ria_is)["answers"]
    assert answer["rows"]
    said = asks(s, s.lee_is)
    assert not said["answers"]
    assert said["failed"][0]["kind"] == "refused", said
    # The same person gets what they may see there.
    assert s.world.systems.by_host["erp.example.org"].asked[-1]["key"] == "LITTLE"
    noted = rows(
        s.dsn,
        "SELECT initiated_by, result FROM nettrades_egress_audit WHERE purpose = %s"
        " ORDER BY id",
        LEADS,
    )
    assert noted == [(s.ria_is, "ok"), (s.lee_is, "refused")]
    everything = rows(s.dsn, "SELECT row_to_json(a)::text FROM nettrades_audit a")
    everything += rows(
        s.dsn, "SELECT row_to_json(a)::text FROM nettrades_connection_access a"
    )
    for secret in ("READER00", "LITTLE00"):
        assert secret not in str(everything) + caplog.text


def test_without_a_credential_of_their_own_nothing_is_asked(setup):
    s = setup
    system = s.world.systems.by_host["erp.example.org"]
    before = len(system.asked)
    for person, words in ((s.ria_is, "haven't connected"), (None, "signed in")):
        said = asks(s, person)
        assert not said["answers"] and words in said["failed"][0]["message"]
        assert said["failed"][0]["kind"] == "not_yours"
    assert len(system.asked) == before
    # The gateway refuses it as well, with the credential of the connection
    # and with one that isn't a person's.
    connect(s, s.ria, "READER00")
    for own in (None, "erp", "nettrades-mail"):
        with pytest.raises(connections._Failed):
            run(s.dsn, lambda p: connections._gateway.call("erp", LEADS, ASKED, own))
    # And a person's where one credential is for all.
    s.client.put("/connections/erp", headers=s.ada, json=EACH | {"asks_as": "one"})
    read_again(s)
    ((own,),) = rows(s.dsn, "SELECT vault_name FROM nettrades_connection_access")
    with pytest.raises(connections._Failed, match="one credential for all"):
        run(s.dsn, lambda p: connections._gateway.call("erp", LEADS, ASKED, own))
    assert asks(s, None)["answers"]


def test_only_for_themselves(setup):
    s = setup
    connect(s, s.ria, "READER00")
    assert mine(s, s.ria)[0]["connected_at"] and not mine(s, s.lee)[0]["connected_at"]
    assert s.client.delete("/my-connections/erp", headers=s.lee).status_code == 404
    key = new_key(s.client, s.ria)["key"]
    for who in (SERVICE, bearer(key)):
        assert s.client.get("/my-connections", headers=who).status_code == 403
        assert connect(s, who, "READER00", status=403)
    # Somebody of another workspace doesn't see it.
    other = run(s.dsn, lambda p: tenancy.create_workspace(p, "O", changed_by="t"))
    use = EACH | {"workspaces": [other["workspace_id"]]}
    assert s.client.put("/connections/erp", headers=s.ada, json=use).status_code == 200
    assert mine(s, s.lee) == []
    connect(s, s.lee, "LITTLE00", status=404)


def test_a_key_is_tried_and_the_old_one_stays_when_it_does_not_work(setup):
    s = setup
    connect(s, s.ria, "READER00", key_ends_on="2027-03-31")
    before = s.world.secrets()
    assert "WRONG" not in connect(s, s.ria, "WRONG000", status=422).text
    assert s.world.secrets() == before
    assert mine(s, s.ria)[0]["key_ends_on"] == "2027-03-31"
    assert asks(s, s.ria_is)["answers"]
    connect(s, s.ria, "short", status=422)
    r = s.client.put(
        "/my-connections/erp", headers=s.ria, json={"api_key": "x" * 9, "endpoint": "y"}
    )
    assert r.status_code == 422 and "xxx" not in r.text
    # Another one takes its place, and the vault has one again.
    connect(s, s.ria, "LITTLE00")
    assert len(s.world.secrets()) == len(before)
    assert not asks(s, s.ria_is)["answers"]


def test_a_key_goes_only_to_the_address_it_was_given_for(setup):
    s = setup
    connect(s, s.ria, "READER00")
    s.world.systems.by_host["new.example.org"] = s.world.systems.by_host[
        "erp.example.org"
    ]
    access = {k: NEW[k] for k in ("kind", "database", "api_key")}
    access["endpoint"] = "https://new.example.org"
    r = s.client.put("/connections/erp/access", headers=s.ada, json=access)
    assert r.status_code == 200, r.text
    read_again(s)
    said = asks(s, s.ria_is)
    assert not said["answers"] and "connect again" in said["failed"][0]["message"]
    assert mine(s, s.ria)[0]["moved"] is True
    connect(s, s.ria, "READER00")
    assert mine(s, s.ria)[0]["moved"] is False and asks(s, s.ria_is)["answers"]


def test_what_nobody_needs_is_forgotten(setup):
    s = setup

    def own():
        return [n for n in s.world.secrets() if "/own-" in n]

    def tidy():
        work = types.SimpleNamespace(pool=None)

        async def go(p):
            work.pool = p
            await own_access._forget(work)

        return run(s.dsn, go)

    connect(s, s.ria, "READER00")
    connect(s, s.lee, "LITTLE00")
    assert len(own()) == 2
    assert s.client.delete("/my-connections/erp", headers=s.ria).status_code == 204
    assert len(own()) == 1

    # A closed account asks nothing from now on, and the job forgets its key,
    # also when the vault was away the first time.
    path = f"/identity/people/{s.lee_is}/disable"
    r = s.client.post(path, headers=s.ada, json={"reason": "left"})
    assert r.status_code < 300, r.text
    assert asks(s, s.lee_is)["failed"][0]["kind"] == "not_yours"
    s.world.bao.down = True
    with pytest.raises(Exception, match="does not answer"):
        tidy()
    s.world.bao.down = False
    tidy()
    assert own() == [] and rows(
        s.dsn, "SELECT count(*) FROM nettrades_connection_access"
    ) == [(0,)]

    # The connection goes, and with it everybody's credential.
    connect(s, s.ria, "READER00")
    assert s.client.delete("/connections/erp", headers=s.ada).status_code == 204
    tidy()
    assert s.world.secrets() == []
    audit = rows(
        s.dsn,
        "SELECT action, changed_by FROM nettrades_audit WHERE domain = 'connection'"
        " AND action LIKE 'person%%' ORDER BY entry",
    )
    assert ("person_disconnect", s.ria_is) in audit


def test_the_person_is_told_before_their_key_ends(setup):
    s = setup
    day = (dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=3)).isoformat()
    connect(s, s.ria, "READER00", key_ends_on=day)
    execute(
        s.dsn, "UPDATE nettrades_connection_access SET key_ends_on = current_date + 3"
    )
    run(s.dsn, connections._tell_of_ending_keys)
    told = "SELECT principal_id, title, roles FROM nettrades_notification WHERE link = '/keys'"
    assert rows(s.dsn, told) == [
        (s.ria_is, "Your access to Our ERP ends in 3 days", None)
    ]


def test_a_program_that_does_not_know_it_changes_nothing(setup):
    s = setup
    r = s.client.put("/connections/erp", headers=s.ada, json=USE)
    assert r.json()["asks_as"] == "each"
    r = s.client.put("/connections/erp", headers=s.ada, json=EACH | {"asks_as": "x"})
    assert r.status_code == 422
    r = s.client.post("/connections", headers=s.ada, json=NEW | {"name": "own-erp"})
    assert r.status_code == 422
