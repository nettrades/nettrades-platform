# -*- coding: utf-8 -*-
# FILE: src/core/routes/applications.py
"""The other applications of the platform, with the same sign-in and the
rights that people have in NETTRADES (#841, ADR-034).

  GET /identity/applications/grafana   what the person who signs in is there

An application signs people in through Keycloak and then asks here, with the
person's token, what they may do in it. Keycloak knows no roles of ours. The
token names the application as its audience, so it opens this route and no
other, and no other token opens this one. Without a role that the table names
the person has no access: 403.

Grafana's own administrator (GRAFANA_PASSWORD) stays, for when Keycloak or the
Coordinator is away."""

from fastapi import APIRouter, Depends, HTTPException, Request

import tenancy
from identity import access as identity_access

router = APIRouter(prefix="/identity/applications", tags=["identity"])

# NETTRADES role -> Grafana role, the strongest first.
GRAFANA_ROLES = (
    ("owner", "Admin"),
    ("admin", "Admin"),
    ("operator", "Viewer"),
    ("auditor", "Viewer"),
)

_grafana = identity_access.require_principal(verifier_of="grafana_token_verifier")


@router.get("/grafana")
async def grafana(request: Request, caller: identity_access.Caller = Depends(_grafana)):
    """Who this is in Grafana, for its sign-in (GF_AUTH_GENERIC_OAUTH_API_URL)."""
    if caller.kind != "principal":
        raise HTTPException(status_code=403, detail="this is for people")
    role = next((there for here, there in GRAFANA_ROLES if here in caller.roles), None)
    if role is None:
        raise HTTPException(status_code=403, detail="this needs another role")
    names = await tenancy.names_of(request.app.state.db.infra, [caller.principal_id])
    return {
        "sub": caller.principal_id,
        "login": caller.principal_id,
        "name": names.get(caller.principal_id) or caller.principal_id,
        # Grafana wants an address. The real one is none of its business.
        "email": f"{caller.principal_id}@nettrades.invalid",
        "role": role,
    }
