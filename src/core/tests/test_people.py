"""#238: an administrator finds a person by name or address."""

from __future__ import annotations

import time

import pytest

import test_application_keys as keys
from identity import people
from test_application_keys import SERVICE, execute, run, sign_in

coordinator = keys.coordinator


def add(dsn, number, name, kind="user"):
    execute(
        dsn,
        "INSERT INTO nettrades_principal (principal_id, tenant_id, kind, display_name)"
        " SELECT 'prn_' || lpad(%s, 26, '0'), tenant_id, %s, %s FROM nettrades_tenant",
        str(number),
        kind,
        name,
    )


def find(dsn, text="", limit=20):
    return [p["name"] for p in run(dsn, lambda pool: people.find(pool, text, limit))]


def test_a_person_is_found_by_any_word(coordinator):
    client, dsn = coordinator
    admin, admin_id = sign_in(client, dsn, "ada", "admin")
    mine = run(dsn, lambda pool: people.find(pool, "ada@example"))
    assert [p["email"] for p in mine] == ["ada@example.org"]
    names = ["Zoë Smith-Jones", "Grace Hopper", "Seán O'Brien", "Ben 100% _x"]
    for n, name in enumerate(names):
        add(dsn, n, name)
    add(dsn, 90, "Grace the robot", "service_account")
    add(dsn, 91, "Grace who left")
    execute(
        dsn,
        "UPDATE nettrades_principal SET disabled_at = now()"
        " WHERE display_name = 'Grace who left'",
    )
    for text, expected in (
        ("grace", ["Grace Hopper"]),
        ("HOP gra", ["Grace Hopper"]),
        ("jon", ["Zoë Smith-Jones"]),
        ("zoë", ["Zoë Smith-Jones"]),
        ("o'bri", ["Seán O'Brien"]),
        ("race", []),
        ("%", []),
        ("_", []),
        ("' | !qq & (", []),
        ("\\", []),
    ):
        assert find(dsn, text) == expected, text
    everybody = find(dsn)
    assert everybody == sorted(everybody, key=str.lower) and len(everybody) == 5
    assert find(dsn, limit=2) == everybody[:2]

    r = client.get("/identity/people", headers=admin, params={"q": "hopper"})
    assert [p["name"] for p in r.json()["people"]] == ["Grace Hopper"]


def test_only_an_administrator_or_auditor_finds_people(coordinator):
    client, dsn = coordinator
    member, _ = sign_in(client, dsn, "mia", "member")
    auditor, _ = sign_in(client, dsn, "otto", "auditor")
    assert client.get("/identity/people", headers=member).status_code == 403
    assert client.get("/identity/people", headers=auditor).status_code == 200
    assert client.get("/identity/people").status_code == 401
    assert client.get("/identity/people", headers=SERVICE).status_code == 200


def test_me_has_the_names_of_the_workspaces(coordinator):
    client, dsn = coordinator
    member, _ = sign_in(client, dsn, "mia", "member")
    me = client.get("/identity/me", headers=member).json()
    assert me["workspace_names"] == {ws: "Default" for ws in me["workspaces"]}


@pytest.mark.parametrize("text", ["person99", "person 4242", ""])
def test_it_stays_quick_among_many(coordinator, text):
    _, dsn = coordinator
    execute(
        dsn,
        "INSERT INTO nettrades_principal (principal_id, tenant_id, kind, display_name)"
        " SELECT 'prn_' || lpad(n::text, 26, '0'), tenant_id, 'user',"
        " 'Person' || n || ' Person ' || n FROM nettrades_tenant,"
        " generate_series(1, 200000) n",
    )
    execute(dsn, "ANALYZE nettrades_principal")

    async def timed(pool):
        start = time.perf_counter()
        for _ in range(5):
            found = await people.find(pool, text)
        return found, (time.perf_counter() - start) / 5

    found, took = run(dsn, timed)
    print(f"{text!r}: {len(found)} in {took * 1000:.1f} ms")
    assert found and took < 0.2
