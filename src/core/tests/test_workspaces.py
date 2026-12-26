"""#272: workspaces, and who may manage which."""

from __future__ import annotations

import time

import pytest

import test_application_keys as keys
import workspaces
from identity import people
from test_application_keys import SERVICE, bearer, execute, new_key, rows, run, sign_in

coordinator = keys.coordinator


@pytest.fixture
def org(coordinator):
    client, client.dsn = coordinator[0], coordinator[1]
    return client


def person(org, sub, role="member"):
    return sign_in(org, org.dsn, sub, role)


def make(org, headers, name):
    r = org.post("/workspaces", headers=headers, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["workspace_id"]


def names(org, headers, **params):
    r = org.get("/workspaces", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return [w["name"] for w in r.json()["workspaces"]]


def members(org, headers, ws, **params):
    r = org.get(f"/workspaces/{ws}/members", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return {m["name"]: m["workspace_role"] for m in r.json()["members"]}


def actions(org, target):
    sql = "SELECT action FROM nettrades_tenancy_change WHERE target = %s ORDER BY id"
    return [a for (a,) in rows(org.dsn, sql, target)]


def test_an_administrator_makes_and_renames_workspaces(org):
    ada, _ = person(org, "ada", "admin")
    ws = make(org, ada, " Research ")
    assert names(org, ada) == ["Default", "Research"]
    for name in ("research", "Default"):
        r = org.post("/workspaces", headers=ada, json={"name": name})
        assert r.status_code == 422 and "exists already" in r.json()["detail"]
    r = org.put(f"/workspaces/{ws}", headers=ada, json={"name": "R&D 100%"})
    assert r.json()["name"] == "R&D 100%" and r.json()["members"] == 0
    r = org.put(f"/workspaces/{ws}", headers=ada, json={"name": "default"})
    assert r.status_code == 422
    assert names(org, ada, q="0%") == ["R&D 100%"] and names(org, ada, q="_") == []
    # The same name again changes nothing, and is no change to record.
    org.put(f"/workspaces/{ws}", headers=ada, json={"name": "R&D 100%"})
    assert actions(org, ws) == ["create_workspace", "rename_workspace"]
    for bad in ("", "  ", "x" * 201):
        r = org.post("/workspaces", headers=ada, json={"name": bad})
        assert r.status_code == 422, bad


def test_the_list_comes_in_pages(org):
    ada, _ = person(org, "ada", "admin")
    for name in ("b", "C", "a"):
        make(org, ada, name)
    seen, after = [], None
    while True:
        params = {"limit": 2, **({"after": after} if after else {})}
        page = org.get("/workspaces", headers=ada, params=params).json()
        seen += [w["name"] for w in page["workspaces"]]
        after = page["next"]
        if not after:
            break
    assert seen == ["a", "b", "C", "Default"]


def test_an_archived_workspace_lets_nobody_in_until_it_is_back(org):
    ada, _ = person(org, "ada", "admin")
    mia, mia_id = person(org, "mia")
    ws = make(org, ada, "Research")
    org.put(f"/workspaces/{ws}/members/{mia_id}", headers=ada, json={"role": "member"})
    key = bearer(new_key(org, mia, scopes=["models:read"], workspace_id=ws)["key"])

    def gets_in():
        mine = org.get("/identity/me", headers=mia).json()["workspaces"]
        return ws in mine, org.get("/v1/models", headers=key).status_code != 401

    assert gets_in() == (True, True)
    assert org.post(f"/workspaces/{ws}/archive", headers=ada).json()["archived_at"]
    assert gets_in() == (False, False)
    assert names(org, ada) == ["Default"]
    assert names(org, ada, archived=True) == ["Research"]
    path = f"/workspaces/{ws}/members/{mia_id}"
    assert org.put(path, headers=ada, json={"role": "admin"}).status_code == 422

    # The name was taken meanwhile: one of the two needs another one first.
    other = make(org, ada, "research")
    r = org.post(f"/workspaces/{ws}/restore", headers=ada)
    assert r.status_code == 422 and "has this name" in r.json()["detail"]
    org.put(f"/workspaces/{other}", headers=ada, json={"name": "New research"})
    assert org.post(f"/workspaces/{ws}/restore", headers=ada).status_code == 200
    assert gets_in() == (True, True)
    assert actions(org, ws)[-2:] == ["archive_workspace", "restore_workspace"]

    default = org.get("/workspaces", headers=ada, params={"q": "default"}).json()
    default = default["workspaces"][0]["workspace_id"]
    assert org.post(f"/workspaces/{default}/archive", headers=ada).status_code == 422


def test_members_come_and_go(org):
    ada, _ = person(org, "ada", "admin")
    mia, mia_id = person(org, "mia")
    _, ben_id = person(org, "ben")
    ws = make(org, ada, "Research")
    path = f"/workspaces/{ws}/members"
    r = org.put(f"{path}/{mia_id}", headers=ada, json={"role": "member"})
    assert r.json()["workspace_role"] == "member"
    org.put(f"{path}/{ben_id}", headers=ada, json={"role": "member"})
    org.put(f"{path}/{ben_id}", headers=ada, json={"role": "admin"})
    assert members(org, ada, ws) == {"ben": "admin", "mia": "member"}
    assert members(org, ada, ws, q="mi") == {"mia": "member"}
    page = org.get(path, headers=ada, params={"limit": 1}).json()
    page = org.get(path, headers=ada, params={"after": page["next"]}).json()
    assert [m["name"] for m in page["members"]] == ["mia"] and page["next"] is None

    # Their key for this workspace goes with them, and doesn't come back.
    key = bearer(new_key(org, mia, scopes=["models:read"], workspace_id=ws)["key"])
    assert org.delete(f"{path}/{mia_id}", headers=ada).status_code == 204
    org.put(f"{path}/{mia_id}", headers=ada, json={"role": "member"})
    assert org.get("/v1/models", headers=key).status_code == 401
    org.post(f"/identity/people/{ben_id}/disable", headers=ada)
    assert members(org, ada, ws) == {"mia": "member"}
    r = org.put(f"{path}/{ben_id}", headers=ada, json={"role": "member"})
    assert r.status_code == 422 and "closed" in r.json()["detail"]
    assert org.put(path + "/x", headers=ada, json={"role": "member"}).status_code == 422


def test_a_workspaces_administrator_manages_that_one_only(org):
    ada, _ = person(org, "ada", "admin")
    wim, wim_id = person(org, "wim")
    mia, mia_id = person(org, "mia")
    mine, other = make(org, ada, "Mine"), make(org, ada, "Other")
    for ws, role in ((mine, "admin"), (other, "member")):
        org.put(f"/workspaces/{ws}/members/{wim_id}", headers=ada, json={"role": role})
    got = org.get("/workspaces", headers=wim).json()
    assert [w["name"] for w in got["workspaces"]] == ["Mine"]
    assert got["may_change"] is False and got["administers"] == [mine]

    found = org.get(f"/workspaces/{mine}/candidates", headers=wim, params={"q": "mi"})
    assert found.json()["people"] == [
        {
            "principal_id": mia_id,
            "name": "mia",
            "email": "mia@example.org",
            "workspace_role": None,
        }
    ]
    short = org.get(f"/workspaces/{mine}/candidates", headers=wim, params={"q": "m"})
    assert short.status_code == 422  # nobody pages through everybody with it
    path = f"/workspaces/{mine}/members/{mia_id}"
    assert org.put(path, headers=wim, json={"role": "member"}).status_code == 200
    assert members(org, wim, mine) == {"mia": "member", "wim": "admin"}
    assert org.delete(path, headers=wim).status_code == 204

    # Nothing else: not another workspace, and not the workspace itself.
    for method, path, body, code in (
        ("GET", f"/workspaces/{other}/members", None, 404),
        ("GET", f"/workspaces/{other}/candidates?q=mia", None, 404),
        ("PUT", f"/workspaces/{other}/members/{mia_id}", {"role": "member"}, 404),
        ("DELETE", f"/workspaces/{other}/members/{wim_id}", None, 404),
        ("PUT", f"/workspaces/{mine}", {"name": "X"}, 403),
        ("POST", f"/workspaces/{mine}/archive", None, 403),
        ("POST", "/workspaces", {"name": "X"}, 403),
        ("GET", "/identity/people", None, 403),
    ):
        r = org.request(method, path, headers=wim, json=body)
        assert r.status_code == code, (method, path, r.text)
    # Somebody who manages none sees none, also not that one is there.
    assert org.get("/workspaces", headers=mia).json()["workspaces"] == []
    assert org.get(f"/workspaces/{mine}/members", headers=mia).status_code == 404
    # In an archived one its administrator does nothing either.
    org.post(f"/workspaces/{mine}/archive", headers=ada)
    assert org.get(f"/workspaces/{mine}/members", headers=wim).status_code == 404


def test_an_auditor_reads_every_workspace(org):
    ada, _ = person(org, "ada", "admin")
    otto, _ = person(org, "otto", "auditor")
    _, mia_id = person(org, "mia")
    ws = make(org, ada, "Research")
    assert names(org, otto) == ["Default", "Research"]
    assert members(org, otto, ws) == {}
    path = f"/workspaces/{ws}"
    r = org.put(f"{path}/members/{mia_id}", headers=otto, json={"role": "member"})
    assert r.status_code == 404
    assert org.get(f"{path}/candidates?q=mia", headers=otto).status_code == 404
    assert org.post(f"{path}/archive", headers=otto).status_code == 403
    assert org.get("/workspaces").status_code == 401
    assert org.get("/workspaces", headers=SERVICE).json()["may_change"] is True


def test_it_stays_quick_with_many(org):
    execute(
        org.dsn,
        "INSERT INTO nettrades_principal (principal_id, tenant_id, kind, display_name)"
        " SELECT 'prn_' || lpad(n::text, 26, '0'), tenant_id, 'user', 'Person ' || n"
        " FROM nettrades_tenant, generate_series(1, 100000) n",
    )
    execute(
        org.dsn,
        "INSERT INTO nettrades_workspace (workspace_id, tenant_id, name)"
        " SELECT 'wsp_' || lpad(n::text, 26, '0'), tenant_id, 'Team ' || n"
        " FROM nettrades_tenant, generate_series(1, 5000) n",
    )
    execute(
        org.dsn,
        "INSERT INTO nettrades_workspace_membership (workspace_id, principal_id, role,"
        " granted_by) SELECT CASE WHEN x = 0 THEN w.workspace_id ELSE 'wsp_' ||"
        " lpad((1 + n %% 5000)::text, 26, '0') END,"
        " 'prn_' || lpad(n::text, 26, '0'), 'member', 't'"
        " FROM (SELECT workspace_id FROM nettrades_workspace WHERE is_default) w,"
        " generate_series(1, 100000) n, generate_series(0, 1) x",
    )
    execute(org.dsn, "ANALYZE")
    small = "wsp_" + "77".rjust(26, "0")

    async def work(pool):
        took = []
        for ask in (
            lambda: workspaces.find(pool),
            lambda: workspaces.find(pool, "team 49"),
            lambda: people.find(pool, workspace=small),
            lambda: people.find(pool, "person 76", workspace=small),
            lambda: people.find(pool, "person", 8, role_in=small),
        ):
            best = 9.0
            for _ in range(3):
                began = time.perf_counter()
                found = await ask()
                best = min(best, time.perf_counter() - began)
            assert found
            took.append(round(best, 3))
        return took

    took = run(org.dsn, work)
    assert max(took) < 0.5, took
    shown = run(org.dsn, lambda pool: workspaces.find(pool, "default"))
    assert shown[0]["members"] == workspaces.COUNT_MAX + 1
