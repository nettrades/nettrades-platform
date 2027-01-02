"""#272: an administrator invites people, gives them roles, and closes accounts.

Keycloak is a stand-in here; test_keycloak_integration.py goes the same way
with a real one.
"""

from __future__ import annotations

import asyncio
import json

import pytest

import jobs
import tenancy
import test_application_keys as keys
from identity import accounts, people
from identity.keycloak_admin import KeycloakError
from test_application_keys import (
    ISSUER,
    SERVICE,
    bearer,
    new_key,
    rows,
    run,
    sign_in,
    token,
)

coordinator = keys.coordinator


class Keycloak:
    """The part of KeycloakAdmin that accounts.py uses."""

    def __init__(self):
        self.users, self.away = {}, False
        # The mails: (address, seconds). no_mail: the mail server takes none.
        self.mails, self.no_mail = [], False

    def _there(self):
        if self.away:
            raise KeycloakError("Keycloak unreachable (ConnectError)")

    def add(self, sub, email=None, **more):
        self.users[sub] = {
            "id": sub,
            "email": email or f"{sub}@example.org",
            "enabled": True,
            "sessions": 1,
            **more,
        }

    def person_by_email(self, email):
        self._there()
        return next((u for u in self.users.values() if u["email"] == email), None)

    def person(self, sub):
        self._there()
        return self.users.get(sub)

    def ensure_person(self, email, password):
        self._there()
        self.add(email.split("@")[0], email, password=password)
        return True

    def person_has_password(self, user):
        return not user.get("provider")

    def set_first_password(self, sub, password):
        self.users[sub].update(password=password, sessions=0)

    def mail_invitation(self, sub, seconds):
        if self.no_mail:
            raise KeycloakError("PUT execute-actions-email answered 500")
        self.mails.append((self.users[sub]["email"], seconds))

    def remove_second_factors(self, sub):
        self._there()
        self.users[sub].pop("codes", None)

    def set_enabled(self, sub, enabled):
        self._there()
        self.users[sub].update(enabled=enabled, sessions=0)

    def close(self):
        pass


@pytest.fixture
def org(coordinator, monkeypatch):
    client, dsn = coordinator
    keycloak = Keycloak()
    monkeypatch.setattr(accounts, "_keycloak", lambda *_: keycloak)
    monkeypatch.setenv("NETTRADES_WEB_URL", "https://ai.example.org")
    client.keycloak, client.dsn = keycloak, dsn
    return client


def person(org, sub, role):
    """Signed in: the headers and the ID."""
    org.keycloak.add(sub)
    return sign_in(org, org.dsn, sub, role)


def invite(org, headers, email, role="member", **more):
    return org.post(
        "/identity/invitations",
        headers=headers,
        json={"email": email, "role": role, **more},
    )


def recorded(org, target):
    return [
        a
        for (a,) in rows(
            org.dsn,
            "SELECT action FROM nettrades_tenancy_change WHERE target = %s ORDER BY id",
            target,
        )
    ]


# -----------------------------------------------------------------------------
# Inviting
# -----------------------------------------------------------------------------
def test_an_invitation_makes_the_account_with_a_first_password(org, caplog):
    ada, ada_id = person(org, "ada", "admin")
    r = invite(org, ada, " Mia@Example.org ")
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    made = r.json()
    assert made["account"] == "ready" and made["email"] == "mia@example.org"
    assert made["sign_in_at"] == "https://ai.example.org/chat"
    password = made["first_password"]
    assert org.keycloak.users["mia"]["password"] == password
    assert len(password) == 23 and len(set(password)) > 6

    # Shown once: not in the list, the records or the log.
    (listed,) = org.get("/identity/invitations", headers=ada).json()["invitations"]
    assert listed["invitation_id"] == made["invitation_id"]
    assert listed["invited_by_name"] == "ada"
    kept = json.dumps(listed) + caplog.text
    kept += str(rows(org.dsn, "SELECT detail FROM nettrades_tenancy_change"))
    assert password not in kept

    # Lost before the first sign-in: another one.
    again = f"/identity/invitations/{made['invitation_id']}/password"
    other = org.post(again, headers=ada).json()["first_password"]
    assert other != password and org.keycloak.users["mia"]["password"] == other
    assert recorded(org, made["invitation_id"]) == [
        "create_invitation",
        "first_password",
    ]

    # Used: the invitation gives no password any more.
    assert org.get("/identity/me", headers=bearer(token("mia"))).status_code == 200
    assert org.post(again, headers=ada).status_code == 404
    assert org.keycloak.users["mia"]["password"] == other


def test_an_invitation_by_mail_gives_nobody_a_password(org, caplog):
    ada, _ = person(org, "ada", "admin")
    r = invite(org, ada, "Mia@example.org", mail=True)
    made = r.json()
    assert r.status_code == 201 and made["account"] == "ready"
    assert made["mailed"] is True and made["first_password"] is None
    ((to, seconds),) = org.keycloak.mails
    assert to == "mia@example.org" and 3 * 86400 - 60 < seconds <= 3 * 86400
    assert org.keycloak.users["mia"]["password"]  # one that nobody has seen
    assert "mia@example.org" not in caplog.text

    # Again, with a new link, and the password from before is gone.
    before = org.keycloak.users["mia"]["password"]
    again = f"/identity/invitations/{made['invitation_id']}/mail"
    r = org.post(again, headers=ada)
    assert r.json()["mailed"] is True and r.json()["first_password"] is None
    assert len(org.keycloak.mails) == 2
    assert org.keycloak.users["mia"]["password"] != before
    assert recorded(org, made["invitation_id"]) == [
        "create_invitation",
        "first_password",
    ]

    # No longer than the invitation.
    invite(org, ada, "day@example.org", mail=True, days=1)
    assert org.keycloak.mails[-1][1] <= 86400
    # Withdrawn: nothing is sent any more.
    org.delete(f"/identity/invitations/{made['invitation_id']}", headers=ada)
    assert org.post(again, headers=ada).status_code == 404
    assert len(org.keycloak.mails) == 3


def test_without_a_mail_the_administrator_has_the_password(org):
    ada, _ = person(org, "ada", "admin")
    org.keycloak.no_mail = True
    made = invite(org, ada, "mia@example.org", mail=True).json()
    assert made["mailed"] is False
    assert made["first_password"] == org.keycloak.users["mia"]["password"]
    again = f"/identity/invitations/{made['invitation_id']}/mail"
    r = org.post(again, headers=ada)
    assert r.headers["Cache-Control"] == "no-store" and r.json()["mailed"] is False
    assert r.json()["first_password"] == org.keycloak.users["mia"]["password"]

    # Nobody asked for a mail, or there is no password to choose here.
    org.keycloak.no_mail = False
    assert invite(org, ada, "bob@example.org").json()["mailed"] is None
    r = invite(org, ada, "eve@example.org", mail=True, account=False).json()
    assert r["mailed"] is None and r["invitation_link"]
    assert org.keycloak.mails == []


def test_the_screen_knows_whether_a_mail_can_go(org, monkeypatch):
    import keycloak_mail

    ada, _ = person(org, "ada", "admin")
    listed = org.get("/identity/invitations", headers=ada).json()
    assert listed["can_mail"] is False  # no mail server

    async def is_on(pool):
        return {"state": "on", "why": ""}

    monkeypatch.setattr(keycloak_mail, "state", is_on)
    listed = org.get("/identity/invitations", headers=ada).json()
    assert listed["can_mail"] is True


def test_somebody_with_access_is_not_invited_again(org):
    ada, _ = person(org, "ada", "admin")
    _, mia_id = person(org, "mia", "member")
    r = invite(org, ada, "mia@example.org", "operator")
    assert r.status_code == 409 and "already" in r.json()["detail"]
    org.post(f"/identity/people/{mia_id}/disable", headers=ada)
    r = invite(org, ada, "mia@example.org")
    assert r.status_code == 409 and "open it again" in r.json()["detail"]
    assert "password" not in org.keycloak.users["mia"]
    assert org.get("/identity/invitations", headers=ada).json()["invitations"] == []


def test_without_an_account_the_invitation_counts_too(org, monkeypatch):
    ada, _ = person(org, "ada", "admin")
    # The organisation's own provider, chosen by the administrator or found.
    r = invite(org, ada, "ben@example.org", account=False).json()
    assert (r["account"], r["first_password"]) == ("elsewhere", None)
    assert r["invitation_link"].startswith(LINK_PAGE)
    assert "ben" not in org.keycloak.users
    org.keycloak.add("cleo", provider="entra")
    r = invite(org, ada, "cleo@example.org").json()
    assert (r["account"], r["first_password"]) == ("elsewhere", None)
    assert r["invitation_link"].startswith(LINK_PAGE)
    # Keycloak is away: the password can be made later.
    org.keycloak.away = True
    r = invite(org, ada, "dan@example.org")
    assert r.status_code == 201 and r.json()["account"] == "unavailable"
    org.keycloak.away = False
    again = f"/identity/invitations/{r.json()['invitation_id']}/password"
    assert org.post(again, headers=ada).json()["account"] == "ready"
    monkeypatch.setattr(accounts, "_keycloak", lambda *_: None)
    assert invite(org, ada, "eve@example.org").json()["account"] == "not_set_up"


LINK_PAGE = "https://ai.example.org/auth/invited#nti_"


def accept(org, who, link):
    """who signs in with the organisation's own accounts, and has the link."""
    return org.post(
        "/identity/invitations/accept",
        headers=bearer(who) if who else {},
        json={"link": link.partition("#")[2]},
    )


def test_a_link_works_once_whatever_the_address_of_the_sign_in(org, caplog):
    ada, _ = person(org, "ada", "admin")
    r = invite(org, ada, "ben@example.org", "operator", account=False)
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    made, link = r.json(), r.json()["invitation_link"]
    assert made["by_link"] is True

    # Shown once: not in the list, the records, the table or the log.
    (listed,) = org.get("/identity/invitations", headers=ada).json()["invitations"]
    assert listed["by_link"] is True and "link_hash" not in listed
    kept = json.dumps(listed) + caplog.text
    kept += str(rows(org.dsn, "SELECT detail FROM nettrades_tenancy_change"))
    kept += str(rows(org.dsn, "SELECT * FROM nettrades_invitation"))
    assert link.partition("#")[2] not in kept

    # Somebody with the invited address, and without the link, has no access.
    me = "/identity/me"
    assert org.get(me, headers=bearer(token("ben"))).status_code == 403
    # Nobody signed in, the service key and a link that never was: nothing.
    assert accept(org, None, link).status_code == 401
    secret = {"link": link.partition("#")[2]}
    r = org.post("/identity/invitations/accept", headers=SERVICE, json=secret)
    assert r.status_code == 401
    r = accept(org, token("b.jones"), "#nti_" + "x" * 43)
    assert (r.status_code, r.json()["detail"]) == (
        403,
        "this link does not work any more",
    )

    # The person's own account has another address.
    who = token("b.jones")
    r = accept(org, who, link)
    assert (r.status_code, r.json()) == (200, {"joined": True})
    r = org.get(me, headers=bearer(who))
    assert r.status_code == 200 and r.json()["roles"] == ["operator"]
    # Pressed twice by them: nothing happens. By somebody else: refused.
    assert accept(org, who, link).json() == {"joined": False}
    assert accept(org, token("thief"), link).status_code == 403
    assert org.get(me, headers=bearer(token("thief"))).status_code == 403


def test_a_new_link_ends_the_one_before(org):
    ada, _ = person(org, "ada", "admin")
    made = invite(org, ada, "ben@example.org", account=False).json()
    path = f"/identity/invitations/{made['invitation_id']}"
    # It has no password, and an invitation with a password has no link.
    r = org.post(f"{path}/password", headers=ada)
    assert r.status_code == 409 and "used with a link" in r.json()["detail"]
    other = invite(org, ada, "mia@example.org").json()
    assert other["invitation_link"] is None and other["by_link"] is False
    r = org.post(f"/identity/invitations/{other['invitation_id']}/link", headers=ada)
    assert r.status_code == 404

    r = org.post(f"{path}/link", headers=ada)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    new = r.json()["invitation_link"]
    assert new.startswith(LINK_PAGE) and new != made["invitation_link"]
    assert recorded(org, made["invitation_id"]) == [
        "create_invitation",
        "invitation_link",
    ]
    assert accept(org, token("ben"), made["invitation_link"]).status_code == 403
    assert accept(org, token("ben"), new).json() == {"joined": True}
    assert org.post(f"{path}/link", headers=ada).status_code == 404

    # Withdrawn: the link of that invitation ends too.
    last = invite(org, ada, "dan@example.org", account=False).json()
    org.delete(f"/identity/invitations/{last['invitation_id']}", headers=ada)
    assert accept(org, token("dan"), last["invitation_link"]).status_code == 403


def test_no_link_is_made_without_an_address_for_it(org, monkeypatch):
    ada, _ = person(org, "ada", "admin")
    made = invite(org, ada, "ben@example.org", account=False).json()
    monkeypatch.setenv("NETTRADES_WEB_URL", "")
    r = invite(org, ada, "dan@example.org", account=False)
    assert r.status_code == 409 and "address" in r.json()["detail"]
    path = f"/identity/invitations/{made['invitation_id']}/link"
    assert org.post(path, headers=ada).status_code == 409
    # Nothing has changed: one invitation, and its link still works.
    (one,) = org.get("/identity/invitations", headers=ada).json()["invitations"]
    assert one["invitation_id"] == made["invitation_id"]
    assert accept(org, token("ben"), made["invitation_link"]).json()["joined"]


def test_a_bad_address_makes_no_account(org):
    ada, _ = person(org, "ada", "admin")
    for bad in ("nobody", "a b@example.org", "x@y"):
        assert invite(org, ada, bad).status_code == 422
    assert list(org.keycloak.users) == ["ada"]


def test_invitations_come_in_pages(org, monkeypatch):
    from routes import people as routes

    monkeypatch.setattr(routes, "INVITATIONS_PAGE", 2)
    ada, _ = person(org, "ada", "admin")
    for n in range(5):
        invite(org, ada, f"p{n}@example.org")
    seen, after = [], None
    while True:
        params = {"after": after} if after else {}
        page = org.get("/identity/invitations", headers=ada, params=params).json()
        seen += [i["email"] for i in page["invitations"]]
        after = page["next"]
        if not after:
            break
    assert seen == [f"p{n}@example.org" for n in (4, 3, 2, 1, 0)]


# -----------------------------------------------------------------------------
# Roles
# -----------------------------------------------------------------------------
def test_an_administrator_gives_and_takes_roles(org):
    ada, _ = person(org, "ada", "admin")
    mia, mia_id = person(org, "mia", "member")
    path = f"/identity/people/{mia_id}/roles"
    assert org.get("/jobs", headers=mia).status_code == 403
    r = org.put(path, headers=ada, json={"roles": ["operator", "member", "operator"]})
    assert r.status_code == 200 and r.json()["roles"] == ["member", "operator"]
    assert org.get("/jobs", headers=mia).status_code == 200
    org.put(path, headers=ada, json={"roles": ["auditor"]})
    assert org.get("/audit", headers=mia).status_code == 200
    assert org.put("/settings/x", headers=mia, json={}).status_code == 403
    assert recorded(org, mia_id)[-4:] == [
        "grant_role",
        "grant_role",
        "remove_role",
        "remove_role",
    ]
    for bad in ([], ["king"], "member", None):
        r = org.put(path, headers=ada, json={"roles": bad})
        assert r.status_code == 422, bad
    nobody = path.replace(mia_id, tenancy.new_id("prn"))
    r = org.put(nobody, headers=ada, json={"roles": ["member"]})
    assert r.status_code == 404


def test_only_an_owner_touches_an_owner(org):
    olga, olga_id = person(org, "olga", "owner")
    ada, ada_id = person(org, "ada", "admin")
    invited = invite(org, olga, "otto@example.org", "owner").json()["invitation_id"]
    before = dict(org.keycloak.users["olga"]), dict(org.keycloak.users["otto"])
    for method, path, body in (
        ("POST", "/identity/invitations", {"email": "x@example.org", "role": "owner"}),
        ("POST", f"/identity/invitations/{invited}/password", None),
        ("POST", f"/identity/invitations/{invited}/link", None),
        ("POST", f"/identity/invitations/{invited}/mail", None),
        ("PUT", f"/identity/people/{ada_id}/roles", {"roles": ["owner"]}),
        ("PUT", f"/identity/people/{olga_id}/roles", {"roles": ["member"]}),
        ("POST", f"/identity/people/{olga_id}/disable", None),
        ("POST", f"/identity/people/{olga_id}/enable", None),
        ("POST", f"/identity/people/{olga_id}/password", None),
    ):
        r = org.request(method, path, headers=ada, json=body)
        assert r.status_code == 403, (method, path, r.text)
    assert "x" not in org.keycloak.users
    assert before == (org.keycloak.users["olga"], org.keycloak.users["otto"])
    # An owner may, and so may the service key of the computer itself.
    r = org.put(
        f"/identity/people/{ada_id}/roles", headers=olga, json={"roles": ["owner"]}
    )
    assert r.json()["roles"] == ["owner"]
    r = org.post(f"/identity/people/{ada_id}/password", headers=SERVICE)
    assert r.json()["account"] == "ready"


def test_there_is_always_an_owner(org):
    olga, olga_id = person(org, "olga", "owner")
    path = f"/identity/people/{olga_id}"
    r = org.put(f"{path}/roles", headers=olga, json={"roles": ["admin"]})
    assert r.status_code == 409 and "only owner" in r.json()["detail"]
    assert org.post(f"{path}/disable", headers=olga).status_code == 409  # themselves
    r = org.post(f"{path}/disable", headers=SERVICE)
    assert r.status_code == 409 and "only owner" in r.json()["detail"]
    # An owner whose account is closed doesn't count.
    _, otto_id = person(org, "otto", "owner")
    r = org.post(f"/identity/people/{otto_id}/disable", headers=olga)
    assert r.status_code == 200, r.text
    r = org.put(f"{path}/roles", headers=olga, json={"roles": ["admin"]})
    assert r.status_code == 409


def test_two_owners_at_once_leave_one(org):
    ids = [person(org, sub, "owner")[1] for sub in ("olga", "otto", "orla")]

    async def all_at_once(pool):
        changes = [
            people.set_roles(pool, i, ["member"], by_owner=True, changed_by="t")
            for i in ids[:2]
        ] + [people.close(pool, ids[2], reason="x", by_owner=True, changed_by="t")]
        return await asyncio.gather(*changes, return_exceptions=True)

    results = run(org.dsn, all_at_once, max_size=5)
    assert sum(isinstance(r, people.LastOwner) for r in results) == 1, results
    assert results.count(None) == 2


# -----------------------------------------------------------------------------
# Closing and opening an account
# -----------------------------------------------------------------------------
def test_a_closed_account_has_no_access_at_once(org):
    ada, ada_id = person(org, "ada", "admin")
    mia, mia_id = person(org, "mia", "member")
    key = new_key(org, mia, scopes=["models:read"])["key"]
    assert org.get("/v1/models", headers=bearer(key)).status_code != 401
    path = f"/identity/people/{mia_id}"
    r = org.post(f"{path}/disable", headers=ada, json={"reason": "left"}).json()
    assert r["account"] == "done" and r["disabled_reason"] == "left"
    assert r["disabled_by_name"] == "ada" and ada_id == r["disabled_by"]
    assert org.get("/identity/me", headers=mia).status_code == 401
    assert org.get("/v1/models", headers=bearer(key)).status_code == 401
    at_keycloak = org.keycloak.users["mia"]
    assert (at_keycloak["enabled"], at_keycloak["sessions"]) == (False, 0)
    assert org.post(f"{path}/password", headers=ada).status_code == 409

    r = org.post(f"{path}/enable", headers=ada).json()
    assert r["roles"] == ["member"] and r["disabled_at"] is None
    assert org.get("/identity/me", headers=mia).status_code == 200
    assert org.get("/v1/models", headers=bearer(key)).status_code == 401
    assert at_keycloak["enabled"] is True
    assert recorded(org, mia_id)[-2:] == ["disable_principal", "enable_principal"]


def test_closing_works_while_keycloak_is_away(org):
    ada, _ = person(org, "ada", "admin")
    mia, mia_id = person(org, "mia", "member")
    path = f"/identity/people/{mia_id}"
    org.keycloak.away = True
    assert org.post(f"{path}/disable", headers=ada).json()["account"] == "unavailable"
    assert org.get("/identity/me", headers=mia).status_code == 401
    # Opening waits for it: a half-open account would be hard to understand.
    assert org.post(f"{path}/enable", headers=ada).status_code == 503
    assert org.get("/identity/me", headers=mia).status_code == 401

    # The job that was queued with the closing does it later, by itself.
    ((payload, attempts),) = rows(
        org.dsn,
        "SELECT payload, max_attempts FROM nettrades_job_run WHERE job = %s",
        people.END_SIGNIN,
    )
    assert attempts > 10

    def job():
        return run(
            org.dsn, lambda pool: accounts._end_signin(jobs.Work(pool, 1, 1, payload))
        )

    with pytest.raises(jobs.JobFailed):
        job()
    org.keycloak.away = False
    job()
    assert org.keycloak.users["mia"]["enabled"] is False
    # Opened again before the job came: it leaves the account alone.
    assert org.post(f"{path}/enable", headers=ada).status_code == 200
    job()
    assert org.keycloak.users["mia"]["enabled"] is True


def test_a_forgotten_password(org):
    ada, _ = person(org, "ada", "admin")
    _, mia_id = person(org, "mia", "member")
    _, cleo_id = person(org, "cleo", "member")
    org.keycloak.users["cleo"]["provider"] = "entra"
    r = org.post(f"/identity/people/{mia_id}/password", headers=ada)
    assert r.headers["cache-control"] == "no-store"
    assert org.keycloak.users["mia"]["password"] == r.json()["first_password"]
    assert org.keycloak.users["mia"]["sessions"] == 0
    r = org.post(f"/identity/people/{cleo_id}/password", headers=ada).json()
    assert (r["account"], r["first_password"]) == ("elsewhere", None)
    assert "password" not in org.keycloak.users["cleo"]


def test_a_service_account_is_no_person(org):
    ada, _ = person(org, "ada", "admin")
    robot = org.post(
        "/identity/service-accounts", headers=ada, json={"name": "Nightly"}
    ).json()["principal_id"]
    path = f"/identity/people/{robot}"
    r = org.put(f"{path}/roles", headers=ada, json={"roles": ["admin"]})
    assert r.status_code == 404
    for what in ("disable", "enable", "password"):
        assert org.post(f"{path}/{what}", headers=ada).status_code == 404


# -----------------------------------------------------------------------------
# The list
# -----------------------------------------------------------------------------
def test_the_list_has_roles_and_the_last_sign_in(org):
    ada, ada_id = person(org, "ada", "admin")
    _, mia_id = person(org, "mia", "member")
    _, zed_id = person(org, "zed", "member")
    org.post(f"/identity/people/{zed_id}/disable", headers=ada)

    def ask(**params):
        return org.get("/identity/people", headers=ada, params=params).json()

    got = ask()
    assert [p["principal_id"] for p in got["people"]] == [ada_id, mia_id]
    assert got["people"][0]["roles"] == ["admin"] and got["next"] is None
    assert got["people"][0]["last_signin_at"] and got["people"][0]["created_at"]
    assert (got["me"], got["may_change"], got["is_owner"]) == (ada_id, True, False)
    assert [p["name"] for p in ask(role="admin")["people"]] == ["ada"]
    assert [p["principal_id"] for p in ask(closed=True)["people"]] == [zed_id]
    assert ask(q="mia", role="admin")["people"] == []
    first = ask(limit=1)
    assert first["next"] == ada_id
    second = ask(limit=1, after=first["next"])
    assert [p["principal_id"] for p in second["people"]] == [mia_id]
    assert second["next"] is None
    for bad in ({"role": "king"}, {"after": "x"}):
        r = org.get("/identity/people", headers=ada, params=bad)
        assert r.status_code == 422, bad


def test_a_search_that_fits_very_many_says_so(org, monkeypatch):
    ada, _ = person(org, "ada", "admin")
    for sub in ("ann", "amy", "abe"):
        person(org, sub, "member")
    monkeypatch.setattr(people, "MANY", 3)

    def ask(**params):
        got = org.get("/identity/people", headers=ada, params=params).json()
        return [p["name"] for p in got["people"]], got["many"]

    names, many = ask(q="a")
    assert many is True and len(names) == 3 and names == sorted(names)
    assert ask(q="am") == (["amy"], False)
    # The role counts before the limit, so nobody who holds it is missed.
    assert ask(q="a", role="admin") == (["ada"], False)
    assert ask()[1] is False and len(ask()[0]) == 4


def test_an_auditor_reads_and_changes_nothing(org):
    ada, _ = person(org, "ada", "admin")
    otto, _ = person(org, "otto", "auditor")
    mia, mia_id = person(org, "mia", "member")
    inv = invite(org, ada, "new@example.org").json()["invitation_id"]
    r = org.get("/identity/people", headers=otto).json()
    assert len(r["people"]) == 3 and r["may_change"] is False
    assert org.get("/identity/invitations", headers=otto).status_code == 200
    for who in (otto, mia):
        for method, path, body in (
            ("POST", "/invitations", {"email": "x@example.org", "role": "member"}),
            ("POST", f"/invitations/{inv}/password", None),
            ("POST", f"/invitations/{inv}/link", None),
            ("POST", f"/invitations/{inv}/mail", None),
            ("DELETE", f"/invitations/{inv}", None),
            ("PUT", f"/people/{mia_id}/roles", {"roles": ["admin"]}),
            ("POST", f"/people/{mia_id}/disable", None),
            ("POST", f"/people/{mia_id}/enable", None),
            ("POST", f"/people/{mia_id}/password", None),
        ):
            r = org.request(method, f"/identity{path}", headers=who, json=body)
            assert r.status_code == 403, (method, path)
    assert org.get("/identity/people", headers=mia).status_code == 403


def test_the_password_is_not_in_a_text_of_the_object():
    made = accounts.Made("ready", accounts.new_password())
    assert made.password not in f"{made} {made!r}"


def test_the_client_needs_its_address_and_secret(monkeypatch, tmp_path):
    monkeypatch.delenv("NETTRADES_KEYCLOAK_URL", raising=False)
    monkeypatch.setenv("NETTRADES_PEOPLE_SECRET_FILE", str(tmp_path / "none"))
    assert accounts._keycloak() is None
    monkeypatch.setenv("NETTRADES_KEYCLOAK_URL", "http://keycloak:8080")
    assert accounts._keycloak() is None
    (tmp_path / "none").write_text("s3cret\n")
    k = accounts._keycloak()
    assert k._credentials["client_secret"] == "s3cret" and k._realm == "nettrades"
    k.close()
    assert ISSUER.endswith(k._realm)
