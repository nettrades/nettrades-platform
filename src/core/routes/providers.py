# -*- coding: utf-8 -*-
# FILE: src/core/routes/providers.py
"""The organisation's own sign-in: Microsoft Entra ID, Google Workspace or
another provider with OpenID Connect (#638, ADR-034; identity/providers.py).

  GET    /identity/providers               those that are set up, never their
                                           secrets, and for each kind the address
                                           that the provider has to know (admin,
                                           auditor)
  PUT    /identity/providers/{kind}        {name?, organisation, client_id,
                                           client_secret?}: set it up or change
                                           it (admin)
  PUT    /identity/providers/{kind}/state  {state: off | test | on} (admin)
  DELETE /identity/providers/{kind}        forget it -> 204; only when it is off
                                           (admin)

kind is entra, google or oidc. organisation is the tenant's ID, the domain, or
the issuer. Every change needs a recent sign-in, and is in the record of
changes. A provider lets nobody in who has no invitation, as long as nobody can
join with it (routes/joining.py).
"""

import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

import tenancy
from identity import access as identity_access
from identity import joining, providers
from routes._shared import body_with_secret, infra_pool

router = APIRouter(prefix="/identity/providers", tags=["identity"])

_reader = identity_access.require_principal("admin", "auditor")
_admin = identity_access.require_principal("admin", recent=True)
_FIELDS = {"name", "organisation", "client_id", "client_secret"}


class _State(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    state: Literal["off", "test", "on"]


def _issuer(request: Request) -> str:
    verifier = getattr(request.app.state, "token_verifier", None)
    if verifier is None:
        raise HTTPException(503, detail="sign-in is not set up on this Coordinator")
    return verifier.issuer


async def _done(work):
    try:
        return await work
    except tenancy.NotFound as e:
        raise HTTPException(404, detail=str(e)) from None
    except tenancy.Invalid as e:
        raise HTTPException(422, detail=str(e)) from None
    except providers.NotNow as e:
        raise HTTPException(409, detail=str(e)) from None
    except providers.Unavailable as e:
        raise HTTPException(503, detail=str(e)) from None


@router.get("")
async def read_providers(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    issuer = _issuer(request)
    web = os.environ.get("NETTRADES_WEB_URL", "").rstrip("/")
    there = await _done(providers.every())
    who = await joining.chosen(infra_pool(request))
    return {
        "providers": [
            {
                **p,
                "joining": who[p["kind"]],
                "can_join": not joining.for_anybody(p["kind"], p["organisation"]),
            }
            for p in there
        ],
        "kinds": [
            {
                "kind": kind,
                "redirect_uri": providers.redirect_uri(issuer, kind),
                "test_address": providers.test_address(web, kind) if web else None,
            }
            for kind in providers.KINDS
        ],
        "may_change": caller.kind != "principal"
        or identity_access.has_role(caller.roles, ("admin",)),
    }


@router.put("/{kind}")
async def save_provider(
    kind: str, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    body = await body_with_secret(request, _FIELDS)
    wrong = [k for k, v in body.items() if not isinstance(v, str)]
    missing = {"organisation", "client_id"} - set(body)
    if wrong or missing:
        names = ", ".join(sorted(missing or wrong))
        raise HTTPException(422, detail=f"a text is needed: {names}")
    return await _done(
        providers.save(
            infra_pool(request),
            kind,
            name=body.get("name", ""),
            org=body["organisation"],
            client_id=body["client_id"],
            client_secret=body.get("client_secret"),
            by=caller.changed_by,
        )
    )


@router.put("/{kind}/state")
async def change_state(
    kind: str,
    body: _State,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    return await _done(
        providers.set_state(
            infra_pool(request),
            _issuer(request),
            kind,
            body.state,
            by=caller.changed_by,
        )
    )


@router.delete("/{kind}", status_code=204)
async def remove_provider(
    kind: str, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    await _done(providers.remove(infra_pool(request), kind, by=caller.changed_by))
