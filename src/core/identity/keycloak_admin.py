"""The only code that calls Keycloak's Admin API (#261, ADR-034 decisions 1, 11, 12).

It makes the Coordinator's Keycloak look the way NETTRADES needs it, and is
idempotent: each step reads the current state, changes only what differs,
and reports what it changed. A second run reports no changes.

What it sets up:
  - realm `nettrades` (the `master` realm stays for administration only):
    no self-registration, brute-force protection, a password policy, TOTP
    available, access tokens of 5 minutes, refresh tokens that rotate
    (one use each), sign-in and admin events kept;
  - client `nettrades-api`: no sign-in flows; it exists so tokens can name
    it as their audience;
  - client `nettrades-ui`: confidential, authorisation code with PKCE
    (S256), exact redirect URIs;
  - client `nettrades-launcher`: public, PKCE (S256), loopback redirects
    (RFC 8252). It may ask to stay signed in (offline_access);
  - client `nettrades-mcp`: public, PKCE (S256), loopback redirects, for the AI
    programs on people's own computers that connect to the MCP server
    (routes/mcp.py). Its tokens name that server as their audience and nothing
    else, so that no other route takes them;
  - client `nettrades-grafana`: public, PKCE (S256), exact redirect URIs. Its
    tokens carry no name and no address, and open one route only, which says
    what the person is in Grafana (routes/applications.py);
  - client `nettrades-people`: no sign-in flows; with its own secret the
    Coordinator makes accounts for the people it invites, and closes them
    (identity/accounts.py). Its one right is `manage-users` of this realm: it
    can't read or change clients, the realm's settings or identity providers,
    and can't give anybody rights in Keycloak;
  - client `nettrades-providers`: the same kind of client, for the
    organisation's own sign-in (identity/providers.py). Its one right is
    `manage-identity-providers`;
  - an audience mapper on the sign-in clients: access tokens of the web
    interface and the Launcher carry aud=nettrades-api, and say through which
    provider of the organisation the person came in (identity/leavers.py);
  - anonymous Dynamic Client Registration refused (no trusted hosts);
  - a flow of our own for "Forgot password?" (RESET_FLOW). It is off until there
    is a mail server (set_mail, #624).
No SPIs, custom providers or Keycloak authorisation services.

Administrators of the master realm (bootstrap and break-glass) are managed
with ensure-admin and delete-user, for scripts/init-keycloak.sh.

Command line (credentials from the environment, never arguments, so they
are not in any process list):

  KC_ADMIN_USER=... KC_ADMIN_PASSWORD=... python -m identity.keycloak_admin \\
      --base-url http://keycloak:8080 configure \\
      --ui-redirect https://coordinator.example/auth/callback \\
      --web-origin https://coordinator.example \\
      --grafana https://grafana.coordinator.example
  ... ensure-admin --username nettrades-break-glass   (password: KC_NEW_ADMIN_PASSWORD)
  ... delete-user --username <temporary admin>
  ... client-secret nettrades-ui      prints the secret: capture it, don't show it
  ... mail < settings.json           the mail server, or {} for none
  ... check                          exit 0 if the administrator can sign in

Every other output line is a change or "no changes"; no secret is printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Callable, Optional
from urllib.parse import quote

import httpx

REALM = "nettrades"
API_CLIENT = "nettrades-api"
UI_CLIENT = "nettrades-ui"
LAUNCHER_CLIENT = "nettrades-launcher"
MCP_CLIENT = "nettrades-mcp"
MCP_AUDIENCE = "nettrades-mcp"
GRAFANA_CLIENT = "nettrades-grafana"
GRAFANA_AUDIENCE = "nettrades-grafana"
# On the server itself, as the port in docker-compose.yaml.
GRAFANA_HERE = "http://localhost:3001"
PEOPLE_CLIENT = "nettrades-people"
PEOPLE_RIGHT = "manage-users"
PROVIDERS_CLIENT = "nettrades-providers"
PROVIDERS_RIGHT = "manage-identity-providers"
AUDIENCE_MAPPER = "nettrades-api-audience"
LAUNCHER_REDIRECTS = ["http://127.0.0.1/callback", "http://[::1]/callback"]
# The paths that MCP clients use, on any port of the person's own computer.
MCP_REDIRECTS = [
    f"http://{host}/{path}"
    for host in ("127.0.0.1", "localhost")
    for path in ("", "callback", "oauth/callback")
]

# The credentials that people have beside their password.
SECOND_FACTORS = (
    "otp",
    "webauthn",
    "webauthn-passwordless",
    "recovery-authn-codes",
)

PASSWORD_POLICY = (
    "length(12) and maxLength(128) and notUsername and notEmail and passwordHistory(5)"
)

# Realm settings NETTRADES decides. Everything else keeps Keycloak's default.
REALM_SETTINGS: dict[str, Any] = {
    "enabled": True,
    "sslRequired": "external",
    # deploy/docker/keycloak/themes: a new password signs out other devices.
    "loginTheme": "nettrades",
    # The words of an invitation.
    "emailTheme": "nettrades",
    "registrationAllowed": False,
    "registrationEmailAsUsername": False,
    "rememberMe": False,
    "loginWithEmailAllowed": True,
    "duplicateEmailsAllowed": False,
    "editUsernameAllowed": False,
    "bruteForceProtected": True,
    "permanentLockout": False,
    "failureFactor": 5,
    "waitIncrementSeconds": 60,
    "maxFailureWaitSeconds": 900,
    "maxDeltaTimeSeconds": 43200,
    "quickLoginCheckMilliSeconds": 1000,
    "minimumQuickLoginWaitSeconds": 60,
    "passwordPolicy": PASSWORD_POLICY,
    "otpPolicyType": "totp",
    "otpPolicyAlgorithm": "HmacSHA1",
    "otpPolicyDigits": 6,
    "otpPolicyPeriod": 30,
    # The code before the one that the authenticator shows now counts as well:
    # somebody reads it, types it, and it has just changed. So does the next one,
    # for a telephone whose clock is fast. RFC 6238 advises one step at most.
    "otpPolicyLookAheadWindow": 1,
    "accessTokenLifespan": 300,
    "revokeRefreshToken": True,
    "refreshTokenMaxReuse": 0,
    "ssoSessionIdleTimeout": 1800,
    "ssoSessionMaxLifespan": 36000,
    # A program on a person's own computer, the Launcher, stays signed in
    # between two starts (offline_access): until two weeks without use, and 90
    # days in any case. Closing an account ends it at once.
    "offlineSessionIdleTimeout": 14 * 24 * 3600,
    "offlineSessionMaxLifespanEnabled": True,
    "offlineSessionMaxLifespan": 90 * 24 * 3600,
    "eventsEnabled": True,
    "eventsExpiration": 30 * 24 * 3600,
    "adminEventsEnabled": True,
    # Details would copy request bodies (which can hold credentials) into
    # the event store.
    "adminEventsDetailsEnabled": False,
}

# "Forgot password?" (#624). Whoever opens the link in the mail has shown that
# they can read the mailbox, and no more than that. So:
#   - whoever has a second factor enters its code as well. Somebody who has lost
#     it asks an administrator;
#   - only an account with PASSWORD_MARK gets a new password. Somebody who signs
#     in with the account of their organisation has none here, and a link must
#     not give them one. The Coordinator sets the mark where it gives a password,
#     and only administrators can see or change it. Without it the answer is no.
# That answer comes after the mail, so that the sign-in page tells nobody who
# has an account.
RESET_FLOW = "nettrades reset password"
STANDARD_RESET_FLOW = "reset credentials"
PASSWORD_MARK = "nettrades_password"
# The level in the flow, what, whether it has to be, and its settings. What is
# CONDITIONAL is a part of the flow with a name of its own; the steps of level 1
# after it belong to it, and its first step says whether the others count.
_RESET_STEPS: list[tuple[int, str, str, dict]] = [
    (0, "reset-credentials-choose-user", "REQUIRED", {}),
    (0, "reset-credential-email", "REQUIRED", {}),
    (0, "nettrades second factor", "CONDITIONAL", {}),
    (1, "conditional-user-configured", "REQUIRED", {}),
    (1, "auth-otp-form", "REQUIRED", {}),
    (0, "nettrades no password here", "CONDITIONAL", {}),
    (
        1,
        "conditional-user-attribute",
        "REQUIRED",
        {
            "attribute_name": PASSWORD_MARK,
            "attribute_expected_value": "yes",
            "not": "true",
        },
    ),
    (
        1,
        "deny-access-authenticator",
        "REQUIRED",
        {
            "denyErrorMessage": "This account has no password of its own here."
            " Sign in with the account of your organisation, or ask your"
            " administrator."
        },
    ),
    (0, "reset-password", "REQUIRED", {}),
]
# How Keycloak calls the two ways of encrypting, for the names of mail.py. With
# "starttls" it sends nothing to a server that doesn't offer it.
_MAIL_SECURITY = {
    "starttls": {"starttls": "true", "ssl": "false"},
    "tls": {"starttls": "false", "ssl": "true"},
}

_CLIENT_COMMON: dict[str, Any] = {
    "protocol": "openid-connect",
    "enabled": True,
    "implicitFlowEnabled": False,
    "directAccessGrantsEnabled": False,
    "serviceAccountsEnabled": False,
    "frontchannelLogout": True,
    "fullScopeAllowed": False,
}

_PROVIDERS = f"/realms/{REALM}/identity-provider"
_DCR_POLICY = "org.keycloak.services.clientregistration.policy.ClientRegistrationPolicy"


class KeycloakError(Exception):
    """A call to Keycloak failed. The message never contains a credential."""


def _program(client_id: str, what_for: str) -> dict:
    """A client of the Coordinator itself, for Keycloak's Admin API."""
    return {
        **_CLIENT_COMMON,
        "clientId": client_id,
        "name": f"NETTRADES Coordinator, {what_for}",
        "publicClient": False,
        "clientAuthenticatorType": "client-secret",
        "standardFlowEnabled": False,
        "serviceAccountsEnabled": True,
        "redirectUris": [],
        "webOrigins": [],
        # Keycloak's Admin API takes only tokens with kc-admin-api.
        # Keycloak adds service_account by itself.
        "defaultClientScopes": ["basic", "kc-admin-api", "roles", "service_account"],
        "optionalClientScopes": [],
    }


def _web_chat(ui_redirects: list[str]) -> str:
    """The chat of the web interface, from the address where a sign-in ends."""
    end = "/auth/callback"
    found = [u for u in sorted(ui_redirects) if u.endswith(end)]
    return found[0].removesuffix(end) + "/chat" if found else ""


def desired_clients(
    ui_redirects: list[str], web_origins: list[str], grafana: list[str]
) -> dict[str, dict]:
    """The clients as NETTRADES wants them, by clientId."""
    pkce = {"pkce.code.challenge.method": "S256"}
    return {
        API_CLIENT: {
            **_CLIENT_COMMON,
            "clientId": API_CLIENT,
            "name": "NETTRADES Coordinator API",
            "publicClient": False,
            "bearerOnly": False,
            "standardFlowEnabled": False,
            "redirectUris": [],
            "webOrigins": [],
        },
        UI_CLIENT: {
            **_CLIENT_COMMON,
            "clientId": UI_CLIENT,
            "name": "NETTRADES web interface",
            "publicClient": False,
            "clientAuthenticatorType": "client-secret",
            "standardFlowEnabled": True,
            "redirectUris": sorted(ui_redirects),
            "webOrigins": sorted(web_origins),
            # Where a page of Keycloak leads when it has nothing left to ask.
            "baseUrl": _web_chat(ui_redirects),
            "attributes": {
                **pkce,
                # Where Keycloak sends people after signing out.
                "post.logout.redirect.uris": "##".join(
                    u.removesuffix("/callback") + "/signed-out"
                    for u in sorted(ui_redirects)
                ),
            },
        },
        LAUNCHER_CLIENT: {
            **_CLIENT_COMMON,
            "clientId": LAUNCHER_CLIENT,
            "name": "NETTRADES Launcher",
            "publicClient": True,
            "standardFlowEnabled": True,
            "redirectUris": sorted(LAUNCHER_REDIRECTS),
            "webOrigins": [],
            "attributes": dict(pkce),
        },
        MCP_CLIENT: {
            **_CLIENT_COMMON,
            "clientId": MCP_CLIENT,
            "name": "AI programs that you connect to NETTRADES",
            "publicClient": True,
            "standardFlowEnabled": True,
            # A person sees which program asks, and agrees.
            "consentRequired": True,
            "redirectUris": sorted(MCP_REDIRECTS),
            "webOrigins": [],
            "attributes": dict(pkce),
        },
        GRAFANA_CLIENT: {
            **_CLIENT_COMMON,
            "clientId": GRAFANA_CLIENT,
            "name": "Grafana, the measurements of NETTRADES",
            # A code counts only with the verifier that Grafana keeps, and
            # only at these addresses, so there is no secret to look after.
            "publicClient": True,
            "standardFlowEnabled": True,
            "redirectUris": sorted(f"{g}/login/generic_oauth" for g in grafana),
            "webOrigins": [],
            # Without a name and an address: Grafana doesn't need them.
            "defaultClientScopes": ["basic"],
            "optionalClientScopes": [],
            "attributes": {
                **pkce,
                "post.logout.redirect.uris": "##".join(
                    f"{g}/login" for g in sorted(grafana)
                ),
            },
        },
        PEOPLE_CLIENT: _program(PEOPLE_CLIENT, "accounts of people"),
        PROVIDERS_CLIENT: _program(PROVIDERS_CLIENT, "the organisation's own sign-in"),
    }


AUDIENCE_MAPPER_SPEC = {
    "name": AUDIENCE_MAPPER,
    "protocol": "openid-connect",
    "protocolMapper": "oidc-audience-mapper",
    "config": {
        "included.client.audience": API_CLIENT,
        "access.token.claim": "true",
        "id.token.claim": "false",
        "introspection.token.claim": "true",
    },
}


# Through which provider somebody signed in, for identity/leavers.py. Keycloak
# notes it with the session; the token has nothing when it was none.
PROVIDER_MAPPER_SPEC = {
    "name": "nettrades-identity-provider",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-usersessionmodel-note-mapper",
    "config": {
        "user.session.note": "identity_provider",
        "claim.name": "identity_provider",
        "jsonType.label": "String",
        "access.token.claim": "true",
        "id.token.claim": "false",
        "introspection.token.claim": "true",
    },
}


def _own_audience(audience: str) -> dict:
    """Tokens that name this audience and nothing else."""
    return {
        "name": f"{audience}-audience",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-audience-mapper",
        "config": {
            "included.custom.audience": audience,
            "access.token.claim": "true",
            "id.token.claim": "false",
            "introspection.token.claim": "true",
        },
    }


def _differs(want: Any, have: Any) -> bool:
    """True when have does not contain want. Lists compare as sets (a
    missing list counts as empty), and Keycloak's string forms of booleans
    and numbers count as equal."""
    if isinstance(want, dict):
        if not isinstance(have, dict):
            return True
        return any(_differs(v, have.get(k)) for k, v in want.items())
    if isinstance(want, list):
        if have is None:
            have = []  # Keycloak leaves empty lists out of what it returns
        return not isinstance(have, list) or sorted(map(str, want)) != sorted(
            map(str, have)
        )
    if isinstance(want, bool) or isinstance(have, bool):
        return str(want).lower() != str(have).lower()
    return str(want) != str(have)


class KeycloakAdmin:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        client_id: str = "",
        transport: Optional[httpx.BaseTransport] = None,
        log: Callable[[str], None] = print,
        timeout: float = 15.0,
        start_wait: float = 120.0,
    ):
        """Signs in as an administrator of the master realm; with client_id, as
        that client of the nettrades realm, whose secret is the password."""
        if not (username or client_id) or not password:
            raise KeycloakError("administrator credentials are required")
        self.base = base_url.rstrip("/")
        if client_id:
            self._realm = REALM
            self._credentials = {
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": password,
            }
        else:
            self._realm = "master"
            self._credentials = {
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": username,
                "password": password,
            }
        self._http = httpx.Client(
            base_url=self.base,
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
        )
        self._token: Optional[str] = None
        # How long the first sign-in waits for a Keycloak that is still
        # starting (502, 503, 504, or no connection yet).
        self.start_wait = start_wait
        self.log = log
        self.changes: list[str] = []

    # -- HTTP ---------------------------------------------------------------
    def close(self) -> None:
        self._http.close()

    def _login(self) -> None:
        # Keycloak's readiness check can report UP a moment before the token
        # endpoint answers; meanwhile it returns 503. Wait for it, for at
        # most start_wait seconds. Any other answer, a refusal included, is
        # final at once.
        deadline = time.monotonic() + self.start_wait
        while True:
            try:
                r = self._http.post(
                    f"/realms/{self._realm}/protocol/openid-connect/token",
                    data=self._credentials,
                )
            except (httpx.ConnectError, httpx.RemoteProtocolError) as e:
                if time.monotonic() >= deadline:
                    raise KeycloakError(
                        f"Keycloak unreachable ({type(e).__name__})"
                    ) from None
            except httpx.HTTPError as e:
                raise KeycloakError(
                    f"Keycloak unreachable ({type(e).__name__})"
                ) from None
            else:
                if r.status_code not in (502, 503, 504):
                    break
                if time.monotonic() >= deadline:
                    raise KeycloakError(
                        f"Keycloak is still starting ({r.status_code}) after"
                        f" {int(self.start_wait)}s"
                    )
            time.sleep(2)
        if r.status_code != 200:
            raise KeycloakError(f"administrator sign-in refused ({r.status_code})")
        self._token = r.json()["access_token"]

    def _call(
        self, method: str, path: str, *, ok=(200, 201, 204), **kw
    ) -> httpx.Response:
        if self._token is None:
            self._login()
        for attempt in (1, 2):
            try:
                r = self._http.request(
                    method,
                    "/admin" + path,
                    headers={"Authorization": f"Bearer {self._token}"},
                    **kw,
                )
            except httpx.HTTPError as e:
                raise KeycloakError(
                    f"Keycloak unreachable ({type(e).__name__})"
                ) from None
            if r.status_code == 401 and attempt == 1:
                self._login()  # the 5-minute admin token ran out
                continue
            break
        if r.status_code not in ok:
            raise KeycloakError(f"{method} {path} answered {r.status_code}")
        return r

    def _changed(self, what: str) -> None:
        self.changes.append(what)
        self.log(f"[keycloak] {what}")

    # -- realm --------------------------------------------------------------
    def ensure_realm(self) -> None:
        r = self._call("GET", f"/realms/{REALM}", ok=(200, 404))
        if r.status_code == 404:
            first = {"realm": REALM, "resetPasswordAllowed": False, **REALM_SETTINGS}
            self._call("POST", "/realms", json=first)
            self._changed(f"created realm {REALM}")
            return
        have = r.json()
        diff = {k: v for k, v in REALM_SETTINGS.items() if _differs(v, have.get(k))}
        if diff:
            self._call("PUT", f"/realms/{REALM}", json={**have, **diff})
            self._changed(f"realm {REALM}: set {', '.join(sorted(diff))}")

    def _realm_now(self) -> dict:
        return self._call("GET", f"/realms/{REALM}").json()

    def _set_realm(self, **new: Any) -> None:
        """In what Keycloak returns, stars stand for the password of the mail
        server. Given back, they mean that it stays."""
        realm = {**self._realm_now(), **new}
        self._call("PUT", f"/realms/{REALM}", json=realm)

    # -- "Forgot password?" --------------------------------------------------
    def ensure_password_mark(self) -> None:
        """Keycloak keeps only the attributes that the realm declares."""
        path = f"/realms/{REALM}/users/profile"
        profile = self._call("GET", path).json()
        want = {
            "name": PASSWORD_MARK,
            "displayName": "Has a password of its own",
            "permissions": {"view": ["admin"], "edit": ["admin"]},
            "multivalued": False,
        }
        rest = [a for a in profile["attributes"] if a["name"] != PASSWORD_MARK]
        have = [a for a in profile["attributes"] if a["name"] == PASSWORD_MARK]
        if have and not _differs(want, have[0]):
            return
        profile["attributes"] = [*rest, want]
        self._call("PUT", path, json=profile)
        self._changed("the mark of accounts that can use it: administrators only")
        if not have:
            self._mark_everybody()

    def _mark_everybody(self) -> None:
        """Once, in an installation from before the mark: whoever has a password
        gets it. Somebody whom it misses asks an administrator, as before."""
        first = 0
        while page := self._call(
            "GET", f"/realms/{REALM}/users", params={"first": first, "max": 100}
        ).json():
            for user in page:
                if self.person_can_enter_here(user):
                    self._mark_password(user["id"])
            first += len(page)

    def _reset_flow(self) -> list[tuple[int, str, str, dict]]:
        """The flow as it is, in the form of _RESET_STEPS. []: there is none."""
        base = f"/realms/{REALM}/authentication"
        flows = self._call("GET", f"{base}/flows").json()
        if not any(f["alias"] == RESET_FLOW for f in flows):
            return []
        found = []
        path = f"{base}/flows/{quote(RESET_FLOW)}/executions"
        for step in self._call("GET", path).json():
            what = step.get("providerId") or step["displayName"]
            config = {}
            if step.get("authenticationConfig"):
                at = f"{base}/config/{quote(step['authenticationConfig'])}"
                config = self._call("GET", at).json()["config"]
            found.append((step["level"], what, step["requirement"], config))
        return found

    def ensure_reset_flow(self) -> None:
        """Nobody can use "Forgot password?" while the flow is being built."""
        realm = self._realm_now()
        right = self._reset_flow() == _RESET_STEPS
        if right and realm.get("resetCredentialsFlow") == RESET_FLOW:
            return
        base = f"/realms/{REALM}/authentication"
        if not right:
            self._set_realm(
                resetPasswordAllowed=False, resetCredentialsFlow=STANDARD_RESET_FLOW
            )
            for flow in self._call("GET", f"{base}/flows").json():
                if flow["alias"] == RESET_FLOW:
                    self._call("DELETE", f"{base}/flows/{quote(flow['id'])}")
            self._build_reset_flow(base)
        self._set_realm(
            resetCredentialsFlow=RESET_FLOW,
            resetPasswordAllowed=realm.get("resetPasswordAllowed", False),
        )
        self._changed('"Forgot password?": set up')

    def _build_reset_flow(self, base: str) -> None:
        top = f"{base}/flows/{quote(RESET_FLOW)}/executions"
        self._call(
            "POST",
            f"{base}/flows",
            json={
                "alias": RESET_FLOW,
                "description": "NETTRADES: a new password by e-mail",
                "providerId": "basic-flow",
                "topLevel": True,
                "builtIn": False,
            },
        )
        part = top
        for level, what, requirement, config in _RESET_STEPS:
            if level == 0:
                part = top
            if requirement == "CONDITIONAL":
                sub = {"alias": what, "type": "basic-flow", "provider": ""}
                self._call("POST", f"{part}/flow", json=sub)
                part = f"{base}/flows/{quote(what)}/executions"
            else:
                self._call("POST", f"{part}/execution", json={"provider": what})
            # Keycloak adds it at the end, and not yet as it has to be.
            step = self._call("GET", top).json()[-1]
            step["requirement"] = requirement
            self._call("PUT", top, json=step, ok=(200, 202, 204))
            if config:
                about = {"alias": f"nettrades {what}", "config": config}
                self._call("POST", f"{base}/executions/{step['id']}/config", json=about)

    def set_mail(self, spec: dict) -> None:
        """The mail server of the realm, and with it "Forgot password?". An
        empty spec: Keycloak sends nothing, and forgets the password."""
        if not spec:
            self._set_realm(resetPasswordAllowed=False, smtpServer={})
            self._changed("sends no mails")
            return
        server = {
            "host": spec["host"],
            "port": str(spec["port"]),
            "from": spec["sender"],
            "fromDisplayName": spec["sender_name"],
            "auth": "true" if spec["username"] else "false",
            **_MAIL_SECURITY[spec["security"]],
        }
        if spec["username"]:
            server |= {"user": spec["username"], "password": spec["password"]}
        # First what makes it safe, then the switch.
        self.ensure_password_mark()
        self.ensure_reset_flow()
        self._set_realm(resetPasswordAllowed=True, smtpServer=server)
        self._changed("sends mails with the organisation's mail server")

    # -- clients ------------------------------------------------------------
    def _client(self, client_id: str) -> Optional[dict]:
        r = self._call(
            "GET", f"/realms/{REALM}/clients", params={"clientId": client_id}
        )
        found = [c for c in r.json() if c.get("clientId") == client_id]
        return found[0] if found else None

    def ensure_client(self, spec: dict) -> dict:
        cid = spec["clientId"]
        have = self._client(cid)
        if have is None:
            self._call("POST", f"/realms/{REALM}/clients", json=spec)
            self._changed(f"created client {cid}")
            return self._client(cid)
        if _differs(spec, have):
            merged = {
                **have,
                **spec,
                "attributes": {
                    **have.get("attributes", {}),
                    **spec.get("attributes", {}),
                },
            }
            self._call("PUT", f"/realms/{REALM}/clients/{have['id']}", json=merged)
            self._changed(f"client {cid}: updated")
        return have

    def ensure_mapper(self, client: dict, want: dict) -> None:
        path = f"/realms/{REALM}/clients/{client['id']}/protocol-mappers/models"
        mappers = self._call("GET", path).json()
        have = next((m for m in mappers if m.get("name") == want["name"]), None)
        if have is None:
            self._call("POST", path, json=want)
            self._changed(f"client {client['clientId']}: added {want['name']}")
        elif _differs(want, have):
            self._call("PUT", f"{path}/{have['id']}", json={**have, **want})
            self._changed(f"client {client['clientId']}: updated {want['name']}")

    def client_secret(self, client_id: str) -> str:
        c = self._client(client_id)
        if c is None:
            raise KeycloakError(f"no client {client_id}")
        return self._call(
            "GET", f"/realms/{REALM}/clients/{c['id']}/client-secret"
        ).json()["value"]

    def ensure_right(self, client: dict, right_: str) -> None:
        """The client has this right in this realm, and no other. It is on its service account, and in its scope so that its
        tokens carry it."""
        manager = self._client("realm-management")
        realm = f"/realms/{REALM}"
        account = self._call(
            "GET", f"{realm}/clients/{client['id']}/service-account-user"
        ).json()
        for path in (
            f"{realm}/users/{account['id']}/role-mappings/clients/{manager['id']}",
            f"{realm}/clients/{client['id']}/scope-mappings/clients/{manager['id']}",
        ):
            have = self._call("GET", path).json()
            extra = [x for x in have if x["name"] != right_]
            if extra:
                self._call("DELETE", path, json=extra)
                self._changed(f"client {client['clientId']}: only {right_}")
            if len(extra) == len(have):
                right = self._call(
                    "GET", f"{realm}/clients/{manager['id']}/roles/{right_}"
                ).json()
                self._call("POST", path, json=[right])
                self._changed(f"client {client['clientId']}: given {right_}")

    # -- Dynamic Client Registration -----------------------------------------
    def refuse_anonymous_registration(self) -> None:
        """Anonymous registration is allowed only from trusted hosts; trust
        none. Missing policies are added, so it is refused either way."""
        realm_id = self._call("GET", f"/realms/{REALM}").json()["id"]
        comps = self._call(
            "GET",
            f"/realms/{REALM}/components",
            params={"type": _DCR_POLICY, "parent": realm_id},
        ).json()
        want = {
            "trusted-hosts": [],
            "host-sending-registration-request-must-match": ["true"],
            "client-uris-must-match": ["true"],
        }
        hosts = [
            c
            for c in comps
            if c.get("providerId") == "trusted-hosts"
            and c.get("subType") == "anonymous"
        ]
        if not hosts:
            self._call(
                "POST",
                f"/realms/{REALM}/components",
                json={
                    "name": "Trusted Hosts",
                    "providerId": "trusted-hosts",
                    "providerType": _DCR_POLICY,
                    "parentId": realm_id,
                    "subType": "anonymous",
                    "config": want,
                },
            )
            self._changed("anonymous client registration: trusted hosts none")
            return
        for c in hosts:
            if _differs(want, c.get("config", {})):
                self._call(
                    "PUT",
                    f"/realms/{REALM}/components/{c['id']}",
                    json={**c, "config": {**c.get("config", {}), **want}},
                )
                self._changed("anonymous client registration: trusted hosts none")

    # -- the whole configuration -------------------------------------------
    def configure(
        self,
        ui_redirects: list[str],
        web_origins: list[str],
        grafana: Optional[list[str]] = None,
    ) -> list[str]:
        grafana = sorted({GRAFANA_HERE, *(g.rstrip("/") for g in grafana or [])})
        for url in [*ui_redirects, *grafana]:
            if "*" in url or not url.startswith(
                ("https://", "http://127.0.0.1", "http://localhost")
            ):
                raise KeycloakError("redirect URIs must be exact https URLs")
        self.ensure_realm()
        clients = desired_clients(ui_redirects, web_origins, grafana)
        made = {cid: self.ensure_client(spec) for cid, spec in clients.items()}
        audiences = {
            UI_CLIENT: AUDIENCE_MAPPER_SPEC,
            LAUNCHER_CLIENT: AUDIENCE_MAPPER_SPEC,
            MCP_CLIENT: _own_audience(MCP_AUDIENCE),
            GRAFANA_CLIENT: _own_audience(GRAFANA_AUDIENCE),
        }
        for cid, audience in audiences.items():
            self.ensure_mapper(made[cid], audience)
            self.ensure_mapper(made[cid], PROVIDER_MAPPER_SPEC)
        self.ensure_right(made[PEOPLE_CLIENT], PEOPLE_RIGHT)
        self.ensure_right(made[PROVIDERS_CLIENT], PROVIDERS_RIGHT)
        self.refuse_anonymous_registration()
        self.ensure_password_mark()
        self.ensure_reset_flow()
        if not self.changes:
            self.log("[keycloak] no changes")
        return list(self.changes)

    # -- master realm administrators -----------------------------------------
    def _master_user(self, username: str) -> Optional[dict]:
        r = self._call(
            "GET",
            "/realms/master/users",
            params={"username": username, "exact": "true"},
        )
        found = [u for u in r.json() if u.get("username") == username.lower()]
        return found[0] if found else None

    def ensure_admin(
        self, username: str, password: str, *, reset: bool = False
    ) -> None:
        """A permanent administrator of the master realm with the admin role.
        An existing one keeps its password unless reset is set."""
        u = self._master_user(username)
        if u is None:
            self._call(
                "POST",
                "/realms/master/users",
                json={
                    "username": username,
                    "enabled": True,
                    "credentials": [
                        {"type": "password", "value": password, "temporary": False}
                    ],
                },
            )
            u = self._master_user(username)
            self._changed(f"created administrator {username}")
        elif reset:
            self._call(
                "PUT",
                f"/realms/master/users/{u['id']}/reset-password",
                json={"type": "password", "value": password, "temporary": False},
            )
            self._changed(f"administrator {username}: password replaced")
        roles = self._call(
            "GET", f"/realms/master/users/{u['id']}/role-mappings/realm"
        ).json()
        if not any(r.get("name") == "admin" for r in roles):
            admin_role = self._call("GET", "/realms/master/roles/admin").json()
            self._call(
                "POST",
                f"/realms/master/users/{u['id']}/role-mappings/realm",
                json=[admin_role],
            )
            self._changed(f"administrator {username}: given the admin role")

    def delete_user(self, username: str) -> None:
        u = self._master_user(username)
        if u is not None:
            self._call("DELETE", f"/realms/master/users/{quote(u['id'])}")
            self._changed(f"deleted user {username} from the master realm")

    # -- people of the nettrades realm ----------------------------------------
    def person_by_email(self, email: str) -> Optional[dict]:
        """The account with this address, or None."""
        r = self._call(
            "GET", f"/realms/{REALM}/users", params={"email": email, "exact": "true"}
        )
        return next((u for u in r.json() if u.get("email", "").lower() == email), None)

    def person_has_password(self, user: dict) -> bool:
        """Whether the account is Keycloak's own. One that comes from a
        directory, or signs in through another provider, has its password
        there."""
        if user.get("federationLink"):
            return False
        path = f"/realms/{REALM}/users/{quote(user['id'])}/federated-identity"
        return not self._call("GET", path).json()

    def person_can_enter_here(self, user: dict) -> bool:
        """Whether the account has a password of its own, also when it can come
        in through another provider too."""
        path = f"/realms/{REALM}/users/{quote(user['id'])}/credentials"
        return any(c.get("type") == "password" for c in self._call("GET", path).json())

    def person(self, user_id: str) -> Optional[dict]:
        r = self._call("GET", f"/realms/{REALM}/users/{quote(user_id)}", ok=(200, 404))
        return r.json() if r.status_code == 200 else None

    def ensure_person(self, email: str, password: str) -> bool:
        """An account for this e-mail address. A new one gets a password that
        has to be changed at the first sign-in, and counts as verified: who
        makes it vouches for the address. One that is there stays as it is, but
        for the mark that it has a password, if it has one.
        Returns whether it is new."""
        email = email.strip().lower()
        if there := self.person_by_email(email):
            if self.person_can_enter_here(there):
                self._mark_password(there["id"])
            return False
        self._call(
            "POST",
            f"/realms/{REALM}/users",
            json={
                "username": email,
                "email": email,
                "emailVerified": True,
                "enabled": True,
                "requiredActions": ["UPDATE_PASSWORD"],
                "attributes": {PASSWORD_MARK: ["yes"]},
                "credentials": [
                    {"type": "password", "value": password, "temporary": True}
                ],
            },
        )
        self._changed("created the account of a person")
        return True

    def _mark_password(self, user_id: str) -> None:
        """ "Forgot password?" works for this account from now on."""
        path = f"/realms/{REALM}/users/{quote(user_id)}"
        user = self._call("GET", path).json()
        attributes = user.get("attributes") or {}
        if attributes.get(PASSWORD_MARK) == ["yes"]:
            return
        user["attributes"] = {**attributes, PASSWORD_MARK: ["yes"]}
        self._call("PUT", path, json=user)

    def set_first_password(self, user_id: str, password: str) -> None:
        """A password that has to be changed at the next sign-in. Sessions with
        the old one end. It works at once, also after many wrong tries: the
        wait that Keycloak puts after them ends with the old password."""
        self._call(
            "PUT",
            f"/realms/{REALM}/users/{quote(user_id)}/reset-password",
            json={"type": "password", "value": password, "temporary": True},
        )
        tries = f"/realms/{REALM}/attack-detection/brute-force/users/{quote(user_id)}"
        self._call("DELETE", tries, ok=(200, 204, 404))
        self._mark_password(user_id)
        self.end_sessions(user_id)

    def mail_invitation(self, user_id: str, seconds: int) -> None:
        """Mails the person a link that lets them choose their password. It
        works once, and for so many seconds. KeycloakError when the mail wasn't
        taken by the mail server, or when there is none."""
        self._call(
            "PUT",
            f"/realms/{REALM}/users/{quote(user_id)}/execute-actions-email",
            params={"client_id": UI_CLIENT, "lifespan": seconds},
            json=["UPDATE_PASSWORD"],
        )

    def remove_second_factors(self, user_id: str) -> None:
        """Every credential but the password: codes of a phone, security keys
        and recovery codes."""
        path = f"/realms/{REALM}/users/{quote(user_id)}/credentials"
        for c in self._call("GET", path).json():
            if c["type"] in SECOND_FACTORS:
                self._call("DELETE", f"{path}/{quote(c['id'])}", ok=(200, 204, 404))

    def end_sessions(self, user_id: str) -> None:
        self._call("POST", f"/realms/{REALM}/users/{quote(user_id)}/logout")

    def remove_person(self, user_id: str) -> None:
        """Delete the account. One that is gone already is fine."""
        path = f"/realms/{REALM}/users/{quote(user_id)}"
        self._call("DELETE", path, ok=(200, 204, 404))

    def set_enabled(self, user_id: str, enabled: bool) -> None:
        """Lets the person sign in, or not. Either way their sessions end: one
        that is older than the decision never goes on."""
        path = f"/realms/{REALM}/users/{quote(user_id)}"
        self.end_sessions(user_id)
        self._call("PUT", path, json={"enabled": enabled})
        self.end_sessions(user_id)

    # -- the organisation's own sign-in (identity/providers.py) -----------------
    def providers(self) -> list[dict]:
        """Every one, with stars for its secret."""
        return self._call("GET", f"{_PROVIDERS}/instances").json()

    def provider(self, alias: str) -> Optional[dict]:
        r = self._call("GET", f"{_PROVIDERS}/instances/{quote(alias)}", ok=(200, 404))
        return r.json() if r.status_code == 200 else None

    def provider_description(self, address: str) -> Optional[dict]:
        """What Keycloak reads at this address. None: nothing it can use."""
        r = self._call(
            "POST",
            f"{_PROVIDERS}/import-config",
            json={"providerId": "oidc", "fromUrl": address},
            ok=(200, 400, 404, 500),
        )
        return r.json() if r.status_code == 200 else None

    def put_provider(
        self, spec: dict, *, new: bool = False, known_by: Optional[str] = None
    ) -> None:
        """known_by: the claim with a person's permanent ID, when it isn't "sub".
        Nobody can sign in with a new provider before that is set."""
        path = f"{_PROVIDERS}/instances/{quote(spec['alias'])}"
        if new:
            first = {**spec, "enabled": False} if known_by else spec
            self._call("POST", f"{_PROVIDERS}/instances", json=first)
        if known_by:
            self._known_by(path, spec["alias"], known_by)
        if known_by or not new:
            self._call("PUT", path, json=spec)

    def _known_by(self, path: str, alias: str, claim: str) -> None:
        want = {
            "name": "permanent ID",
            "identityProviderAlias": alias,
            "identityProviderMapper": "oidc-username-idp-mapper",
            "config": {
                "syncMode": "INHERIT",
                "target": "BROKER_ID",
                "template": f"${{CLAIM.{claim}}}",
            },
        }
        for there in self._call("GET", f"{path}/mappers").json():
            if there["name"] == want["name"]:
                if there["config"] != want["config"]:
                    want["id"] = there["id"]
                    self._call("PUT", f"{path}/mappers/{there['id']}", json=want)
                return
        self._call("POST", f"{path}/mappers", json=want)

    def remove_provider(self, alias: str) -> None:
        """One that is gone already is fine."""
        path = f"{_PROVIDERS}/instances/{quote(alias)}"
        self._call("DELETE", path, ok=(200, 204, 404))

    def provider_was_used(self, alias: str) -> bool:
        """Whether somebody has signed in with it (a right about people)."""
        asked = {"idpAlias": alias, "max": 1, "briefRepresentation": "true"}
        return bool(self._call("GET", f"/realms/{REALM}/users", params=asked).json())

    def ids_at_provider(self, alias: str) -> list[str]:
        """The permanent IDs of some who have signed in with it (a right about
        people)."""
        users = f"/realms/{REALM}/users"
        asked = {"idpAlias": alias, "max": 5, "briefRepresentation": "true"}
        found = self._call("GET", users, params=asked).json()
        links = [
            self._call("GET", f"{users}/{quote(u['id'])}/federated-identity").json()
            for u in found
        ]
        return [
            i["userId"] for of in links for i in of if i["identityProvider"] == alias
        ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Configure the Coordinator's Keycloak (#261)."
    )
    ap.add_argument(
        "--base-url", default=os.environ.get("KC_BASE_URL", "http://keycloak:8080")
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("configure")
    c.add_argument("--ui-redirect", action="append", required=True)
    c.add_argument("--web-origin", action="append", default=[])
    c.add_argument("--grafana", action="append", default=[])
    a = sub.add_parser("ensure-admin")
    a.add_argument("--username", required=True)
    a.add_argument("--reset-password", action="store_true")
    d = sub.add_parser("delete-user")
    d.add_argument("--username", required=True)
    s = sub.add_parser("client-secret")
    s.add_argument("client_id")
    sub.add_parser("mail")
    sub.add_parser("check")
    args = ap.parse_args(argv)

    kc = None
    try:
        kc = KeycloakAdmin(
            args.base_url,
            os.environ.get("KC_ADMIN_USER", ""),
            os.environ.get("KC_ADMIN_PASSWORD", ""),
        )
        if args.cmd == "configure":
            kc.configure(args.ui_redirect, args.web_origin, args.grafana)
        elif args.cmd == "ensure-admin":
            pw = os.environ.get("KC_NEW_ADMIN_PASSWORD", "")
            if len(pw) < 24:
                raise KeycloakError(
                    "KC_NEW_ADMIN_PASSWORD must be at least 24 characters"
                )
            kc.ensure_admin(args.username, pw, reset=args.reset_password)
            if not kc.changes:
                print("[keycloak] no changes")
        elif args.cmd == "delete-user":
            kc.delete_user(args.username)
            if not kc.changes:
                print("[keycloak] no changes")
        elif args.cmd == "mail":
            kc.set_mail(json.load(sys.stdin))
        elif args.cmd == "check":
            kc._login()
        elif args.cmd == "client-secret":
            sys.stdout.write(kc.client_secret(args.client_id))
    except KeycloakError as e:
        print(f"[keycloak] FAILED: {e}", file=sys.stderr)
        return 1
    finally:
        if kc is not None:
            kc.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
