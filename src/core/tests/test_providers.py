"""#638: an administrator connects the organisation's own sign-in.

Keycloak is a stand-in here; test_keycloak_integration.py goes the same way
with a real one and a second realm as the organisation's provider.
"""

from __future__ import annotations

import json

import pytest

import test_application_keys as keys
from identity import accounts, providers
from identity.keycloak_admin import KeycloakError
from test_application_keys import ISSUER, SERVICE, rows, sign_in

coordinator = keys.coordinator

SECRET = "s3cret-of-the-program"
TENANT = "1b4e28ba-2fa1-41d2-883f-0016d3cca427"
ENTRA = {"organisation": TENANT, "client_id": "abc", "client_secret": SECRET}
OKTA = "https://example.okta.com"
GOOGLE = {"organisation": "example.org", "client_id": "abc", "client_secret": SECRET}
OTHER = {"organisation": OKTA, "client_id": "abc", "client_secret": SECRET}


class Keycloak:
    """The part of KeycloakAdmin that providers.py uses. As the real one, it
    shows stars for a secret, and keeps the secret when it gets stars back."""

    def __init__(self):
        self.kept, self.secrets, self.used, self.away = {}, {}, set(), False
        self.breaks_on_change = False
        self.users, self.asked, self.described = {}, [], {}
        self.known_by, self.ids = {}, ["6e7a1b2c-0000-4000-8000-00000000000a"]

    def _there(self, change=False):
        if self.away or (change and self.breaks_on_change):
            raise KeycloakError("Keycloak unreachable (ConnectError)")

    def providers(self):
        self._there()
        return [self.provider(a) for a in self.kept]

    def provider(self, alias):
        self._there()
        return json.loads(self.kept[alias]) if alias in self.kept else None

    def provider_description(self, address):
        self._there()
        self.asked.append(address)
        issuer = address.removesuffix("/.well-known/openid-configuration")
        return self.described.get(address) or {
            "issuer": issuer,
            "authorizationUrl": f"{issuer}/authorize",
            "tokenUrl": f"{issuer}/token",
            "jwksUrl": f"{issuer}/keys",
            "validateSignature": "true",
        }

    def put_provider(self, spec, *, new=False, known_by=None):
        self._there(change=True)
        self.known_by[spec["alias"]] = known_by
        spec = json.loads(json.dumps(spec))
        alias, given = spec["alias"], spec["config"]["clientSecret"]
        assert new is (alias not in self.kept)
        if given != "**********":
            self.secrets[alias] = given
        spec["config"]["clientSecret"] = "**********"
        self.kept[alias] = json.dumps(spec)

    def remove_provider(self, alias):
        self._there(change=True)
        self.kept.pop(alias, None)

    def provider_was_used(self, alias):
        self._there()
        return alias in self.used

    def ids_at_provider(self, alias):
        self._there()
        return self.ids if alias in self.used else []

    def person(self, sub):
        self._there()
        return self.users.get(sub)

    def person_can_enter_here(self, user):
        return user["password"]

    def close(self):
        pass


@pytest.fixture
def keycloak(monkeypatch):
    k = Keycloak()
    monkeypatch.setattr(accounts, "_keycloak", lambda *_: k)
    monkeypatch.setattr(providers, "_keycloak", lambda: k)
    monkeypatch.setenv("NETTRADES_WEB_URL", "https://ai.example.org")
    return k


@pytest.fixture
def org(coordinator, keycloak):
    client, dsn = coordinator
    client.dsn = dsn
    client.admin, _ = sign_in(client, dsn, "ada", "admin")
    return client


def put(org, kind, body, who=None):
    r = org.put(f"/identity/providers/{kind}", headers=who or org.admin, json=body)
    assert SECRET not in r.text
    return r


def turn(org, kind, state):
    path = f"/identity/providers/{kind}/state"
    return org.put(path, headers=org.admin, json={"state": state})


def an_owner_with_a_password(org, keycloak, **more):
    sign_in(org, org.dsn, "olga", "owner")
    keycloak.users["olga"] = {"id": "olga", "enabled": True, "password": True, **more}


def record(org):
    asked = "SELECT key, previous, value FROM nettrades_setting_change ORDER BY 1, changed_at"  # fmt: skip
    return rows(org.dsn, asked)


def test_from_nothing_to_the_sign_in_page_and_away_again(org, keycloak):
    r = org.get("/identity/providers", headers=org.admin).json()
    assert r["providers"] == [] and r["may_change"] is True
    entra = r["kinds"][0]
    assert entra == {
        "kind": "entra",
        "redirect_uri": f"{ISSUER}/broker/own-entra/endpoint",
        "test_address": "https://ai.example.org/auth/login?with=entra",
    }

    r = put(org, "entra", ENTRA)
    assert r.status_code == 200, r.text
    shown = {
        "kind": "entra",
        "name": "Microsoft",
        "organisation": TENANT,
        "client_id": "abc",
        "state": "test",
        "used": False,
    }
    assert r.json() == shown
    # Joining without an invitation: test_joining.py.
    shown |= {"joining": "nobody", "can_join": True}
    r = org.get("/identity/providers", headers=org.admin)
    assert r.json()["providers"] == [shown] and SECRET not in r.text
    assert keycloak.secrets == {"own-entra": SECRET}
    kept = keycloak.provider("own-entra")
    assert kept["enabled"] and kept["hideOnLogin"]

    # First somebody has to have signed in with it, then there has to be a way
    # back in without it.
    r = turn(org, "entra", "on")
    assert r.status_code == 409 and "nobody has signed in" in r.json()["detail"]
    keycloak.used.add("own-entra")
    r = turn(org, "entra", "on")
    assert r.status_code == 409 and "an owner needs a password" in r.json()["detail"]
    an_owner_with_a_password(org, keycloak)
    assert turn(org, "entra", "on").json()["state"] == "on"
    kept = keycloak.provider("own-entra")
    assert kept["enabled"] and not kept["hideOnLogin"]

    # On: it can't be removed. Off, it can.
    path = "/identity/providers/entra"
    assert org.delete(path, headers=org.admin).status_code == 409
    assert turn(org, "entra", "off").json()["state"] == "off"
    assert keycloak.provider("own-entra")["enabled"] is False
    assert org.delete(path, headers=org.admin).status_code == 204
    assert org.delete(path, headers=org.admin).status_code == 404
    assert keycloak.kept == {}

    changes = record(org)
    assert [(b and b["state"], a and a["state"]) for _, b, a in changes] == [
        (None, "test"),
        ("test", "on"),
        ("on", "off"),
        ("off", None),
    ]
    assert {k for k, *_ in changes} == {"sign_in.entra"}
    assert SECRET not in str(changes) and changes[0][2]["new_secret"] is True


@pytest.mark.parametrize(
    "kind, body, provider, issuer, domain",
    [
        ("entra", ENTRA, "oidc", f"https://login.microsoftonline.com/{TENANT}/v2.0", 0),
        ("google", OTHER | {"organisation": "Example.org"}, "google", 0, "example.org"),
        ("oidc", OTHER, "oidc", OKTA, 0),
    ],
)
def test_it_is_fixed_to_one_organisation(
    org, keycloak, kind, body, provider, issuer, domain
):
    assert put(org, kind, body).status_code == 200
    kept = keycloak.provider(f"own-{kind}")
    config = kept["config"]
    assert kept["providerId"] == provider
    assert config.get("issuer", 0) == issuer and config.get("hostedDomain", 0) == domain
    # Microsoft gives each program another "sub"; the object ID is the person.
    assert keycloak.known_by[f"own-{kind}"] == ("oid" if kind == "entra" else None)
    # The address that it sends counts for nothing, and its tokens aren't kept.
    assert kept["trustEmail"] is False and kept["storeToken"] is False
    if provider == "oidc":
        assert config["validateSignature"] == config["useJwksUrl"] == "true"
        assert config["pkceEnabled"] == "true" and config["pkceMethod"] == "S256"
        assert config["jwksUrl"] == f"{issuer}/keys"


@pytest.mark.parametrize(
    "kind, body, said",
    [
        ("entra", {"organisation": "common"}, "Directory (tenant) ID"),
        ("entra", {"organisation": "organizations"}, "Directory (tenant) ID"),
        ("entra", {"organisation": f"{TENANT}/x"}, "Directory (tenant) ID"),
        ("google", {"organisation": "*"}, "the domain"),
        ("google", {"organisation": "example"}, "the domain"),
        ("oidc", {"organisation": "http://id.example.org"}, "https://"),
        ("oidc", {"organisation": "https://127.0.0.1"}, "full name"),
        ("oidc", {"organisation": "https://[::1]:8443"}, "full name"),
        ("oidc", {"organisation": "https://keycloak"}, "full name"),
        ("oidc", {"organisation": "https://a:b@id.example.org"}, "no user"),
        ("oidc", {"organisation": "https://id.example.org/?a=b"}, "no ?"),
        ("oidc", {"organisation": "https://id.example.org:99999"}, "not an address"),
        ("oidc", {"client_id": ""}, "the program's ID"),
        ("oidc", {"client_id": "a\nb"}, "the program's ID"),
        ("oidc", {"client_secret": ""}, "the secret"),
        ("oidc", {"client_secret": 5}, "a text is needed: client_secret"),
        ("oidc", {"name": "x" * 61}, "the name"),
        ("oidc", {"trustEmail": "true"}, "only these fields"),
    ],
)
def test_what_is_entered_is_checked(org, keycloak, kind, body, said):
    r = put(org, kind, OTHER | body)
    assert r.status_code == 422 and said in r.json()["detail"], r.text
    assert keycloak.kept == {} and keycloak.asked == [] and record(org) == []


@pytest.mark.parametrize(
    "found, said",
    [
        # Another organisation's, or one for everybody.
        ({"issuer": "https://other.example.org"}, "calls itself https://other"),
        ({"issuer": OKTA, "authorizationUrl": f"{OKTA}/a"}, "not complete"),
        (
            {
                "issuer": OKTA,
                "authorizationUrl": f"{OKTA}/a",
                "tokenUrl": "http://id.example.org/t",
                "jwksUrl": f"{OKTA}/k",
            },
            "https://",
        ),
    ],
)
def test_the_providers_own_description_has_to_fit(org, keycloak, found, said):
    keycloak.described[f"{OKTA}/.well-known/openid-configuration"] = found
    r = put(org, "oidc", OTHER)
    assert r.status_code == 422 and said in r.json()["detail"], r.text
    assert keycloak.kept == {}


def test_nobody_becomes_somebody_else_by_a_change(org, keycloak):
    """The same permanent ID could be another person at another organisation."""
    put(org, "oidc", OTHER)
    elsewhere = {"organisation": "https://id.example.net", "client_id": "abc"}
    # Not used yet: it can go elsewhere, with the secret for there.
    r = put(org, "oidc", elsewhere)
    assert r.status_code == 422 and "the secret" in r.json()["detail"]
    assert put(org, "oidc", OTHER | {"client_id": "abd"}).status_code == 200

    keycloak.used.add("own-oidc")
    for change in (elsewhere | {"client_secret": SECRET}, OTHER):
        r = put(org, "oidc", change)
        assert r.status_code == 409 and "Remove it first" in r.json()["detail"]
    # The name and the secret can change; what isn't given stays, and so does
    # the state.
    an_owner_with_a_password(org, keycloak)
    assert turn(org, "oidc", "on").status_code == 200
    same = {"organisation": OKTA, "client_id": "abd"}
    r = put(org, "oidc", same | {"name": "Okta"})
    assert r.status_code == 200 and r.json()["name"] == "Okta"
    assert r.json()["state"] == "on"
    assert keycloak.secrets["own-oidc"] == SECRET
    put(org, "oidc", same | {"client_secret": "new-one"})
    assert keycloak.secrets["own-oidc"] == "new-one"


@pytest.mark.parametrize("kind, body", [("entra", ENTRA), ("google", GOOGLE)])
def test_the_program_can_be_registered_anew(org, keycloak, kind, body):
    """Where the ID of a person is the organisation's, not the program's."""
    put(org, kind, body)
    keycloak.used.add(f"own-{kind}")
    anew = body | {"client_id": "new-one"}
    r = put(org, kind, {k: v for k, v in anew.items() if k != "client_secret"})
    assert r.status_code == 422 and "the secret" in r.json()["detail"]
    r = put(org, kind, anew)
    assert r.status_code == 200 and r.json()["client_id"] == "new-one"
    other = {"entra": TENANT.replace("1", "2"), "google": "example.net"}[kind]
    r = put(org, kind, body | {"organisation": other})
    assert r.status_code == 409 and "its organisation stays" in r.json()["detail"]


@pytest.mark.parametrize("ids", [[], [""], ["a-sub-of-this-program"]], ids=str)
def test_without_the_object_id_it_stays_off_the_sign_in_page(org, keycloak, ids):
    put(org, "entra", ENTRA)
    keycloak.used.add("own-entra")
    an_owner_with_a_password(org, keycloak)
    keycloak.ids = ids
    r = turn(org, "entra", "on")
    assert r.status_code == 409 and "object ID" in r.json()["detail"]


@pytest.mark.parametrize(
    "olga", [{"password": False}, {"enabled": False}, None], ids=str
)
def test_a_way_back_in_is_an_owner_who_can_sign_in_here(org, keycloak, olga):
    put(org, "entra", ENTRA)
    keycloak.used.add("own-entra")
    if olga is not None:
        an_owner_with_a_password(org, keycloak, **olga)
    else:
        sign_in(org, org.dsn, "olga", "owner")  # not in Keycloak any more
    assert turn(org, "entra", "on").status_code == 409


def test_when_keycloak_is_away_it_says_so(org, keycloak):
    keycloak.away = True
    assert org.get("/identity/providers", headers=org.admin).status_code == 503
    assert put(org, "entra", ENTRA).status_code == 503
    assert record(org) == []
    # It went away in the middle: the record doesn't claim that it was done.
    keycloak.away, keycloak.breaks_on_change = False, True
    r = put(org, "entra", ENTRA)
    assert r.status_code == 503 and "did not confirm" in r.json()["detail"]
    assert [a for *_, a in record(org)][1] == {"not_confirmed": True}


def test_without_the_installer_it_says_what_to_do(org, monkeypatch):
    monkeypatch.setattr(providers, "_keycloak", lambda: None)
    r = org.get("/identity/providers", headers=org.admin)
    assert r.status_code == 503 and "init-keycloak.sh" in r.json()["detail"]


def test_who_may(org, keycloak):
    otto, _ = sign_in(org, org.dsn, "otto", "auditor")
    mia, _ = sign_in(org, org.dsn, "mia", "member")
    r = org.get("/identity/providers", headers=otto)
    assert r.status_code == 200 and r.json()["may_change"] is False
    assert org.get("/identity/providers", headers=mia).status_code == 403
    path = "/identity/providers/entra"
    for who in (otto, mia):
        assert put(org, "entra", ENTRA, who).status_code == 403
        r = org.put(f"{path}/state", headers=who, json={"state": "off"})
        assert r.status_code == 403
        assert org.delete(path, headers=who).status_code == 403
    assert put(org, "saml", ENTRA).status_code == 404
    assert put(org, "entra", ENTRA, SERVICE).status_code == 200
    assert turn(org, "google", "off").status_code == 404
    assert turn(org, "entra", "maybe").status_code == 422
