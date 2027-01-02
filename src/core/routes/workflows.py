# -*- coding: utf-8 -*-
# FILE: src/core/routes/workflows.py
"""Workflows that people build without code (#977). assistants.py keeps them,
workflow_format.py says what they are, and workflow_runs.py does them.

  GET    /studio/workflows/steps            the kinds of steps there are, what the
                                            connected systems can be asked, and
                                            examples to begin with
  POST   /studio/workflows/check            {"workflow"}: is it right? Nothing is kept
  GET    /studio/workflows                  one's own, the shared ones and those for
                                            everybody; limit, before
  POST   /studio/workflows                  {"name", "about", "workflow", "shared"}
  GET    /studio/workflows/{id}             everything in it; ?version=3
  PUT    /studio/workflows/{id}             a new version, which waits. "version" is
                                            the one that the change was made from
  POST   /studio/workflows/{id}/publish     {"version": 3}: this one runs from now on
  POST   /studio/workflows/{id}/runs        {"input": {...}, "version"}: begins a run
  GET    /studio/workflow-runs              one's own runs; workflow, limit, before
  GET    /studio/workflow-runs/{run}        what each step gave
  POST   /studio/workflow-runs/{run}/stop

Sharing one, its versions, offering it to everybody and deleting it are done as
for every assistant, under /studio/assistants/{id}.

Only for people who are signed in, in one of their workspaces: the one that
X-NETTRADES-Workspace names.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field

import assistants
import connections
import workflow_examples
import workflow_format
import workflow_runs
from identity import access as identity_access
from routes import studio
from routes._shared import infra_pool
from routes.files import workspace_of

router = APIRouter(prefix="/studio", tags=["studio"])


_done = studio.done


class Definition(studio.Body):
    name: str = Field(max_length=4 * assistants.MAX_NAME)
    about: str = Field("", max_length=4 * assistants.MAX_ABOUT)
    # The steps, as workflow_format.py describes them.
    workflow: dict


class New(Definition):
    shared: studio.Sharing = "private"


class Changed(Definition):
    version: int = Field(ge=1, strict=True)


class Checked(studio.Body):
    workflow: dict


class Begun(studio.Body):
    # What the workflow asks for at the start: a text for each name.
    input: dict[str, str] = Field({}, max_length=workflow_format.MAX_ASKS)
    # A version that isn't published, for its owner to try.
    version: Optional[int] = Field(None, ge=1, strict=True)


@router.get("/workflows/steps")
async def kinds_of_steps(
    request: Request,
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    """What an editor needs to draw every step: the kinds with their fields, and
    what can be asked of the systems that this workspace may use."""
    known, _ = await connections.what_can_be_asked()
    offered = await connections.offered(infra_pool(request), workspace_id=workspace_id)
    about = known.get("capabilities") or {}
    return workflow_format.described() | {
        "systems": [
            {"capability": name, "titles": titles, **(about.get(name) or {})}
            for name, titles in sorted(offered.items())
        ],
        "examples": workflow_examples.EXAMPLES,
    }


@router.post("/workflows/check")
async def check_a_workflow(
    body: Checked, caller: identity_access.Caller = Depends(studio.person)
):
    """Says whether it could be kept, and if not, which step is wrong and why.
    The editor asks while somebody builds."""
    try:
        workflow_format.checked(body.workflow)
    except workflow_format.Invalid as e:
        return {"right": False, "step": e.step, "message": str(e)}
    return {"right": True, "step": "", "message": ""}


@router.get("/workflows")
async def my_workflows(
    request: Request,
    limit: int = Query(50, ge=1, le=assistants.MAX_LIST),
    before: Optional[str] = Query(None, max_length=40),
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    found, following = await _done(
        assistants.page(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            limit=limit,
            before=before,
            workflows=True,
        )
    )
    return {"workflows": found, "next": following}


@router.post("/workflows", status_code=201)
async def build_a_workflow(
    body: New,
    request: Request,
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    made = await _done(
        assistants.create(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            body.model_dump(exclude={"shared"}),
            body.shared,
            by=caller.changed_by,
        )
    )
    return {"assistant_id": made, "version": 1}


@router.get("/workflows/{assistant_id}")
async def one_workflow(
    assistant_id: str,
    request: Request,
    version: Optional[int] = Query(None, ge=1),
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    one = await _done(
        assistants.get(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            version,
        )
    )
    if one["workflow"] is None:
        raise HTTPException(status_code=404, detail="no such workflow")
    return one


@router.put("/workflows/{assistant_id}")
async def change_a_workflow(
    assistant_id: str,
    body: Changed,
    request: Request,
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    """A new version. It can be tried, and runs for everybody once it is
    published."""
    new = await _done(
        assistants.change(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            body.model_dump(exclude={"version"}),
            body.version,
            by=caller.changed_by,
        )
    )
    return {"assistant_id": assistant_id, **new}


@router.post("/workflows/{assistant_id}/publish", status_code=204)
async def publish_a_workflow(
    assistant_id: str,
    body: studio.From,
    request: Request,
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    """This version runs from now on, also an earlier one. Runs that have begun
    keep theirs."""
    await _done(
        assistants.publish(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            body.version,
            by=caller.changed_by,
        )
    )


# -----------------------------------------------------------------------------
# Runs
# -----------------------------------------------------------------------------
@router.post("/workflows/{assistant_id}/runs", status_code=202)
async def begin_a_run(
    assistant_id: str,
    body: Begun,
    request: Request,
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    """It is done in the background, with the rights of the person who begins it."""
    run_id = await _done(
        workflow_runs.begin(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id,
            body.input,
            version=body.version,
        )
    )
    return {"run_id": run_id}


@router.get("/workflow-runs")
async def my_runs(
    request: Request,
    workflow: Optional[str] = Query(None, max_length=40),
    limit: int = Query(50, ge=1, le=workflow_runs.MAX_LIST),
    before: Optional[str] = Query(None, max_length=40),
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    found, following = await _done(
        workflow_runs.page(
            infra_pool(request),
            caller.principal_id,
            workspace_id,
            assistant_id=workflow,
            limit=limit,
            before=before,
        )
    )
    return {"runs": found, "next": following}


@router.get("/workflow-runs/{run_id}")
async def one_run(
    run_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    return await _done(
        workflow_runs.get(
            infra_pool(request), caller.principal_id, workspace_id, run_id
        )
    )


@router.post("/workflow-runs/{run_id}/stop", status_code=204)
async def stop_a_run(
    run_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(studio.person),
    workspace_id: str = Depends(workspace_of),
):
    """It begins no further step."""
    await _done(
        workflow_runs.stop(
            infra_pool(request), caller.principal_id, workspace_id, run_id
        )
    )
