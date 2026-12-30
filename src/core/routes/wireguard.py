# -*- coding: utf-8 -*-
# FILE: src/core/routes/wireguard.py
"""The Coordinator's WireGuard peers (#265). They are stored in
nettrades_infra by wireguard_peers.py and managed here.

  GET    /api/wireguard/status       the interface's public settings and
                                     the number of active peers (readers)
  GET    /api/wireguard/users        the peers; ?include_revoked=true adds
                                     the revoked ones (readers)
  POST   /api/wireguard/users        add a peer (admin or operator)
  DELETE /api/wireguard/users/{id}   revoke a peer (admin or operator)
  GET    /api/wireguard/peers.conf   the [Peer] sections, for whoever applies
                                     them by hand; ?network=computers for the
                                     second network (admin or operator)
  GET    /api/wireguard/screen       the administrator's page (#626): the peers
                                     with their last contact, how the interface
                                     on the server is; ?q= looks for a name or
                                     an address (readers)
  GET    /api/wireguard/owners       who a new peer can be for: people and
                                     NODEs, by ?q= (admin or operator)

There are two networks: "people" for the devices of those who administer the
server, and "computers" for NODEs and GPU workers, while the setting
wireguard.computers is on.

scripts/wireguard-console.py on the server applies the peers within a minute;
it doesn't come this way (server_console.py).

Readers are the admin, operator and auditor roles. Every route declares
identity.access.require_principal, so a signed-in principal with one of the
route's roles, or the service key, may call it; an application key never
may. Change records name the caller.

No route takes or returns a private key: a device makes its own key pair and
sends only the public key.
"""

import logging
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

import tenancy
import wireguard_peers
from identity import access as identity_access

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/wireguard", tags=["wireguard"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_operator = identity_access.require_principal("admin", "operator")
# Letting a device in, or out, needs a recent sign-in (#571).
_confirmed = identity_access.require_principal("admin", "operator", recent=True)


def _pool(request: Request):
    """The nettrades_infra pool, or 503 while the database is not up."""
    pools = getattr(request.app.state, "db", None)
    pool = pools.infra if pools is not None else None
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="nettrades_infra is not available yet",
        )
    return pool


def _server_info(report: Optional[dict]) -> dict:
    """The interface's public settings. A wrong NETTRADES_WG_* setting is
    the operator's to fix, so it answers 500 with the reason."""
    try:
        wireguard_peers.computers_info(report)
        return wireguard_peers.server_info(report)
    except wireguard_peers.Invalid as e:
        logger.error("WireGuard settings: %s", e)
        raise HTTPException(status_code=500, detail=str(e)) from None


class PeerRequest(BaseModel):
    """A new peer: a person's device (principal_id) or a NODE (node_key),
    exactly one of the two."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    public_key: str = Field(min_length=44, max_length=44)
    principal_id: Optional[str] = None
    node_key: Optional[str] = None
    allowed_ips: Optional[List[str]] = Field(default=None, min_length=1, max_length=16)
    # None: a NODE goes into the network for computers when there is one.
    network: Optional[Literal["people", "computers"]] = None


@router.get("/status")
async def wireguard_status(request: Request, caller=Depends(_reader)):
    pool = _pool(request)
    info = _server_info(await wireguard_peers.last_report(pool))
    peers = await wireguard_peers.list_peers(pool)
    return {"status": "ok", **info, "peers": len(peers)}


@router.get("/users")
async def wireguard_list_users(
    request: Request, include_revoked: bool = False, caller=Depends(_reader)
):
    peers = await wireguard_peers.list_peers(
        _pool(request), include_revoked=include_revoked
    )
    return {"users": [wireguard_peers.public(p) for p in peers], "count": len(peers)}


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def wireguard_create_user(
    req: PeerRequest,
    request: Request,
    caller: identity_access.Caller = Depends(_confirmed),
):
    report = await wireguard_peers.last_report(_pool(request))
    _server_info(report)
    try:
        row = await wireguard_peers.add_peer(
            _pool(request),
            name=req.name,
            public_key=req.public_key,
            principal_id=req.principal_id,
            node_key=req.node_key,
            allowed_ips=req.allowed_ips,
            network=req.network,
            changed_by=caller.changed_by,
        )
    except (wireguard_peers.Invalid, tenancy.Invalid) as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except wireguard_peers.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except wireguard_peers.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    # The peer and what the device needs to set up its own side.
    info = wireguard_peers.info_of(row["address"], report)
    return {**wireguard_peers.public(row), "server": info}


@router.delete("/users/{peer_id}")
async def wireguard_revoke_user(
    peer_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_confirmed),
):
    try:
        row = await wireguard_peers.revoke_peer(
            _pool(request), peer_id, changed_by=caller.changed_by
        )
    except (wireguard_peers.NotFound, tenancy.Invalid):
        raise HTTPException(status_code=404, detail="no such WireGuard peer") from None
    return wireguard_peers.public(row)


@router.get("/peers.conf", response_class=PlainTextResponse)
async def wireguard_peers_conf(
    request: Request,
    network: Literal["people", "computers"] = "people",
    caller=Depends(_operator),
):
    return PlainTextResponse(
        await wireguard_peers.render_peers(_pool(request), network),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/screen")
async def wireguard_screen(
    request: Request,
    q: str = Query("", max_length=200),
    caller: identity_access.Caller = Depends(_reader),
):
    pool = _pool(request)
    _server_info(await wireguard_peers.last_report(pool))  # or why it can't be
    allowed = caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin", "operator")
    )
    return {
        **await wireguard_peers.screen(pool, q),
        "may_change": allowed,
        # The network for computers is a setting: PUT /settings/wireguard.computers
        "may_switch": caller.kind != "principal"
        or identity_access.has_role(caller.roles, ("admin",)),
    }


@router.get("/owners")
async def wireguard_owners(
    request: Request, q: str = Query("", max_length=200), caller=Depends(_operator)
):
    return {"owners": await wireguard_peers.owners(_pool(request), q)}
