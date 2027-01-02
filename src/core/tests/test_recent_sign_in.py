"""#571, ADR-034 decision 8: the most sensitive steps need a recent sign-in.

The real app with tokens as in test_identity_access.py. That a real Keycloak
puts the time of the sign-in into its tokens, with and without a second factor,
is checked in test_keycloak_integration.py; the pages, in launcher/test-e2e/
web-sign-in-again.js.

Covered here:
  - the exact list of the routes that need one, so none is lost by accident;
  - a sign-in that is too old, or a token that does not say when it was, gets
    the 401 of RFC 9470 and nothing has changed; a recent one goes on;
  - roles come first: who may not do it isn't asked to sign in again;
  - the time is a setting, and changing it needs a recent sign-in itself;
  - the service key has no such time and keeps working;
  - the web interface passes the answer on to its page.
"""

from __future__ import annotations

import json
import time

import pytest

import test_identity_access as signed_in
import test_ui_experts as ui
from identity import access

coordinator = signed_in.coordinator
bearer, invite, token = signed_in.bearer, signed_in.invite, signed_in.token
SETTING = "/settings/signin.recent_minutes"
CHALLENGE = (
    'Bearer error="insufficient_user_authentication",'
    ' error_description="A more recent sign-in is needed", max_age="900"'
)
ADA = {"id": "prn_ada", "name": "Ada", "roles": ["admin"], "is_admin": True}


def minutes_ago(minutes, sub="ada"):
    return bearer(token(sub, auth_time=int(time.time()) - minutes * 60))


def test_the_routes_that_need_a_recent_sign_in_are_exactly_these():
    import app as app_module

    got = sorted(
        (sorted(r.methods)[0], r.path)
        for r in access.every_route(app_module.app.routes)
        if access.needs_recent_signin(r)
    )
    assert got == sorted(
        [
            # Accounts
            ("PUT", "/identity/people/{principal_id}/roles"),
            ("POST", "/identity/people/{principal_id}/disable"),
            ("POST", "/identity/people/{principal_id}/enable"),
            ("POST", "/identity/people/{principal_id}/password"),
            ("POST", "/identity/people/{principal_id}/erasure"),
            ("POST", "/identity/invitations"),
            ("POST", "/identity/invitations/{invitation_id}/password"),
            ("POST", "/identity/invitations/{invitation_id}/link"),
            ("POST", "/identity/invitations/{invitation_id}/mail"),
            ("DELETE", "/identity/invitations/{invitation_id}"),
            ("POST", "/identity/service-accounts"),
            ("POST", "/identity/service-accounts/{principal_id}/disable"),
            # What people wrote
            ("GET", "/ratings/examples"),
            # Secrets and keys
            ("POST", "/application-keys"),
            ("POST", "/application-keys/{key_id}/revoke"),
            ("POST", "/connections"),
            ("PUT", "/connections/{name}"),
            ("PUT", "/connections/{name}/access"),
            ("DELETE", "/connections/{name}"),
            ("PUT", "/my-connections/{name}"),
            ("DELETE", "/my-connections/{name}"),
            ("POST", "/inference-providers"),
            ("DELETE", "/inference-providers/{name}"),
            ("PUT", "/mail/server"),
            ("DELETE", "/mail/server"),
            ("PUT", "/mail/sender"),
            ("PUT", "/identity/providers/{kind}"),
            ("PUT", "/identity/providers/{kind}/state"),
            ("DELETE", "/identity/providers/{kind}"),
            ("PUT", "/identity/providers/{kind}/joining"),
            ("POST", "/identity/join-requests/decide"),
            # Computers and devices
            ("POST", "/nodes/enrolment-tokens"),
            ("POST", "/nodes/enrolment-tokens/{token_id}/revoke"),
            ("POST", "/nodes/{node_key}/revoke"),
            ("PUT", "/nodes/{node_key}/answers"),
            ("POST", "/api/wireguard/users"),
            ("DELETE", "/api/wireguard/users/{peer_id}"),
            # Reading other people's conversations
            ("POST", "/conversation-access"),
        ]
    )
    # PUT /settings/{key} needs one for its own setting only (below).


def test_an_old_sign_in_has_to_be_confirmed(coordinator):
    client, infra = coordinator
    invite(infra, "ada", "admin")
    invite(infra, "aud", "auditor")
    body = {"name": "reports"}
    accounts = "/identity/service-accounts"

    for old in (
        minutes_ago(16),
        minutes_ago(600),
        bearer(token("ada", auth_time=None)),
    ):
        r = client.post(accounts, headers=old, json=body)
        assert r.status_code == 401, r.text
        assert r.headers["www-authenticate"] == CHALLENGE
        assert "a sign-in of the last 15 minutes" in r.json()["detail"]
    for wrong in (True, "now", [1]):
        old = bearer(token("ada", auth_time=wrong))
        assert client.post(accounts, headers=old, json=body).status_code == 401
    # Nothing has changed, and looking needs no confirmation.
    r = client.get(accounts, headers=minutes_ago(600))
    assert r.status_code == 200 and "reports" not in r.text

    # A token that is not good says so as before: no challenge of this kind.
    bad = bearer(token("ada", key=signed_in._OTHER))
    r = client.post(accounts, headers=bad, json=body)
    assert (r.status_code, r.headers["www-authenticate"]) == (401, "Bearer")
    # Signing in again would not help somebody without the role.
    r = client.post(accounts, headers=minutes_ago(600, "aud"), json=body)
    assert r.status_code == 403

    r = client.post(accounts, headers=minutes_ago(14), json=body)
    assert r.status_code == 201, r.text
    # The computer's own key is for recovery and for programs.
    key = {"X-API-Key": signed_in.KEY}
    r = client.post(accounts, headers=key, json={"name": "backups"})
    assert r.status_code == 201, r.text


def test_the_time_is_a_setting_and_guards_itself(coordinator):
    client, infra = coordinator
    invite(infra, "ada", "admin")
    longer = {"value": 60}
    r = client.put(SETTING, headers=minutes_ago(20), json=longer)
    assert (r.status_code, r.headers["www-authenticate"]) == (401, CHALLENGE)
    # The other settings don't need it.
    other = "/settings/retention.usage_days"
    r = client.put(other, headers=minutes_ago(20), json={"value": 90})
    assert r.status_code == 200, r.text
    # For ever is not a time.
    for value in (0, 4, 481):
        r = client.put(SETTING, headers=minutes_ago(1), json={"value": value})
        assert r.status_code == 422
    assert client.put(SETTING, headers=minutes_ago(1), json=longer).status_code == 200
    make = {"name": "reports"}
    r = client.post("/identity/service-accounts", headers=minutes_ago(20), json=make)
    assert r.status_code == 201, r.text
    r = client.post("/identity/service-accounts", headers=minutes_ago(61), json=make)
    assert r.status_code == 401 and 'max_age="3600"' in r.headers["www-authenticate"]


def test_without_the_setting_nothing_is_done(coordinator, monkeypatch):
    # The database can't say how long: nobody goes on by a guess.
    client, infra = coordinator
    invite(infra, "ada", "admin")

    async def away(*_):
        raise OSError("10.9.8.7")

    monkeypatch.setattr(access.settings, "value", away)
    body = {"name": "reports"}
    r = client.post("/identity/service-accounts", headers=minutes_ago(1), json=body)
    assert r.status_code == 503 and "10.9.8.7" not in r.text


@pytest.mark.parametrize(
    "path, user",
    [
        ("/ui/keys/application-keys", ui.MIA),
        ("/admin/api/coordinator/identity/service-accounts", ADA),
    ],
)
def test_the_page_learns_that_it_is_about_a_recent_sign_in(path, user):
    words = {"detail": "Confirm that it's you"}
    out, _ = ui.run(
        *(
            ui.step(
                "POST", path, "{}", user=user,
                answer=(401, words, ("WWW-Authenticate", challenge)),
            )
            for challenge in (CHALLENGE, "Bearer")
        )
    )  # fmt: skip
    recent, over = out
    assert (recent[0], recent[1]["www-authenticate"]) == (401, CHALLENGE)
    assert json.loads(recent[2]) == words
    assert over[0] == 401
    assert "insufficient" not in over[1].get("www-authenticate", "")
