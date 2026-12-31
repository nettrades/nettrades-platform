# -*- coding: utf-8 -*-
# FILE: src/core/routes/projects.py
"""Projects inside a workspace (#281). projects.py does the work, and says who
may do what.

  GET    /projects                       the person's own, the newest first;
                                         ?limit=1..100, ?before= for the next page
  POST   /projects                       {"name", "about", "instructions"}
  GET    /projects/without-manager       for administrators: those that nobody
                                         manages any more
  GET    /projects/{id}                  everything that it says
  PUT    /projects/{id}                  the same fields, and "version": the one
                                         that the change was made from
  DELETE /projects/{id}                  with its documents
  GET    /projects/{id}/members
  GET    /projects/{id}/people?text=     people of the workspace to add
  PUT    /projects/{id}/members/{who}    {"role": "member"} or "manager"
  DELETE /projects/{id}/members/{who}    take somebody out, or leave

Only for people who are signed in, in one of their workspaces: the one that
X-NETTRADES-Workspace names. The documents of a project are in routes/files.py
and routes/documents.py, its chats in routes/conversations.py. To somebody who
isn't in a project it doesn't exist: 404.
"""

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

import files
import projects
from identity import access as identity_access
from routes._shared import infra_pool
from routes.files import workspace_of

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])

_caller = identity_access.require_principal()


def person(
    caller: identity_access.Caller = Depends(_caller),
) -> identity_access.Caller:
    if caller.kind != "principal":
        raise HTTPException(
            status_code=403, detail="only a person who is signed in has projects"
        )
    return caller


def _administers(caller: identity_access.Caller) -> bool:
    return identity_access.has_role(caller.roles, ("admin",))


# What projects.py raises, and the answer to it. The messages are safe to show.
_REFUSALS = {
    projects.NotFound: 404,
    projects.NotAllowed: 403,
    projects.Conflict: 409,
    projects.Invalid: 422,
}


async def _done(work):
    """What the work gives, or the answer for what it raised."""
    try:
        return await work
    except tuple(_REFUSALS) as e:
        raise HTTPException(status_code=_REFUSALS[type(e)], detail=str(e)) from None
    except files.file_store.Damaged as e:
        _logger.error("a project can't be read: %s", e)
        raise HTTPException(status_code=500, detail=str(e)) from None
    except Exception as e:
        # The reason can hold what a person wrote: its kind is enough here.
        _logger.error("the projects: %s", type(e).__name__)
        raise HTTPException(
            status_code=503, detail="the projects can't be used right now"
        ) from None


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Project(_Body):
    # Longer than allowed is refused by projects.py with a message that says how
    # long it may be. These limits only keep a request small.
    name: str = Field(max_length=4 * projects.MAX_NAME)
    about: str = Field("", max_length=4 * projects.MAX_ABOUT)
    # What the model is told in every chat of the project.
    instructions: str = Field("", max_length=2 * projects.MAX_INSTRUCTIONS)


class Changed(Project):
    version: int = Field(ge=1, strict=True)


class Role(_Body):
    role: Literal["member", "manager"]


@router.get("")
async def my_projects(
    request: Request,
    limit: int = Query(50, ge=1, le=projects.MAX_LIST),
    before: Optional[str] = Query(None, max_length=40),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """The projects that the person is in, the newest first. next goes into
    before for the next page."""
    found, following = await _done(
        projects.page(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            limit=limit,
            before=before,
        )
    )
    return {"projects": found, "next": following}


@router.post("", status_code=201)
async def new_project(
    body: Project,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Whoever makes a project manages it."""
    made = await _done(
        projects.create(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            body.model_dump(),
            by=caller.changed_by,
        )
    )
    return {"project_id": made, "version": 1}


@router.get("/without-manager")
async def projects_without_a_manager(
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """For an administrator, who can name a manager for them or delete them. The
    name and the number of members, and nothing that is in them."""
    if not _administers(caller):
        raise HTTPException(status_code=403, detail="only for administrators")
    found = await _done(projects.without_manager(infra_pool(request), workspace_id))
    return {"projects": found}


@router.get("/{project_id}")
async def one_project(
    project_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    return await _done(
        projects.get(infra_pool(request), caller.principal_id, workspace_id, project_id)
    )


@router.put("/{project_id}")
async def change_a_project(
    project_id: str,
    body: Changed,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """All of what it says. 409 when somebody changed it since version."""
    new = await _done(
        projects.change(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            project_id,
            body.model_dump(exclude={"version"}),
            body.version,
            by=caller.changed_by,
        )
    )
    return {"project_id": project_id, "version": new}


@router.delete("/{project_id}", status_code=204)
async def delete_a_project(
    project_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """With its documents. The chats stay with the people they belong to."""
    await _done(
        projects.delete(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            project_id,
            administrator=_administers(caller),
            by=caller.changed_by,
        )
    )


@router.get("/{project_id}/members")
async def members_of_a_project(
    project_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    found = await _done(
        projects.members(
            infra_pool(request), caller.principal_id, workspace_id, project_id
        )
    )
    return {"members": found}


@router.get("/{project_id}/people")
async def people_to_add(
    project_id: str,
    request: Request,
    text: str = Query("", max_length=200),
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """For a manager: people of the workspace who aren't in the project yet and
    have this text in their name, the first 20."""
    found = await _done(
        projects.people(
            infra_pool(request), caller.principal_id, workspace_id, project_id, text
        )
    )
    return {"people": found}


@router.put("/{project_id}/members/{who}", status_code=204)
async def put_a_member(
    project_id: str,
    who: str,
    body: Role,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """Add somebody of the workspace, or give a member another role."""
    await _done(
        projects.put_member(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            project_id,
            who,
            body.role,
            administrator=_administers(caller),
            by=caller.changed_by,
        )
    )


@router.delete("/{project_id}/members/{who}", status_code=204)
async def take_out_a_member(
    project_id: str,
    who: str,
    request: Request,
    caller: identity_access.Caller = Depends(person),
    workspace_id: str = Depends(workspace_of),
):
    """A manager takes somebody out; everybody can leave. What they added to the
    project stays."""
    await _done(
        projects.remove_member(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            project_id,
            who,
            by=caller.changed_by,
        )
    )
