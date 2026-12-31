"""#638, ADR-034 (d): joining by the organisation's own sign-in.

An administrator can let people join whom one connected provider lets in. Off at
first, each new person approved unless they turn that off, a member only, and
known by the permanent ID. That a real Keycloak puts the provider into the token
is checked in test_keycloak_integration.py.
"""

from __future__ import annotations

import pytest

import test_providers
from identity import joining
from test_application_keys import SERVICE, rows, sign_in
from test_leavers import signed_in
from test_providers import ENTRA, OTHER, put

coordinator = test_providers.coordinator
keycloak = test_providers.keycloak

LIST = "/identity/join-requests"
DECIDE = f"{LIST}/decide"
WAITS = "Your request to join waits for an administrator"


@pytest.fixture
def org(coordinator, keycloak):
    """The provider is on, and nobody can join."""
    client, dsn = coordinator
    client.dsn = dsn
    client.admin, client.ada = sign_in(client, dsn, "ada", "admin")
    keycloak.used.add("own-entra")
    test_providers.an_owner_with_a_password(client, keycloak)
    assert put(client, "entra", ENTRA).status_code == 200
    turn(client, "on")
    return client


def turn(org, state):
    r = test_providers.turn(org, "entra", state)
    assert r.status_code == 200, r.text


def choose(org, who, kind="entra", headers=None):
    path = f"/identity/providers/{kind}/joining"
    return org.put(path, headers=headers or org.admin, json={"who": who})


def arrive(org, sub, **more):
    given = {"name": sub.title(), "email": f"{sub}@example.org"} | more
    return org.get("/identity/me", headers=signed_in(sub, **given))


def waiting(org):
    return org.get(LIST, headers=org.admin).json()["requests"]


def decide(org, ids, approve=True, headers=None):
    body = {"request_ids": ids, "approve": approve}
    return org.post(DECIDE, headers=headers or org.admin, json=body)


def people(org):
    asked = (
        "SELECT display_name FROM nettrades_principal WHERE kind = 'user' ORDER BY 1"
    )
    return [name for (name,) in rows(org.dsn, asked)]


def test_at_first_nobody_joins(org):
    (shown,) = org.get("/identity/providers", headers=org.admin).json()["providers"]
    assert (shown["joining"], shown["can_join"]) == ("nobody", True)
    before = people(org)
    r = arrive(org, "mia")
    assert r.status_code == 403 and r.json()["detail"] == "not invited"
    assert people(org) == before and waiting(org) == []


def test_an_administrator_approves_each_one(org):
    assert choose(org, "approved").status_code == 200
    for _ in range(3):  # they look again and again
        r = arrive(org, "mia")
        assert r.status_code == 403 and r.json()["detail"] == WAITS
    arrive(org, "max", email="not an address", name=None)
    first, second = waiting(org)
    assert (first["display_name"], first["email"]) == ("Mia", "mia@example.org")
    assert second["email"] == "" and second["provider"] == "entra"
    # The administrators are told once, not of each one.
    asked = "SELECT count(*)::int FROM nettrades_notification WHERE kind = 'join_asked'"
    assert rows(org.dsn, asked) == [(1,)]

    assert decide(org, [first["request_id"]]).json() == {"decided": 1}
    r = arrive(org, "mia")
    assert r.status_code == 200 and r.json()["roles"] == ["member"]
    assert len(r.json()["workspaces"]) == 1
    # Who let them in is in the record.
    asked = (
        "SELECT DISTINCT c.changed_by FROM nettrades_tenancy_change c"
        " JOIN nettrades_principal p ON p.principal_id = c.target"
        " WHERE p.display_name = 'Mia'"
    )
    assert rows(org.dsn, asked) == [(org.ada,)]
    assert [w["request_id"] for w in waiting(org)] == [second["request_id"]]
    assert arrive(org, "max").json()["detail"] == WAITS
    # Deciding again, or together with somebody else, does nothing twice.
    assert decide(org, [first["request_id"]]).json() == {"decided": 0}


def test_whoever_is_refused_stays_so_for_a_time(org):
    choose(org, "approved")
    arrive(org, "mia")
    (asked,) = waiting(org)
    assert decide(org, [asked["request_id"]], approve=False).json() == {"decided": 1}
    assert arrive(org, "mia").status_code == 403 and waiting(org) == []
    assert decide(org, [asked["request_id"]]).json() == {"decided": 0}
    record = (
        "SELECT changed_by FROM nettrades_tenancy_change WHERE action = 'refuse_join'"
    )
    assert rows(org.dsn, record) == [(org.ada,)]


def test_everybody_joins_when_the_administrator_says_so(org):
    choose(org, "approved")
    arrive(org, "mia")
    assert choose(org, "everyone").status_code == 200
    for sub in ("mia", "max"):
        r = arrive(org, sub)
        assert r.status_code == 200 and r.json()["roles"] == ["member"]
    assert waiting(org) == []  # nobody has to decide on Mia any more
    assert {"Mia", "Max"} <= set(people(org))
    choose(org, "nobody")
    assert arrive(org, "eva").json()["detail"] == "not invited"
    assert arrive(org, "mia").status_code == 200


def test_only_through_the_provider_and_while_it_is_on(org):
    choose(org, "everyone")
    before = people(org)
    for through in (None, "own-google", "own-oidc", "somebody-else"):
        assert arrive(org, "mia", through=through).status_code == 403
    for state in ("off", "test"):
        turn(org, state)
        assert arrive(org, "mia").status_code == 403
    assert people(org) == before


def test_the_address_decides_nothing(org):
    """An open invitation with another role is for somebody whose address is
    confirmed here. The provider's word for it isn't."""
    invited = {"email": "mia@example.org", "role": "admin", "account": False}
    r = org.post("/identity/invitations", headers=org.admin, json=invited)
    assert r.status_code == 201, r.text
    choose(org, "everyone")
    assert arrive(org, "mia").json()["roles"] == ["member"]


def test_a_personal_link_ends_the_waiting(org):
    choose(org, "approved")
    arrive(org, "mia")
    invited = {"email": "mia@example.org", "role": "auditor", "account": False}
    r = org.post("/identity/invitations", headers=org.admin, json=invited)
    link = r.json()["invitation_link"].partition("#")[2]
    path, body = "/identity/invitations/accept", {"link": link}
    assert org.post(path, headers=signed_in("mia"), json=body).status_code == 200
    assert arrive(org, "mia").json()["roles"] == ["auditor"] and waiting(org) == []


def test_a_closed_account_does_not_join_again(org):
    choose(org, "everyone")
    who = arrive(org, "mia").json()["principal_id"]
    r = org.post(f"/identity/people/{who}/disable", headers=org.admin)
    assert r.status_code == 200, r.text
    assert arrive(org, "mia").status_code == 401


def test_a_provider_for_anybody_is_refused(org):
    for issuer in ("https://accounts.google.com", "https://gitlab.com"):
        assert put(org, "oidc", OTHER | {"organisation": issuer}).status_code == 200
        r = choose(org, "approved", "oidc")
        assert r.status_code == 422 and "need an invitation" in r.json()["detail"]
    assert put(org, "oidc", OTHER).status_code == 200
    assert choose(org, "everyone", "oidc").status_code == 200
    # Another organisation: it is chosen anew.
    moved = OTHER | {"organisation": "https://accounts.google.com"}
    assert put(org, "oidc", moved).status_code == 200
    shown = org.get("/identity/providers", headers=org.admin).json()["providers"]
    (oidc,) = [p for p in shown if p["kind"] == "oidc"]
    assert (oidc["joining"], oidc["can_join"]) == ("nobody", False)
    assert joining.for_anybody("entra", "9188040d-6c67-4b5b-b112-36a304b66dad")
    assert choose(org, "approved", "google").status_code == 404


def test_removing_the_provider_forgets_who_asked(org):
    choose(org, "approved")
    arrive(org, "mia")
    turn(org, "off")
    path = "/identity/providers/entra"
    assert org.delete(path, headers=org.admin).status_code == 204
    assert waiting(org) == []
    assert put(org, "entra", ENTRA).json()["kind"] == "entra"
    (shown,) = org.get("/identity/providers", headers=org.admin).json()["providers"]
    assert shown["joining"] == "nobody"


def test_a_whole_department_at_once(org):
    choose(org, "approved")
    for n in range(5):
        arrive(org, f"p{n}")
    page = org.get(f"{LIST}?limit=3", headers=org.admin).json()
    assert [r["display_name"] for r in page["requests"]] == ["P0", "P1", "P2"]
    more = org.get(f"{LIST}?limit=3&after={page['next']}", headers=org.admin).json()
    assert len(more["requests"]) == 2 and more["next"] is None
    ids = [r["request_id"] for r in page["requests"] + more["requests"]]
    assert decide(org, ids).json() == {"decided": 5}
    assert decide(org, ids * 21).status_code == 422
    assert decide(org, ["x"]).status_code == 422
    assert org.get(f"{LIST}?after=x", headers=org.admin).status_code == 422


def test_old_requests_go(org):
    from jobs import Work
    from test_application_keys import run

    choose(org, "approved")
    for sub in ("mia", "max", "eva"):
        arrive(org, sub)
    mia, maxi, _ = waiting(org)
    decide(org, [maxi["request_id"]], approve=False)
    for column, who in (("asked_at", mia), ("refused_at", maxi)):
        rows(
            org.dsn,
            f"UPDATE nettrades_join_request SET {column} = now() - interval '31 days'"
            " WHERE request_id = %s RETURNING 1",
            who["request_id"],
        )

    async def tidy(pool):
        await joining._tidy(Work(pool, 1, 1))

    run(org.dsn, tidy)
    asked = "SELECT display_name FROM nettrades_join_request"
    assert rows(org.dsn, asked) == [("Eva",)]


def test_who_may(org):
    member, _ = sign_in(org, org.dsn, "moe", "member")
    auditor, _ = sign_in(org, org.dsn, "otto", "auditor")
    seen = org.get(LIST, headers=auditor)
    assert seen.status_code == 200 and seen.json()["may_decide"] is False
    assert org.get(LIST, headers=member).status_code == 403
    for headers in (member, auditor):
        assert choose(org, "everyone", headers=headers).status_code == 403
        assert decide(org, ["x"], headers=headers).status_code == 403
    assert choose(org, "approved", headers=SERVICE).status_code == 200
    asked = (
        "SELECT previous->>'who', value->>'who' FROM nettrades_setting_change"
        " WHERE key = 'sign_in.entra.joining'"
    )
    assert rows(org.dsn, asked) == [("nobody", "approved")]
