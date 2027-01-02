# -*- coding: utf-8 -*-
# FILE: src/core/routes/people.py
"""The people of the organisation, their roles and invitations (#272, #261,
ADR-034).

  GET    /identity/people?q=ada&role=admin&closed=false&after=prn_...
          people by name or address, 20 at a time (admin, auditor). "next" is
          the "after" of the next page
  PUT    /identity/people/{id}/roles       {roles}: exactly these (admin)
  POST   /identity/people/{id}/disable     {reason?} (admin)
  POST   /identity/people/{id}/enable      (admin)
  POST   /identity/people/{id}/password    a new first password (admin)
  GET    /identity/people/{id}/erasure     what goes when their data are deleted,
                                           and what stays and why (admin, auditor)
  POST   /identity/people/{id}/erasure     {received_on?} -> 202: delete their data.
                                           The account has to be closed (admin)

  GET    /identity/invitations?after=inv_...  open ones (admin, auditor)
  POST   /identity/invitations             {email, role, days?, account?, mail?} -> 201
                                           (admin). Replaces an open one for the
                                           same address
  POST   /identity/invitations/{id}/password  a new first password (admin)
  POST   /identity/invitations/{id}/mail   the mail again, with a new link (admin)
  POST   /identity/invitations/{id}/link   a new link; the one before stops (admin)
  POST   /identity/invitations/accept      {link}: whoever is signed in uses it
  DELETE /identity/invitations/{id}        revoke an open one -> 204 (admin)

Only an owner may make or change an owner; there is always an owner who can
sign in; nobody closes their own account.

An invitation makes an account in the Coordinator's Keycloak with a first
password, which is in this answer only and has to be changed at the first
sign-in. "account" in the answer says what became of it (identity/accounts.py).
The person's first request with that verified address uses the invitation
(identity/principals.py). There is no automatic sign-up.

With {"mail": true} Keycloak mails the person a link where they choose their
password (#624), and nobody else gets one. "mailed" says whether the mail server
took it. When it didn't, the answer has the first password after all, so that
the administrator can go on. GET /identity/invitations says in "can_mail" whether
Keycloak has a mail server.

With {"account": false}, or when Keycloak knows the person from the
organisation's own provider, no password is made (#638). The answer then holds
"invitation_link", which works once and is in this answer only. The address of
that sign-in decides nothing.
"""

import logging
import os
from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

import keycloak_mail
import tenancy
from identity import access as identity_access
from identity import accounts, erasure, people, principals
from routes._shared import infra_pool

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/identity", tags=["identity"])

_reader = identity_access.require_principal("admin", "auditor")
# Every change of an account needs a recent sign-in (#571).
_admin = identity_access.require_principal("admin", recent=True)
Role = Literal[
    "owner", "admin", "operator", "developer", "reviewer", "member", "auditor"
]
INVITATIONS_PAGE = 50


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Invitation(_Strict):
    email: str = Field(min_length=3, max_length=320)
    role: Role
    days: int = Field(
        default=principals.INVITATION_DAYS, ge=1, le=principals.MAX_INVITATION_DAYS
    )
    account: bool = True
    mail: bool = False


class _Accept(_Strict):
    link: str = Field(min_length=1, max_length=100)


class _Roles(_Strict):
    roles: list[Role] = Field(min_length=1, max_length=len(tenancy.TENANT_ROLES))


class _Close(_Strict):
    reason: str = Field(default="", max_length=500)


class _Erase(BaseModel):
    # Not strict: a day comes as text.
    model_config = ConfigDict(extra="forbid")

    received_on: Optional[date] = None


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def _by_owner(caller: identity_access.Caller) -> bool:
    """The service key acts for whoever administers the computer itself."""
    return caller.kind != "principal" or "owner" in caller.roles


def _refusal(e: tenancy.TenancyError) -> HTTPException:
    for kind, code in (
        (people.NotAllowed, 403),
        (people.LastOwner, 409),
        (people.NotNow, 409),
        (accounts.HasAccess, 409),
        (tenancy.NotFound, 404),
    ):
        if isinstance(e, kind):
            return HTTPException(status_code=code, detail=str(e))
    return HTTPException(status_code=422, detail=str(e))


def _plain(row: dict) -> dict:
    return {k: v.isoformat() if isinstance(v, date) else v for k, v in row.items()}


def _issuer(request: Request) -> str:
    verifier = getattr(request.app.state, "token_verifier", None)
    return verifier.issuer if verifier else ""


NO_ADDRESS = "a link needs the address of the web interface"


def _web() -> str:
    """The web interface's address, or ""."""
    return os.environ.get("NETTRADES_WEB_URL", "").strip().rstrip("/")


def _new_link() -> str:
    """The secret of a link, or NotNow when no address could go with it."""
    if not _web():
        raise people.NotNow(NO_ADDRESS)
    return principals.new_link()


def _made(
    made: accounts.Made,
    response: Response,
    link: str = "",
    mailed: Optional[bool] = None,
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    web = _web()
    return {
        "account": made.state,
        # Whoever got a mail chooses their own: nobody has to pass one on.
        "first_password": None if mailed else made.password,
        "mailed": mailed,
        "sign_in_at": f"{web}/chat" if web else "",
        # Behind the #, so that it is in no log of a server on the way.
        "invitation_link": f"{web}/auth/invited#{link}" if link else None,
    }


async def _mailed(made: accounts.Made, invited: dict) -> Optional[bool]:
    """Send the invitation by e-mail. None: this person has no password here,
    so there is none to choose."""
    if made.state != "ready":
        return None
    sent = await accounts.mail_invitation(invited["email"], invited["expires_at"])
    logger.info("invitation %s by e-mail: %s", invited["invitation_id"], sent)
    return sent


async def _shown(pool, rows: list[dict]) -> list[dict]:
    by = [r["disabled_by"] for r in rows if r["disabled_by"]]
    names = await tenancy.names_of(pool, by)
    return [
        {**_plain(r), "disabled_by_name": names.get(r["disabled_by"], "")} for r in rows
    ]


# -----------------------------------------------------------------------------
# People
# -----------------------------------------------------------------------------
@router.get("/people")
async def find_people(
    request: Request,
    q: str = Query("", max_length=200),
    role: Optional[Role] = None,
    closed: bool = False,
    after: Optional[str] = None,
    limit: int = Query(20, ge=1, le=people.MAX_FOUND),
    caller: identity_access.Caller = Depends(_reader),
):
    """People by the start of a word of their name, or of their address."""
    pool = infra_pool(request)
    try:
        rows = await people.find(
            pool, q, limit + 1, role=role, closed=closed, after=after
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    many = any([r["many"] for r in rows])
    for r in rows:
        del r["many"], r["workspace_role"]
    return {
        "people": await _shown(pool, rows[:limit]),
        # The text fits more people than a search looks at.
        "many": many,
        "next": rows[limit - 1]["principal_id"] if len(rows) > limit else None,
        # What the caller may do here, for a screen.
        "me": caller.principal_id,
        "may_change": caller.kind != "principal"
        or bool({"owner", "admin"} & set(caller.roles)),
        "is_owner": _by_owner(caller),
    }


@router.put("/people/{principal_id}/roles")
async def set_roles(
    principal_id: str,
    req: _Roles,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Give a person exactly these roles."""
    pool = infra_pool(request)
    try:
        await people.set_roles(
            pool,
            principal_id,
            req.roles,
            by_owner=_by_owner(caller),
            changed_by=caller.changed_by,
        )
        return (await _shown(pool, [await people.get(pool, principal_id)]))[0]
    except tenancy.TenancyError as e:
        raise _refusal(e) from None


@router.post("/people/{principal_id}/disable")
async def disable_person(
    principal_id: str,
    request: Request,
    req: Optional[_Close] = None,
    caller: identity_access.Caller = Depends(_admin),
):
    """Close a person's account: no access from now on, their sessions end and
    their application keys are revoked."""
    if principal_id == caller.principal_id:
        raise HTTPException(
            status_code=409, detail="you can't close your own account: ask another"
        )
    pool = infra_pool(request)
    try:
        await people.close(
            pool,
            principal_id,
            reason=(req.reason.strip() if req else "") or "no reason given",
            by_owner=_by_owner(caller),
            changed_by=caller.changed_by,
            issuer=_issuer(request),
        )
        signin = await accounts.set_open(pool, _issuer(request), principal_id, False)
        person = await people.get(pool, principal_id)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return {**(await _shown(pool, [person]))[0], "account": signin}


@router.post("/people/{principal_id}/enable")
async def enable_person(
    principal_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Open a closed account again, with the roles and workspaces it had."""
    pool = infra_pool(request)
    try:
        person = await people.get(pool, principal_id)
        people.check_owner(person["roles"], _by_owner(caller))
        if person["erased_at"]:
            raise people.NotNow(people.ERASED)
        # The sign-in first: when it can't be opened, the account stays closed
        # and in the list of the closed ones, to try again.
        signin = await accounts.set_open(pool, _issuer(request), principal_id, True)
        if signin == "unavailable":
            raise HTTPException(
                status_code=503,
                detail="the sign-in service does not answer: try again later",
            )
        await people.reopen(
            pool,
            principal_id,
            by_owner=_by_owner(caller),
            changed_by=caller.changed_by,
        )
        person = await people.get(pool, principal_id)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return {**(await _shown(pool, [person]))[0], "account": signin}


@router.post("/people/{principal_id}/password")
async def new_password_for_person(
    principal_id: str,
    request: Request,
    response: Response,
    caller: identity_access.Caller = Depends(_admin),
):
    """A new first password for somebody who forgot theirs. Their sessions end."""
    pool = infra_pool(request)
    try:
        person = await people.get(pool, principal_id)
        people.check_owner(person["roles"], _by_owner(caller))
        if person["disabled_at"]:
            raise HTTPException(
                status_code=409, detail="this account is closed: open it again first"
            )
        # Recorded before it is made: there is no new password without a record.
        await people.record_first_password(
            pool, principal_id, changed_by=caller.changed_by
        )
        made = await accounts.person_password(pool, _issuer(request), principal_id)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return _made(made, response)


@router.get("/people/{principal_id}/erasure", dependencies=[Depends(_reader)])
async def what_erasing_does(principal_id: str, request: Request):
    """What goes when the person's data are deleted, and what stays and why."""
    pool = infra_pool(request)
    try:
        said = await erasure.report(pool, principal_id)
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    if said["erasure"]:
        by = said["erasure"]["started_by"]
        names = await tenancy.names_of(pool, [by])
        said["erasure"]["started_by_name"] = names[by]
    return said


@router.post("/people/{principal_id}/erasure", status_code=status.HTTP_202_ACCEPTED)
async def erase_person(
    principal_id: str,
    request: Request,
    req: Optional[_Erase] = None,
    caller: identity_access.Caller = Depends(_admin),
):
    """Delete what the platform knows about somebody whose account is closed,
    in the background. It can't be undone."""
    try:
        await erasure.start(
            infra_pool(request),
            principal_id,
            received_on=req.received_on if req else None,
            by_owner=_by_owner(caller),
            changed_by=caller.changed_by,
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    logger.warning("the data of %s are deleted: %s", principal_id, caller.changed_by)
    return await what_erasing_does(principal_id, request)


# -----------------------------------------------------------------------------
# Invitations
# -----------------------------------------------------------------------------
@router.get("/invitations", dependencies=[Depends(_reader)])
async def list_invitations(request: Request, after: Optional[str] = None):
    """The invitations that can still be used, the newest first."""
    pool = infra_pool(request)
    try:
        rows = await principals.list_invitations(
            pool, limit=INVITATIONS_PAGE + 1, after=after
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    page = rows[:INVITATIONS_PAGE]
    names = await tenancy.names_of(pool, [r["invited_by"] for r in page])
    return {
        "invitations": [
            {**_plain(r), "invited_by_name": names.get(r["invited_by"], "")}
            for r in page
        ],
        "next": page[-1]["invitation_id"] if len(rows) > INVITATIONS_PAGE else None,
        # Whether an invitation can go by e-mail.
        "can_mail": (await keycloak_mail.state(pool))["state"] == "on",
    }


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
async def create_invitation(
    req: _Invitation,
    request: Request,
    response: Response,
    caller: identity_access.Caller = Depends(_admin),
):
    """Invite an address with a role, and make its account."""
    pool = infra_pool(request)
    try:
        email = principals.normalise_email(req.email)
        people.check_owner([req.role], _by_owner(caller))
        # The account first: a refusal then leaves no invitation behind. An
        # account alone opens nothing.
        made = (
            await accounts.first_password(pool, _issuer(request), email)
            if req.account
            else accounts.Made("elsewhere")
        )
        link = _new_link() if made.state == "elsewhere" else ""
        row = await principals.create_invitation(
            pool,
            email,
            req.role,
            invited_by=caller.changed_by,
            days=req.days,
            link=link or None,
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    mailed = await _mailed(made, row) if req.mail else None
    logger.info("invitation %s created by %s", row["invitation_id"], caller.changed_by)
    return {**_plain(row), **_made(made, response, link, mailed)}


@router.post("/invitations/{invitation_id}/password")
async def new_password_for_invitation(
    invitation_id: str,
    request: Request,
    response: Response,
    caller: identity_access.Caller = Depends(_admin),
):
    """A new first password for somebody who has not signed in yet."""
    _, made = await _password_again(invitation_id, request, caller)
    return _made(made, response)


@router.post("/invitations/{invitation_id}/mail")
async def mail_invitation_again(
    invitation_id: str,
    request: Request,
    response: Response,
    caller: identity_access.Caller = Depends(_admin),
):
    """The invitation by e-mail again. A first password from before stops."""
    invited, made = await _password_again(invitation_id, request, caller)
    return _made(made, response, mailed=await _mailed(made, invited))


async def _password_again(
    invitation_id: str, request: Request, caller: identity_access.Caller
) -> tuple[dict, accounts.Made]:
    """The open invitation, and its account with a new first password."""
    pool = infra_pool(request)
    try:
        invited = await principals.open_invitation(pool, invitation_id)
        people.check_owner([invited["role"]], _by_owner(caller))
        if invited["by_link"]:
            raise people.NotNow("this invitation is used with a link")
        await people.record_first_password(
            pool, invitation_id, changed_by=caller.changed_by
        )
        made = await accounts.first_password(pool, _issuer(request), invited["email"])
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return invited, made


@router.post("/invitations/{invitation_id}/link")
async def new_link_for_invitation(
    invitation_id: str,
    request: Request,
    response: Response,
    caller: identity_access.Caller = Depends(_admin),
):
    """A new link for somebody who has not used theirs. The one before stops."""
    pool = infra_pool(request)
    try:
        invited = await principals.open_invitation(pool, invitation_id)
        people.check_owner([invited["role"]], _by_owner(caller))
        if not _web():
            raise people.NotNow(NO_ADDRESS)
        link = await principals.replace_link(
            pool, invitation_id, changed_by=caller.changed_by
        )
    except tenancy.TenancyError as e:
        raise _refusal(e) from None
    return _made(accounts.Made("elsewhere"), response, link)


@router.post(
    "/invitations/accept", dependencies=[Depends(identity_access.signed_in_somewhere)]
)
async def accept_invitation(req: _Accept, request: Request):
    """Whoever is signed in uses the invitation of a personal link. "joined" is
    false when they belong to the organisation already; the link stays unused."""
    return {"joined": await identity_access.join(request, req.link)}


@router.delete("/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invitation(
    invitation_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """The invitation can't be used any more."""
    try:
        await principals.revoke_invitation(
            infra_pool(request), invitation_id, revoked_by=caller.changed_by
        )
    except (tenancy.NotFound, tenancy.Invalid):
        raise HTTPException(status_code=404, detail="no open invitation") from None
