"""#842: groups for departments. Somebody who is put into "Accounts" gets what
Accounts opens, and loses it with one change when they go to "Sales".

The Coordinator's own app and database; the tokens are those of
test_application_keys.
"""

from __future__ import annotations

import asyncio
import json
import time

import psycopg
import pytest

import groups
import tenancy
import test_application_keys as keys
from test_application_keys import SERVICE, new_key, rows, run, sign_in

coordinator = keys.coordinator


class Org:
    def __init__(self, client, dsn):
        self.client, self.dsn = client, dsn
        self.ada, self.ada_id = sign_in(client, dsn, "ada", "admin")

    def person(self, name, role="member"):
        """Signed in, and in no workspace."""
        me, who = sign_in(self.client, self.dsn, name, role)
        with psycopg.connect(self.dsn) as conn:
            conn.execute(
                "DELETE FROM nettrades_workspace_membership WHERE principal_id = %s",
                (who,),
            )
        return me, who

    def ask(self, method, path, body=None, me=None):
        return self.client.request(method, path, headers=me or self.ada, json=body)

    def workspace(self, name):
        r = self.ask("POST", "/workspaces", {"name": name})
        assert r.status_code == 201, r.text
        return r.json()["workspace_id"]

    def group(self, name, *workspaces):
        r = self.ask("POST", "/groups", {"name": name})
        assert r.status_code == 201, r.text
        g = r.json()["group_id"]
        for w in workspaces:
            assert self.ask("PUT", f"/groups/{g}/workspaces/{w}").status_code == 204, w
        return g

    def move(self, who, *to):
        r = self.ask("PUT", f"/identity/people/{who}/groups", {"groups": list(to)})
        assert r.status_code == 200, r.text
        return r.json()

    def mine(self, me):
        return set(self.ask("GET", "/identity/me", me=me).json()["workspaces"])

    def recorded(self, target):
        sql = (
            "SELECT action FROM nettrades_tenancy_change WHERE target = %s ORDER BY id"
        )
        return [a for (a,) in rows(self.dsn, sql, target)]


@pytest.fixture
def org(coordinator):
    return Org(*coordinator)


def test_changing_the_department_is_one_change(org):
    books, deals, both = (org.workspace(n) for n in ("Books", "Deals", "Everybody"))
    accounts, sales = org.group("Accounts", books, both), org.group(
        "Sales", deals, both
    )
    mia, mia_id = org.person("mia")
    assert org.mine(mia) == set()

    got = org.move(mia_id, accounts)
    assert org.mine(mia) == {books, both}
    assert [g["name"] for g in got["groups"]] == ["Accounts"]
    # The next request counts, in one step: never in both, never in neither.
    org.move(mia_id, sales)
    assert org.mine(mia) == {deals, both}
    said = org.ask("GET", f"/identity/people/{mia_id}/access").json()
    assert said["name"] == "mia" and said["roles"] == ["member"]
    assert [
        (w["name"], w["role"], w["directly"], w["groups"]) for w in said["workspaces"]
    ] == [
        ("Deals", "member", False, ["Sales"]),
        ("Everybody", "member", False, ["Sales"]),
    ]
    assert org.recorded(mia_id)[-3:].count("join_group") == 2
    # The same again changes nothing, and is no change in the record.
    before = org.recorded(mia_id)
    org.move(mia_id, sales)
    assert org.recorded(mia_id) == before
    org.move(mia_id)
    assert org.mine(mia) == set()


def test_rights_add_up_and_no_group_takes_one_away(org):
    books = org.workspace("Books")
    a, b = org.group("Accounts", books), org.group("Management", books)
    mia, mia_id = org.person("mia")
    member = f"/workspaces/{books}/members/{mia_id}"
    assert org.ask("PUT", member, {"role": "admin"}).status_code == 200
    org.move(mia_id, a, b)
    said = org.ask("GET", f"/identity/people/{mia_id}/access").json()["workspaces"]
    (only,) = said
    # An administrator of the workspace stays one, whatever the groups say.
    assert (only["role"], only["directly"]) == ("admin", True)
    assert only["groups"] == ["Accounts", "Management"]
    assert org.ask("DELETE", member).status_code == 204
    org.move(mia_id, b)
    assert org.mine(mia) == {books}
    org.move(mia_id)
    assert org.mine(mia) == set()


def test_a_key_ends_with_the_last_way_in(org):
    books, other = org.workspace("Books"), org.workspace("Other")
    a, b = org.group("Accounts", books, other), org.group("Management", books)
    mia, mia_id = org.person("mia")
    org.move(mia_id, a, b)
    alive = (
        "SELECT workspace_id FROM nettrades_application_key WHERE revoked_at IS NULL"
    )
    for w in (books, other):
        assert new_key(org.client, mia, workspace_id=w)["workspace_id"] == w
    org.move(mia_id, b)
    assert rows(org.dsn, alive) == [(books,)]
    path = f"/groups/{b}/workspaces/{books}"
    assert org.ask("DELETE", path).status_code == 204
    assert rows(org.dsn, alive) == []
    # Coming back brings no old key back.
    org.move(mia_id, a)
    assert org.mine(mia) == {books, other} and rows(org.dsn, alive) == []


def test_leaving_a_workspace_directly_keeps_the_key_while_a_group_opens_it(org):
    books = org.workspace("Books")
    a = org.group("Accounts", books)
    mia, mia_id = org.person("mia")
    member = f"/workspaces/{books}/members/{mia_id}"
    org.ask("PUT", member, {"role": "member"})
    org.move(mia_id, a)
    assert new_key(org.client, mia, workspace_id=books)["workspace_id"] == books
    open_keys = (
        "SELECT count(*) FROM nettrades_application_key WHERE revoked_at IS NULL"
    )
    assert org.ask("DELETE", member).status_code == 204
    assert org.mine(mia) == {books} and rows(org.dsn, open_keys) == [(1,)]
    assert org.ask("DELETE", f"/groups/{a}").status_code == 204
    assert org.mine(mia) == set() and rows(org.dsn, open_keys) == [(0,)]


def test_a_group_that_goes_closes_what_it_opened(org):
    books = org.workspace("Books")
    a = org.group("Accounts", books)
    mia, mia_id = org.person("mia")
    org.move(mia_id, a)
    r = org.ask("GET", f"/groups/{a}/people").json()
    assert [p["name"] for p in r["people"]] == ["mia"] and r["next"] is None
    (listed,) = org.ask("GET", "/groups?q=acc").json()["groups"]
    assert listed["people"] == 1
    assert listed["workspaces"] == [
        {"workspace_id": books, "name": "Books", "archived": False}
    ]
    assert org.ask("DELETE", f"/groups/{a}").status_code == 204
    assert org.mine(mia) == set()
    assert org.ask("GET", f"/groups/{a}/people").status_code == 404
    detail = "SELECT detail FROM nettrades_tenancy_change WHERE action = 'delete_group'"
    assert rows(org.dsn, detail) == [
        ({"name": "Accounts", "people": 1, "workspaces": [books]},)
    ]


def test_limited_to_one_workspace_only_its_groups_are_seen(org):
    """The database itself shows no other workspace's groups (Row-Level
    Security), and lets nobody change them there."""
    books, deals = org.workspace("Books"), org.workspace("Deals")
    accounts, sales = org.group("Accounts", books), org.group("Sales", deals)
    ids = {n: org.person(n)[1] for n in ("mia", "rob")}
    org.move(ids["mia"], accounts)
    org.move(ids["rob"], sales)
    with psycopg.connect(org.dsn) as conn:
        conn.execute("SET LOCAL ROLE nettrades_workspace_scope")
        see = {
            "nettrades_group_workspace": "group_id",
            "nettrades_group_member": "principal_id",
            "nettrades_workspace_access": "principal_id",
        }
        for workspace, group, who in (
            (books, accounts, "mia"),
            (deals, sales, "rob"),
            ("", None, None),
        ):
            conn.execute(
                "SELECT set_config('nettrades.workspace_id', %s, true)", (workspace,)
            )
            for table, column in see.items():
                got = {r[0] for r in conn.execute(f"SELECT {column} FROM {table}")}
                want = group if column == "group_id" else ids.get(who)
                assert got - {org.ada_id} == ({want} if want else set()), table
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM nettrades_group_member")


def test_an_archived_workspace_stays_closed(org):
    books = org.workspace("Books")
    a = org.group("Accounts", books)
    mia, mia_id = org.person("mia")
    org.move(mia_id, a)
    assert org.ask("POST", f"/workspaces/{books}/archive").status_code == 200
    assert org.mine(mia) == set()
    other = org.group("Sales")
    r = org.ask("PUT", f"/groups/{other}/workspaces/{books}")
    assert r.status_code == 422 and "archived" in r.json()["detail"]


def test_who_may_read_and_change_them(org):
    books = org.workspace("Books")
    a = org.group("Accounts", books)
    mia, mia_id = org.person("mia")
    otto, _ = org.person("otto", "auditor")
    reads = ("/groups", f"/groups/{a}/people", f"/identity/people/{mia_id}/access")
    for path in reads:
        assert org.ask("GET", path, me=otto).status_code == 200, path
        assert org.ask("GET", path, me=mia).status_code == 403, path
    assert org.ask("GET", "/groups", me=otto).json()["may_change"] is False
    for method, path, body in (
        ("POST", "/groups", {"name": "Mine"}),
        ("PUT", f"/groups/{a}", {"name": "Mine"}),
        ("DELETE", f"/groups/{a}", None),
        ("PUT", f"/groups/{a}/workspaces/{books}", None),
        ("DELETE", f"/groups/{a}/workspaces/{books}", None),
        ("PUT", f"/identity/people/{mia_id}/groups", {"groups": [a]}),
    ):
        for me in (mia, otto):
            assert org.ask(method, path, body, me).status_code == 403, (method, path)
    assert org.ask("GET", "/groups", me=SERVICE).json()["may_change"] is True


def test_wrong_questions(org):
    a = org.group("Accounts")
    _, mia_id = org.person("mia")
    r = org.ask("POST", "/groups", {"name": " accounts "})
    assert r.status_code == 409 and "this name" in r.json()["detail"]
    b = org.group("Sales")
    assert org.ask("PUT", f"/groups/{b}", {"name": "ACCOUNTS"}).status_code == 409
    assert org.ask("PUT", f"/groups/{b}", {"name": "Selling"}).json()["name"] == (
        "Selling"
    )
    nobody = tenancy.new_id("grp")
    people = f"/identity/people/{mia_id}/groups"
    assert org.ask("PUT", people, {"groups": [a, nobody]}).status_code == 404
    # All of it or nothing.
    assert org.ask("GET", f"/identity/people/{mia_id}/access").json()["groups"] == []
    assert org.ask("PUT", people, {"groups": ["x"]}).status_code == 422
    assert org.ask("POST", "/groups", {"name": "x", "role": "owner"}).status_code == 422
    assert org.ask("DELETE", f"/groups/{nobody}").status_code == 404
    path = f"/groups/{a}/workspaces/{tenancy.new_id('wsp')}"
    assert org.ask("PUT", path).status_code == 404


def test_two_changes_at_once_leave_one_of_them(org):
    a, b = org.group("Accounts"), org.group("Sales")
    _, mia_id = org.person("mia")

    async def go(pool):
        await asyncio.gather(
            *(
                groups.move(pool, mia_id, to, changed_by="test")
                for to in ([a], [b], [a], [b])
            )
        )
        return (await groups.access_of(pool, mia_id))["groups"]

    assert len(run(org.dsn, go, 4)) == 1


def test_groups_come_in_pages(org):
    for n in range(5):
        org.group(f"Group {n}")
    seen, after = [], ""
    while True:
        r = org.ask("GET", f"/groups?limit=2{after}").json()
        seen += [g["name"] for g in r["groups"]]
        if not r["next"]:
            break
        after = f"&after={r['next']}"
    assert seen == [f"Group {n}" for n in range(5)]


def test_a_request_stays_fast_with_very_many(org):
    """100,000 people in 1,000 groups that open 200 workspaces."""
    with psycopg.connect(org.dsn) as conn:
        ((tenant,),) = conn.execute("SELECT tenant_id FROM nettrades_tenant")
        for sql in (
            "INSERT INTO nettrades_principal (principal_id, tenant_id, kind,"
            " display_name) SELECT 'prn_' || lpad(n::text, 26, '0'), %(t)s, 'user',"
            " 'Person ' || n FROM generate_series(1, 100000) n",
            "INSERT INTO nettrades_workspace (workspace_id, tenant_id, name)"
            " SELECT 'wsp_' || lpad(n::text, 26, '0'), %(t)s, 'Space ' || n"
            " FROM generate_series(1, 200) n",
            "INSERT INTO nettrades_workspace_membership (workspace_id, principal_id,"
            " role, granted_by) SELECT 'wsp_' || lpad((n %% 200 + 1)::text, 26, '0'),"
            " 'prn_' || lpad(n::text, 26, '0'), 'member', 'x'"
            " FROM generate_series(1, 100000) n",
            "INSERT INTO nettrades_group (group_id, tenant_id, name, created_by)"
            " SELECT 'grp_' || lpad(n::text, 26, '0'), %(t)s, 'Dep ' || n, 'x'"
            " FROM generate_series(1, 1000) n",
            "INSERT INTO nettrades_group_member (principal_id, group_id, added_by)"
            " SELECT 'prn_' || lpad(p::text, 26, '0'),"
            " 'grp_' || lpad(((p * 7 + i * 131) %% 1000 + 1)::text, 26, '0'), 'x'"
            " FROM generate_series(1, 100000) p, generate_series(1, 3) i",
            "INSERT INTO nettrades_group_workspace (group_id, workspace_id, opened_by)"
            " SELECT 'grp_' || lpad(g::text, 26, '0'),"
            " 'wsp_' || lpad(((g + i * 17) %% 200 + 1)::text, 26, '0'), 'x'"
            " FROM generate_series(1, 1000) g, generate_series(1, 5) i",
        ):
            conn.execute(sql, {"t": tenant})
        conn.commit()
        conn.autocommit = True
        conn.execute("ANALYZE")
        who = f"prn_{4711:026d}"
        # Neither reads more than this person's own rows.
        for where in ("principal_id = %s", "principal_id = %s AND workspace_id = %s"):
            args = (who, f"wsp_{5:026d}")[: where.count("%s")]
            ((plan,),) = conn.execute(
                "EXPLAIN (ANALYZE, FORMAT JSON) SELECT workspace_id, role"
                f" FROM nettrades_workspace_access WHERE {where}",
                args,
            )
            assert "Seq Scan" not in json.dumps(plan), where
            took = []
            for _ in range(200):
                at = time.perf_counter()
                conn.execute(
                    "SELECT workspace_id, role FROM nettrades_workspace_access"
                    f" WHERE {where}",
                    args,
                ).fetchall()
                took.append(time.perf_counter() - at)
            print(where, f"{sorted(took)[100] * 1000:.2f} ms")
            assert sorted(took)[100] < 0.02
