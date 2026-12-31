# =============================================================================
# FILE: src/core/identity/providers.py
# PURPOSE:
#   The organisation's own sign-in (#638, ADR-034): Microsoft Entra ID, Google
#   Workspace, or any provider with OpenID Connect. People then sign in with the
#   account that they have at work. Keycloak asks the provider; nobody has to
#   open Keycloak for that.
#
#   ONE OF EACH KIND, with a fixed name in Keycloak. So the address that the
#   provider has to know (redirect_uri) is there before anything is entered.
#
#   THREE STATES, which Keycloak keeps:
#     off    nobody can sign in with it
#     test   only with the address test_address(). It isn't on the sign-in page
#     on     it is on the sign-in page
#   It can be turned on only after somebody has signed in with it, and while an
#   owner has a password of their own here, so that a provider that is away or
#   set up wrongly never shuts everybody out.
#
#   WHO COMES IN. A provider says who somebody is, and gives nobody access: that
#   takes an invitation, as for everybody (principals.py), as long as an
#   administrator doesn't let people join with it (joining.py). What is always so:
#     - it is fixed to one organisation: the tenant of Entra, the domain of
#       Google, the exact issuer of another one;
#     - people are known by the provider's permanent ID (at Microsoft the object
#       ID in the directory). The e-mail address it
#       sends is never taken as confirmed, so it opens no invitation and no
#       account that is there;
#     - its tokens are checked against its keys, and not kept.
#   As soon as somebody has signed in with it, the organisation can't be changed:
#   the same ID could be another person there. Nor can the program's ID, where a
#   provider may give each program other IDs. Who wants another one removes this
#   one first.
#
#   The Coordinator signs in to Keycloak as the client nettrades-providers, which
#   may manage providers and nothing else. The program's secret goes to Keycloak
#   and is never in an answer. Who changed what is in the record of changes
#   under the name sign_in.<kind>.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
from typing import Any, Callable, Optional
from urllib.parse import quote, urlsplit

from psycopg.types.json import Jsonb

import tenancy
from identity import accounts, joining
from identity.keycloak_admin import PROVIDERS_CLIENT, KeycloakAdmin, KeycloakError

_logger = logging.getLogger(__name__)

OFF, TEST, ON = "off", "test", "on"
STATES = (OFF, TEST, ON)
SECRET_FILE = "NETTRADES_PROVIDERS_SECRET_FILE"
# Reading a provider's description takes Keycloak a request to it.
ANSWER_SECONDS = 8.0
MAX_OWNERS = 50  # looked at for one with a password here

# Kind: its name in Keycloak, what is on the button, and which field names the
# organisation there.
KINDS = {
    "entra": ("own-entra", "Microsoft", "tenant"),
    "google": ("own-google", "Google", "domain"),
    "oidc": ("own-oidc", "Your organisation", "issuer"),
}
# The claim with a person's permanent ID, where it isn't "sub". Microsoft's "sub"
# is another one for each application; "oid" is the person's object in the
# directory, for every application and also for synchronisation.
_KNOWN_BY = {"entra": "oid"}
# Where the ID belongs to the organisation, not to the program: the program can be
# registered anew there, and everybody stays who they are.
_ANY_PROGRAM = ("entra", "google")
_GUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
# What Keycloak needs from the provider's own description.
_ADDRESSES = ("authorizationUrl", "tokenUrl", "jwksUrl", "userInfoUrl", "logoutUrl")
_REQUIRED = _ADDRESSES[:3]


class NotNow(tenancy.TenancyError):
    """Something has to be done first; the message says what."""


class Unavailable(RuntimeError):
    """Keycloak can't be asked. The message says what to do."""


# -----------------------------------------------------------------------------
# Keycloak
# -----------------------------------------------------------------------------
def _keycloak() -> Optional[KeycloakAdmin]:
    return accounts.client(PROVIDERS_CLIENT, SECRET_FILE, ANSWER_SECONDS)


async def _ask(work: Callable[[KeycloakAdmin], Any]) -> Any:
    keycloak = _keycloak()
    if keycloak is None:
        raise Unavailable(
            "this is not set up yet: run scripts/init-keycloak.sh on the Coordinator"
        )
    try:
        return await asyncio.to_thread(work, keycloak)
    except KeycloakError as e:
        _logger.error("the organisation's sign-in: %s", e)
        raise Unavailable("the sign-in service does not answer, try again") from None
    finally:
        keycloak.close()


async def _people_say(work: Callable[[KeycloakAdmin], Any]) -> Any:
    said = await accounts._ask(work)
    if isinstance(said, str):  # "unavailable" or "not_set_up"
        raise Unavailable("the sign-in service does not answer, try again")
    return said


# -----------------------------------------------------------------------------
# What is entered
# -----------------------------------------------------------------------------
def kind_of(kind: str) -> tuple[str, str, str]:
    if kind not in KINDS:
        raise tenancy.NotFound("no such kind of sign-in")
    return KINDS[kind]


def _checked_address(value: str) -> str:
    """The issuer of a provider: an https address with a name."""
    value = value.strip()
    try:
        parts = urlsplit(value)
        host, _ = parts.hostname or "", parts.port
    except ValueError:
        raise tenancy.Invalid("this is not an address") from None
    if parts.scheme != "https" or not host:
        raise tenancy.Invalid("the address begins with https://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise tenancy.Invalid("the address has no user, no ? and no #")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if "." in host and not host.endswith(".localhost"):
            return value
    raise tenancy.Invalid("the address has the full name of the provider's server")


def organisation(kind: str, value: str) -> str:
    """The organisation at the provider, checked."""
    if kind == "oidc":
        return _checked_address(value)
    value = value.strip().lower()
    if kind == "entra" and not _GUID.fullmatch(value):
        raise tenancy.Invalid(
            "the tenant is the Directory (tenant) ID of your organisation, such as"
            " 1b4e28ba-2fa1-41d2-883f-0016d3cca427"
        )
    if kind == "google" and not _DOMAIN.fullmatch(value):
        raise tenancy.Invalid("the domain is that of your addresses: example.org")
    return value


def _text(value: str, what: str, most: int) -> str:
    value = value.strip()
    if not 1 <= len(value) <= most or not value.isprintable():
        raise tenancy.Invalid(f"{what} has 1 to {most} characters")
    return value


def _issuer(kind: str, org: str) -> str:
    return f"https://login.microsoftonline.com/{org}/v2.0" if kind == "entra" else org


def _described(k: KeycloakAdmin, issuer: str) -> dict:
    """The provider's addresses, from its own description. Keycloak reads it, so
    this also shows that Keycloak reaches it."""
    where = f"{issuer.rstrip('/')}/.well-known/openid-configuration"
    found = k.provider_description(where)
    if found is None:
        raise tenancy.Invalid(f"no description of a sign-in was found at {where}")
    if found.get("issuer") != issuer:
        raise tenancy.Invalid(
            f"the provider calls itself {str(found.get('issuer'))[:200]}: enter"
            " exactly that"
        )
    given = {n: found[n] for n in _ADDRESSES if found.get(n)}
    if not set(_REQUIRED) <= set(given):
        raise tenancy.Invalid("the provider's description is not complete")
    for address in given.values():
        _checked_address(address.partition("?")[0])
    return given


def _wanted(
    kind: str, name: str, org: str, client_id: str, secret: str, described: dict
) -> dict:
    """The provider as Keycloak keeps it. trustEmail stays off: who can write any
    address into an account elsewhere would otherwise come in as somebody else."""
    config = {
        "clientId": client_id,
        "clientSecret": secret,
        "syncMode": "IMPORT",
        "defaultScope": "openid profile email",
    }
    if kind == "google":
        config |= {"hostedDomain": org, "useJwksUrl": "true"}
    else:
        config |= described | {
            "issuer": _issuer(kind, org),
            "validateSignature": "true",
            "useJwksUrl": "true",
            "clientAuthMethod": "client_secret_post",
            "pkceEnabled": "true",
            "pkceMethod": "S256",
        }
    return {
        "alias": KINDS[kind][0],
        "displayName": name,
        "providerId": "google" if kind == "google" else "oidc",
        "trustEmail": False,
        "storeToken": False,
        "addReadTokenRoleOnCreate": False,
        "linkOnly": False,
        "config": config,
    }


# -----------------------------------------------------------------------------
# What is there
# -----------------------------------------------------------------------------
def _state(there: dict) -> str:
    if not there.get("enabled"):
        return OFF
    return TEST if there.get("hideOnLogin") else ON


def _shown(kind: str, there: dict, used: bool) -> dict:
    config = there.get("config", {})
    org = config.get("hostedDomain" if kind == "google" else "issuer") or ""
    if kind == "entra":
        org = org.removeprefix("https://login.microsoftonline.com/").partition("/")[0]
    return {
        "kind": kind,
        "name": there.get("displayName") or KINDS[kind][1],
        "organisation": org,
        "client_id": config.get("clientId", ""),
        "state": _state(there),
        "used": used,
    }


async def _used(kind: str) -> bool:
    """Whether anybody has signed in with it."""
    alias = KINDS[kind][0]
    return await _people_say(lambda k: k.provider_was_used(alias))


async def _there(kind: str) -> dict:
    alias = kind_of(kind)[0]
    there = await _ask(lambda k: k.provider(alias))
    if there is None:
        raise tenancy.NotFound("this sign-in is not set up")
    return there


async def organisation_of(kind: str) -> str:
    """The organisation of one that is set up."""
    return _shown(kind, await _there(kind), False)["organisation"]


async def every() -> list[dict]:
    """Those that are set up, without their secrets."""
    kinds = {alias: kind for kind, (alias, *_) in KINDS.items()}
    found = await _ask(lambda k: k.providers())
    mine = {kinds[p["alias"]]: p for p in found if p.get("alias") in kinds}
    return [_shown(k, mine[k], await _used(k)) for k in KINDS if k in mine]


def redirect_uri(issuer: str, kind: str) -> str:
    """The address that the provider has to know: people come back to it."""
    return f"{issuer}/broker/{KINDS[kind][0]}/endpoint"


def test_address(web: str, kind: str) -> str:
    """deploy/docker/nettrades-ui/app/signin.py knows the parameter."""
    return f"{web}/auth/login?with={quote(kind)}"


async def owner_with_a_password(pool, issuer: str) -> bool:
    """Whether an owner can sign in here without any provider, and has done so."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT i.subject FROM nettrades_tenant_role r"
            " JOIN nettrades_principal p USING (principal_id)"
            " JOIN nettrades_principal_identity i USING (principal_id)"
            " WHERE r.role = 'owner' AND p.kind = 'user' AND p.disabled_at IS NULL"
            " AND i.issuer = %s ORDER BY p.created_at LIMIT %s",
            (issuer, MAX_OWNERS),
        )
        subjects = [s for (s,) in await cur.fetchall()]

    def one(k: KeycloakAdmin) -> bool:
        found = (k.person(s) for s in subjects)
        return any(u and u.get("enabled") and k.person_can_enter_here(u) for u in found)

    return await _people_say(one)


# -----------------------------------------------------------------------------
# Changing it
# -----------------------------------------------------------------------------
async def _record(
    pool, kind: str, before: Any, after: Any, by: str, state: Optional[str] = None
) -> None:
    """state: when it isn't in after."""
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(
            "INSERT INTO nettrades_setting_change (key, previous, value, changed_by)"
            " VALUES (%s, %s, %s, %s)",
            (f"sign_in.{kind}", Jsonb(before), Jsonb(after), by),
        )
        await _keep_state(conn, kind, state or (after or {}).get("state", OFF), by)


async def _keep_state(conn, kind: str, state: str, by: str) -> None:
    """What identity/leavers.py goes by: whether people have to come in through
    it."""
    await conn.execute(
        "INSERT INTO nettrades_setting (key, value, changed_by) VALUES (%s, %s, %s)"
        " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value,"
        " changed_by = EXCLUDED.changed_by, changed_at = now()",
        (f"sign_in.{kind}", Jsonb({"state": state}), by),
    )


async def _recorded(pool, kind: str, before: Any, after: Any, by: str, work) -> None:
    """Does it, after it was written down: no change is without a record. When
    Keycloak did not confirm it, a second entry says so."""
    await _record(pool, kind, before, after, by)
    try:
        await _ask(work)
    except Unavailable:
        was = (before or {}).get("state")
        await _record(pool, kind, after, {"not_confirmed": True}, by, was)
        raise Unavailable(
            "the sign-in service did not confirm the change: look here again whether"
            " it was made"
        ) from None


def _known(shown: dict) -> dict:
    """What the record says of one."""
    return {k: shown[k] for k in ("name", "organisation", "client_id", "state")}


async def save(
    pool,
    kind: str,
    *,
    name: str,
    org: str,
    client_id: str,
    client_secret: Optional[str],
    by: str,
) -> dict:
    """Set it up, or change it. Without a secret the one that is there stays. A
    new one can be tried with test_address(), and isn't on the sign-in page."""
    alias, usual, _ = kind_of(kind)
    name = _text(name or usual, "the name", 60)
    org = organisation(kind, org)
    client_id = _text(client_id, "the program's ID", 255)
    if client_secret is not None:
        client_secret = _text(client_secret, "the secret", 1000)
    there = await _ask(lambda k: k.provider(alias))
    before = None
    if there is None:
        if client_secret is None:
            raise tenancy.Invalid("the secret of the program is missing")
    else:
        before = _shown(kind, there, await _used(kind))
        elsewhere = org != before["organisation"]
        moved = elsewhere or client_id != before["client_id"]
        if before["used"] and (elsewhere or (moved and kind not in _ANY_PROGRAM)):
            what = "its organisation" + (
                " stays" if kind in _ANY_PROGRAM else " and the program's ID stay"
            )
            raise NotNow(
                f"people have signed in with it, so {what}. Remove it first to"
                " connect another one"
            )
        if moved and client_secret is None:
            raise tenancy.Invalid("the secret of the program is missing")
    described = {}
    if kind != "google":
        described = await _ask(lambda k: _described(k, _issuer(kind, org)))
    # Keycloak keeps the secret when it gets back the stars that it shows.
    secret = client_secret or there["config"]["clientSecret"]
    want = _wanted(kind, name, org, client_id, secret, described)
    if there is None:
        want |= {"enabled": True, "hideOnLogin": True}
    else:
        want = {**there, **want, "config": {**there["config"], **want["config"]}}
    after = _shown(kind, want, before["used"] if before else False)
    await _recorded(
        pool,
        kind,
        before and _known(before),
        _known(after) | ({"new_secret": True} if client_secret else {}),
        by,
        lambda k: k.put_provider(want, new=there is None, known_by=_KNOWN_BY.get(kind)),
    )
    if before and org != before["organisation"]:  # chosen for another one
        await joining.forget(pool, kind, by=by)
    return after


async def set_state(pool, issuer: str, kind: str, state: str, *, by: str) -> dict:
    if state not in STATES:
        raise tenancy.Invalid("state is one of: " + ", ".join(STATES))
    there = await _there(kind)
    before = _shown(kind, there, await _used(kind))
    if state == before["state"]:
        return before
    if state == ON:
        if not before["used"]:
            raise NotNow(
                "nobody has signed in with it yet: try it with the address for the"
                " test first"
            )
        if kind in _KNOWN_BY:
            ids = await _people_say(lambda k: k.ids_at_provider(KINDS[kind][0]))
            if not ids or not all(_GUID.fullmatch(i) for i in ids):
                raise NotNow(
                    "the provider doesn't say who somebody is (object ID): remove"
                    " this sign-in, and connect it again"
                )
        if not await owner_with_a_password(pool, issuer):
            raise NotNow(
                "first an owner needs a password here, and has to sign in with it"
                " once: so there is a way in when your organisation's sign-in is"
                " away"
            )
    want = {**there, "enabled": state != OFF, "hideOnLogin": state != ON}
    after = before | {"state": state}
    await _recorded(
        pool, kind, _known(before), _known(after), by, lambda k: k.put_provider(want)
    )
    return after


async def remove(pool, kind: str, *, by: str) -> None:
    """Forget it, and who is who there. People who came with it need a password
    here from then on (accounts.person_password)."""
    there = await _there(kind)
    if _state(there) != OFF:
        raise NotNow("turn it off first")
    before = _known(_shown(kind, there, False))
    alias = KINDS[kind][0]
    await _recorded(pool, kind, before, None, by, lambda k: k.remove_provider(alias))
    await joining.forget(pool, kind, by=by)
