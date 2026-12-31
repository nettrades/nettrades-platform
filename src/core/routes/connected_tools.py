# -*- coding: utf-8 -*-
# FILE: src/core/routes/connected_tools.py
"""The connected business systems for the model on a person's computer (#829).
connected_tools.py does the work.

  GET  /connected-tools   {tools}: what the person may ask in their workspace,
                          each with the parameters that it takes. With
                          ?changes=true also the tools that propose a change:
                          those go to /connected-changes
  POST /connected-tools   ask: {tool, arguments} -> {text, systems, failed,
                          records}

For somebody who is signed in, in one of their workspaces: the one in the
header X-NETTRADES-Workspace, else the same one as for the chat. 403 until an
administrator allows it for people's computers, and 503 while an administrator
has stopped all agents.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import agent_stop
import connected_tools
import connections
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/connected-tools", tags=["connections"])

_caller = identity_access.require_principal()


class _Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str = Field(max_length=100)
    arguments: dict = Field(default_factory=dict)


async def _done(work):
    try:
        return await work
    except connected_tools.NotAllowed:
        raise HTTPException(
            status_code=403,
            detail="your administrator hasn't allowed the connected systems on"
            " people's computers",
        ) from None
    except connected_tools.NoSuchTool:
        raise HTTPException(
            status_code=404, detail="no connected system answers this for you"
        ) from None
    except (connections.Invalid, connections.Refused) as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except (connections.ConnectionProblem, agent_stop.Stopped) as e:
        raise HTTPException(status_code=503, detail=str(e)) from None


async def _workspace(request: Request, caller: identity_access.Caller) -> str:
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="a signed-in person has to do this")
    return await identity_access.persons_workspace(request)


@router.get("")
async def offered(
    request: Request,
    changes: bool = False,
    caller: identity_access.Caller = Depends(_caller),
):
    workspace_id = await _workspace(request, caller)
    work = connected_tools.offered(
        infra_pool(request), workspace_id, to_change=changes
    )
    return {"tools": await _done(work)}


@router.post("")
async def ask(
    body: _Question,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    workspace_id = await _workspace(request, caller)
    return await _done(
        connected_tools.use(
            infra_pool(request),
            body.tool,
            body.arguments,
            workspace_id=workspace_id,
            person=caller.principal_id,
        )
    )
