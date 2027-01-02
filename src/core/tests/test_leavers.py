"""#638, ADR-034 (e): whoever leaves the organisation loses their access here.

The tokens are made here as Keycloak makes them; that it does is checked with a
real one in test_keycloak_integration.py.
"""

from __future__ import annotations

import time

import jwt
import pytest

import test_application_keys as keys
from test_application_keys import (
    _PRIV,
    AUDIENCE,
    ISSUER,
    SERVICE,
    bearer,
    new_key,
    rows,
    sign_in,
)

coordinator = keys.coordinator
HOUR = 3600


def signed_in(sub, *, hours_ago=0.0, through="own-entra", **more):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": sub,
        "typ": "Bearer",
        "sid": f"{sub}-{hours_ago}-{through}",
        "iat": now,
        "auth_time": now - int(hours_ago * HOUR),
        "exp": now + 300,
        "email_verified": False,
        **({"identity_provider": through} if through else {}),
        **more,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return bearer(jwt.encode(claims, _PRIV, algorithm="RS256", headers={"kid": "k1"}))


@pytest.fixture
def org(coordinator):
    client, dsn = coordinator
    client.dsn = dsn

    def provider(state):
        rows(
            dsn,
            "INSERT INTO nettrades_setting (key, value, changed_by) VALUES"
            " ('sign_in.entra', jsonb_build_object('state', %s::text), 'test')"
            " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value RETURNING 1",
            state,
        )

    provider("on")
    client.provider = provider
    client.me = lambda h: client.get("/identity/me", headers=h)
    client.admin, _ = sign_in(client, dsn, "ada", "admin")
    return client


def confirmed(org, sub):
    asked = (
        "SELECT provider, extract(epoch FROM now() - confirmed_at)::float8 / 3600"
        " FROM nettrades_principal_identity WHERE subject = %s"
    )
    return rows(org.dsn, asked, sub)[0]


def change(org, key, value):
    h, path = org.admin, f"/settings/{key}"
    assert org.put(path, headers=h, json={"value": value}).status_code == 200


def test_after_a_day_they_sign_in_again(org):
    sign_in(org, org.dsn, "mia", "member")
    assert org.me(signed_in("mia", hours_ago=23.9)).status_code == 200
    r = org.me(signed_in("mia", hours_ago=24.1))
    assert r.status_code == 401
    assert r.json()["detail"].startswith("Sign in again: ")
    said = r.headers["WWW-Authenticate"]
    assert 'error="insufficient_user_authentication"' in said
    assert 'max_age="86400"' in said
    # A token that doesn't say when counts as too long ago.
    assert org.me(signed_in("mia", auth_time=None)).status_code == 401
    assert org.me(signed_in("mia", auth_time="now")).status_code == 401
    # The administrator chooses the time.
    change(org, "signin.provider_hours", 72)
    assert org.me(signed_in("mia", hours_ago=71)).status_code == 200
    assert org.me(signed_in("mia", hours_ago=73)).status_code == 401


def test_who_has_an_account_here_only_is_left_alone(org):
    sign_in(org, org.dsn, "mia", "member")
    assert org.me(signed_in("mia", through=None, hours_ago=2000)).status_code == 200
    assert confirmed(org, "mia") == (None, None)


def test_a_password_here_is_no_way_around_it(org):
    sign_in(org, org.dsn, "mia", "member")
    sign_in(org, org.dsn, "olga", "owner")
    for who in ("mia", "olga"):
        assert org.me(signed_in(who)).status_code == 200
    r = org.me(signed_in("mia", through=None))
    assert r.status_code == 403
    assert r.json()["detail"] == "Use the sign-in of your organisation"
    asked = "SELECT reason FROM nettrades_signin_event WHERE outcome = 'refused'"
    assert rows(org.dsn, asked) == [("own_sign_in",)]
    # An owner is the way back in when the provider is away.
    assert org.me(signed_in("olga", through=None)).status_code == 200
    # While it is off or being tried, everybody can use the password they have.
    for state in ("off", "test"):
        org.provider(state)
        assert org.me(signed_in("mia", through=None)).status_code == 200


def test_the_time_is_written_once_for_each_sign_in(org):
    sign_in(org, org.dsn, "mia", "member")
    earlier, later = signed_in("mia", hours_ago=5), signed_in("mia", hours_ago=2)
    org.me(earlier)
    provider, hours = confirmed(org, "mia")
    assert provider == "entra" and 4.9 < hours < 5.1
    row = "SELECT xmin::text FROM nettrades_principal_identity WHERE subject = 'mia'"
    before = rows(org.dsn, row)
    org.me(earlier)
    assert rows(org.dsn, row) == before
    org.me(later)
    assert 1.9 < confirmed(org, "mia")[1] < 2.1
    # A session that is older, in another program, doesn't turn it back; and a
    # clock that is ahead doesn't reach into the future.
    org.me(earlier)
    assert 1.9 < confirmed(org, "mia")[1] < 2.1
    org.me(signed_in("mia", hours_ago=-1))
    assert 0 <= confirmed(org, "mia")[1] < 0.1


def test_their_keys_pause_and_work_again(org):
    h, _ = sign_in(org, org.dsn, "mia", "member")
    key = {"X-API-Key": new_key(org, h, scopes=["models:read"])["key"]}

    def works():
        r = org.get("/v1/models", headers=key)
        return r.status_code != 403 or r.json()

    def signed_in_days_ago(days):
        asked = (
            "UPDATE nettrades_principal_identity SET confirmed_at ="
            " now() - make_interval(hours => %s) WHERE subject = 'mia' RETURNING 1"
        )
        rows(org.dsn, asked, int(days * 24))

    assert works() is True  # no provider: never
    org.me(signed_in("mia"))
    signed_in_days_ago(6.9)
    assert works() is True
    signed_in_days_ago(7.1)
    assert "is paused" in str(works()) and "7 days" in str(works())
    change(org, "keys.pause_days", 30)
    assert works() is True
    change(org, "keys.pause_days", None)
    # Nobody can confirm while it is off, so nothing pauses then.
    org.provider("off")
    assert works() is True
    org.provider("on")
    assert works() is not True
    org.me(signed_in("mia"))
    assert works() is True


def test_a_program_with_a_service_account_goes_on(org):
    r = org.post(
        "/identity/service-accounts", headers=org.admin, json={"name": "nightly"}
    )
    assert r.status_code == 201, r.text
    made = new_key(
        org,
        org.admin,
        scopes=["models:read"],
        principal_id=r.json()["principal_id"],
    )
    org.me(signed_in("ada"))
    rows(
        org.dsn,
        "UPDATE nettrades_principal_identity SET confirmed_at = now() - interval"
        " '90 days' RETURNING 1",
    )
    r = org.get("/v1/models", headers={"X-API-Key": made["key"]})
    assert r.status_code != 403, r.text


def test_the_administration_says_which_provider_is_on(org, monkeypatch):
    """providers.py keeps the state that this goes by."""
    from identity import accounts, providers
    from test_providers import ENTRA, Keycloak

    k = Keycloak()
    monkeypatch.setattr(accounts, "_keycloak", lambda *_: k)
    monkeypatch.setattr(providers, "_keycloak", lambda: k)
    k.used.add("own-entra")
    k.users["olga"] = {"id": "olga", "enabled": True, "password": True}
    sign_in(org, org.dsn, "olga", "owner")
    path = "/identity/providers/entra"

    def state():
        asked = "SELECT value->>'state' FROM nettrades_setting WHERE key = 'sign_in.entra'"  # fmt: skip
        return rows(org.dsn, asked)[0][0]

    def turn(to):
        return org.put(f"{path}/state", headers=SERVICE, json={"state": to}).status_code

    assert org.put(path, headers=SERVICE, json=ENTRA).status_code == 200
    assert state() == "test"
    assert turn("on") == 200 and state() == "on"
    # Keycloak didn't confirm: what it was before still counts.
    k.breaks_on_change = True
    assert turn("off") == 503 and state() == "on"
    k.breaks_on_change = False
    assert turn("off") == 200 and state() == "off"
    k.breaks_on_change = True
    assert turn("on") == 503 and state() == "off"
    k.breaks_on_change = False
    assert org.delete(path, headers=SERVICE).status_code == 204 and state() == "off"
