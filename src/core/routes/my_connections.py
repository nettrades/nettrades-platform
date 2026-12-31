# -*- coding: utf-8 -*-
# FILE: src/core/routes/my_connections.py
"""A person's own access to the business systems that are asked as each person
(#844). own_access.py does the work.

  GET    /my-connections          {connections}: the systems of this person's
                                  workspaces, and whether they have connected
                                  themselves; never a credential
  PUT    /my-connections/{name}   {api_key, user?, key_ends_on?}: tried first;
                                  422 with the reason when it doesn't work
  DELETE /my-connections/{name}   forget it

For somebody who is signed in, and only for themselves.
"""

from fastapi import APIRouter, Depends, HTTPException, Request

import own_access
from identity import access as identity_access
from routes._shared import body_with_secret, infra_pool
from routes.connections import _NAME, _done

router = APIRouter(prefix="/my-connections", tags=["connections"])

_caller = identity_access.require_principal()
# It gives and takes a secret, as an API key does (#571).
_confirmed = identity_access.require_principal(recent=True)


def _person(caller: identity_access.Caller) -> str:
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="a signed-in person has to do this")
    return caller.principal_id


@router.get("")
async def read(request: Request, caller: identity_access.Caller = Depends(_caller)):
    person, workspaces = _person(caller), request.state.workspaces
    return {
        "connections": await own_access.mine(infra_pool(request), person, workspaces)
    }


@router.put("/{name}", status_code=204)
async def connect(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_confirmed),
):
    person = _person(caller)
    spec = await body_with_secret(request, {"api_key", "user", "key_ends_on"})
    await _done(
        own_access.connect(
            infra_pool(request),
            name,
            spec,
            person=person,
            workspaces=request.state.workspaces,
        )
    )


@router.delete("/{name}", status_code=204)
async def disconnect(
    request: Request,
    name: str = _NAME,
    caller: identity_access.Caller = Depends(_confirmed),
):
    await _done(
        own_access.disconnect(infra_pool(request), name, person=_person(caller))
    )
