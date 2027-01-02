# -*- coding: utf-8 -*-
# FILE: src/core/routes/mail.py
"""The organisation's mail server (#624). mail.py does the work.

  GET    /mail         the server, never its password; null when there is none.
                       sign_in: whether Keycloak sends with it too
                       (keycloak_mail.state)
  PUT    /mail/server  enter it: {host, port, security, username?, password?,
                       ca?, place, sender, sender_name?, enabled}. It is tried
                       first; 422 with the reason when it doesn't work
  DELETE /mail/server  forget it, and its password
  PUT    /mail/sender  {sender, sender_name, enabled}, without the password
  POST   /mail/test    send a message to the caller's own address

Administrators change and test; operators and auditors read. What a person
gets by e-mail is under /notifications/mail.
"""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

import connection_steps
import keycloak_mail
import mail
import tenancy
from identity import access as identity_access
from routes._shared import body_with_secret, infra_pool
from routes.connections import _done

router = APIRouter(prefix="/mail", tags=["connections"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")
# The mail server has a password, and mail goes out in the sender's name (#571).
_confirmed = identity_access.require_principal("admin", recent=True)
_SERVER = {"host", "port", "security", "username", "password", "ca", "place"}
_SENDER = {"sender", "sender_name", "enabled"}


class _Sender(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sender: str = Field(max_length=254)
    sender_name: str = Field(max_length=100)
    enabled: bool


@router.get("")
async def read_server(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    pool = infra_pool(request)
    server = await mail.server(pool)
    if server:
        names = await tenancy.names_of(pool, [server["changed_by"]])
        server["changed_by_name"] = names.get(server["changed_by"])
        server["problem"] = connection_steps.problem(server["last_test_step"])
    return {
        "server": server,
        "sign_in": await keycloak_mail.state(pool),
        "may_change": caller.kind != "principal"
        or identity_access.has_role(caller.roles, ("admin",)),
    }


@router.put("/server")
async def enter_server(
    request: Request, caller: identity_access.Caller = Depends(_confirmed)
):
    spec = await body_with_secret(request, _SERVER | _SENDER)
    return await _done(
        mail.connect(infra_pool(request), spec, changed_by=caller.changed_by)
    )


@router.delete("/server", status_code=204)
async def forget_server(
    request: Request, caller: identity_access.Caller = Depends(_confirmed)
):
    await _done(mail.remove(infra_pool(request), changed_by=caller.changed_by))


@router.put("/sender")
async def change_sender(
    body: _Sender,
    request: Request,
    caller: identity_access.Caller = Depends(_confirmed),
):
    return await _done(
        mail.change(
            infra_pool(request), body.model_dump(), changed_by=caller.changed_by
        )
    )


@router.post("/test")
async def send_test_message(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    return await _done(
        mail.test(
            infra_pool(request), caller.principal_id, changed_by=caller.changed_by
        )
    )
