"""#378: service accounts on the Coordinator (ADR-034, ADR-044).

Covered here, against the real app and a real database:
  - an administrator lists, creates and disables service accounts; an
    auditor lists them; every other role gets 403;
  - an account is made together with its workspaces and one change record
    per step, or not at all;
  - a key can be made for a new account at once, and disabling the account
    revokes its keys in the same step; doing it twice changes nothing more;
  - people never appear in the list and cannot be disabled here;
  - names and workspaces that are not valid are refused;
  - an application key gets 403 on every one of these routes.
"""

from __future__ import annotations

import pytest

import application_keys as ak
import tenancy
import test_application_keys as keys
from test_application_keys import SERVICE, bearer, new_key, rows, run, sign_in

# The fixture: the real app with a database and a token verifier.
coordinator = keys.coordinator

URL = "/identity/service-accounts"


def create(client, headers, name="Nightly job", **body):
    r = client.post(URL, headers=headers, json={"name": name, **body})
    assert r.status_code == 201, r.text
    return r.json()


def listed(client, headers, **params):
    r = client.get(URL, headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()["service_accounts"]


def changes(dsn, target):
    return rows(
        dsn,
        "SELECT action, changed_by FROM nettrades_tenancy_change"
        " WHERE target = %s ORDER BY id",
        target,
    )


def test_an_administrator_makes_an_account_that_a_key_can_be_made_for(coordinator):
    client, dsn = coordinator
    admin, ada = sign_in(client, dsn, "ada", "admin")
    default = run(dsn, tenancy.get_tenant)["default_workspace_id"]

    made = create(client, admin, name="  Nightly job  ")
    assert made["name"] == "Nightly job"
    assert made["disabled_at"] is None
    # Without a workspace it is in the default one.
    assert made["workspaces"] == [
        {"workspace_id": default, "name": "Default", "role": "member"}
    ]
    bot = made["principal_id"]
    assert changes(dsn, bot) == [("create_principal", ada), ("add_member", ada)]
    assert tenancy_roles(dsn, bot) == []

    key = new_key(client, admin, principal_id=bot)
    assert client.get("/assistants", headers=bearer(key["key"])).status_code == 200
    assert listed(client, admin) == [made]


def tenancy_roles(dsn, principal_id):
    """An account for a machine holds no role of the organisation."""
    return run(dsn, lambda pool: tenancy.resolve_principal(pool, principal_id))["roles"]


def test_an_account_is_made_with_all_its_workspaces_or_not_at_all(coordinator):
    client, dsn = coordinator
    admin, _ = sign_in(client, dsn, "ada", "admin")

    async def two_more(pool):
        a = await tenancy.create_workspace(pool, "Archive", changed_by="test")
        b = await tenancy.create_workspace(pool, "Research", changed_by="test")
        return a["workspace_id"], b["workspace_id"]

    gone, research = run(dsn, two_more)
    default = run(dsn, tenancy.get_tenant)["default_workspace_id"]
    # Naming a workspace twice makes it a member once.
    made = create(client, admin, workspace_ids=[research, default, research])
    assert [w["name"] for w in made["workspaces"]] == ["Default", "Research"]

    keys.execute(
        dsn,
        "UPDATE nettrades_workspace SET archived_at = now() WHERE workspace_id = %s",
        gone,
    )
    for ids, status in (
        ([default, gone], 422),
        ([default, tenancy.new_id("wsp")], 404),
        ([default, "Research"], 422),
        ([], 422),
    ):
        r = client.post(URL, headers=admin, json={"name": "x", "workspace_ids": ids})
        assert r.status_code == status, (ids, r.text)
    # Nothing of the refused ones is left.
    assert [a["name"] for a in listed(client, admin)] == ["Nightly job"]


def test_disabling_an_account_revokes_its_keys_in_the_same_step(coordinator):
    client, dsn = coordinator
    admin, ada = sign_in(client, dsn, "ada", "admin")
    bot = create(client, admin)["principal_id"]
    key = new_key(client, admin, principal_id=bot)
    other = new_key(client, admin, principal_id=create(client, admin)["principal_id"])

    r = client.post(
        f"{URL}/{bot}/disable", headers=admin, json={"reason": "replaced by a new job"}
    )
    assert r.status_code == 200, r.text
    off = r.json()
    assert off["disabled_at"] and off["disabled_by"] == ada
    assert off["disabled_by_name"] == "ada"
    assert off["disabled_reason"] == "replaced by a new job"
    assert client.get("/assistants", headers=bearer(key["key"])).status_code == 401
    assert client.get("/assistants", headers=bearer(other["key"])).status_code == 200
    # It is with the disabled ones now.
    assert bot not in [a["principal_id"] for a in listed(client, admin)]
    assert listed(client, admin, disabled=True) == [off]
    # No new key for it.
    r = client.post(
        "/application-keys",
        headers=admin,
        json={"name": "k", "scopes": ["agents"], "principal_id": bot},
    )
    assert r.status_code == 422

    # Again, without a reason: the first time and reason stay.
    r = client.post(f"{URL}/{bot}/disable", headers=admin)
    assert r.status_code == 200 and r.json() == off
    assert [c[0] for c in changes(dsn, bot)].count("disable_principal") == 1


def test_the_list_comes_in_pages_and_is_searched_by_name(coordinator):
    client, _ = coordinator
    for name in ("Nightly report", "Backup", "Editor", "Night watch"):
        create(client, SERVICE, name=name)
    page = client.get(URL, headers=SERVICE, params={"limit": 3}).json()
    names = [a["name"] for a in page["service_accounts"]]
    assert names == ["Night watch", "Editor", "Backup"] and page["may_change"]
    rest = client.get(URL, headers=SERVICE, params={"after": page["next"]}).json()
    assert [a["name"] for a in rest["service_accounts"]] == ["Nightly report"]
    assert rest["next"] is None
    found = listed(client, SERVICE, q=" NIGHT ")
    assert [a["name"] for a in found] == ["Night watch", "Nightly report"]
    assert client.get(URL, headers=SERVICE, params={"after": "x"}).status_code == 422


def test_people_are_not_service_accounts(coordinator):
    client, dsn = coordinator
    admin, ada = sign_in(client, dsn, "ada", "admin")
    _, mia = sign_in(client, dsn, "mia", "member")
    assert listed(client, admin) == []
    for who in (mia, ada, tenancy.new_id("prn"), "prn_x"):
        r = client.post(f"{URL}/{who}/disable", headers=admin)
        assert r.status_code == 404, (who, r.text)
    assert client.get("/identity/me", headers=admin).status_code == 200


@pytest.mark.parametrize(
    "role, reads, writes",
    [
        ("owner", True, True),
        ("admin", True, True),
        ("auditor", True, False),
        ("operator", False, False),
        ("developer", False, False),
        ("reviewer", False, False),
        ("member", False, False),
    ],
)
def test_who_may_list_create_and_disable(coordinator, role, reads, writes):
    client, dsn = coordinator
    bot = create(client, SERVICE)["principal_id"]
    h, _ = sign_in(client, dsn, "pat", role)
    assert client.get(URL, headers=h).status_code == (200 if reads else 403)
    r = client.post(URL, headers=h, json={"name": "Backup"})
    assert r.status_code == (201 if writes else 403)
    r = client.post(f"{URL}/{bot}/disable", headers=h)
    assert r.status_code == (200 if writes else 403)


def test_the_service_key_works_and_says_for_whom(coordinator):
    client, dsn = coordinator
    h = {**SERVICE, "X-NETTRADES-On-Behalf-Of": "Ada%20L"}
    bot = create(client, h)["principal_id"]
    assert changes(dsn, bot)[0] == ("create_principal", "service:Ada L")
    assert client.get(URL).status_code == 401


def test_an_application_key_is_refused(coordinator):
    client, _ = coordinator
    bot = create(client, SERVICE)["principal_id"]
    key = new_key(client, SERVICE, principal_id=bot, scopes=list(ak.SCOPES))["key"]
    for method, path in (("GET", URL), ("POST", URL), ("POST", f"{URL}/{bot}/disable")):
        r = client.request(method, path, headers=bearer(key), json={"name": "x"})
        assert r.status_code == 403, (method, path)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 101},
        {"name": "two\nlines"},
        {"name": 5},
        {"name": "x", "role": "admin"},
        {"name": "x", "workspace_ids": "Default"},
    ],
)
def test_values_that_are_not_valid_are_refused(coordinator, body):
    client, _ = coordinator
    assert client.post(URL, headers=SERVICE, json=body).status_code == 422
    assert listed(client, SERVICE) == []


def test_a_reason_that_is_too_long_is_refused(coordinator):
    client, _ = coordinator
    bot = create(client, SERVICE)["principal_id"]
    r = client.post(f"{URL}/{bot}/disable", headers=SERVICE, json={"reason": "x" * 501})
    assert r.status_code == 422
    assert listed(client, SERVICE)[0]["disabled_at"] is None
