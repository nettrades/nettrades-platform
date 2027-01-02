# =============================================================================
# FILE: src/core/routes/training.py
# PURPOSE:
#   /training: training a model with the organisation's own examples (#945), for
#   the administration's screen (launcher/training-admin.js). For
#   administrators; operators and auditors may look. Nobody gets the text of the
#   examples back: it holds what people wrote.
#   What it does: src/core/training.py.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import learning
import model_record
import training
import training_examples
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/training", tags=["training"])

_reader = identity_access.require_principal("admin", "operator", "auditor")
_admin = identity_access.require_principal("admin")


class TrainingOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: str = Field(max_length=20)
    name: Optional[str] = Field(default=None, max_length=100)
    model: Optional[str] = Field(default=None, max_length=100)
    examples: Optional[str] = Field(default=None, max_length=40)
    epochs: Optional[int] = None
    batch: Optional[int] = None
    rank: Optional[int] = None
    length: Optional[int] = None
    rate: Optional[float] = Field(default=None, allow_inf_nan=False)
    on_processor: bool = False
    stop_model: bool = False


class NewExamples(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=400)
    text: str = Field(max_length=training.MAX_TEXT)
    # Has to be said, also when it is null: nobody gets a model by an oversight.
    workspace_id: Optional[str] = Field(max_length=40)


async def _said(request: Request, caller: identity_access.Caller) -> dict:
    allowed = caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )
    shown = await training.overview(infra_pool(request), allowed)
    return {**shown, "may_change": allowed}


async def _done(work):
    try:
        return await work
    except training.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except training.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


@router.get("")
async def read_training(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """Whether a model can be trained on the server, the files of examples, the
    trainings and how far they are, and what the last order did."""
    return await _said(request, caller)


@router.post("/orders", status_code=202)
async def order(
    request: Request,
    body: TrainingOrder,
    caller: identity_access.Caller = Depends(_admin),
):
    """An order for the server's next visit, within a minute. install and
    uninstall need nothing more; start a name, a model of the list and the id of a
    file of examples; go_on, delete, offer and folder the name of a training; stop ends what
    is going on and keeps the last checkpoint. offer puts the result among the
    models of the server, for this server and for clusters; folder puts it there as
    the folder that NVIDIA Dynamo, vLLM and SGLang load. stop_model: the server's own model makes room while it
    trains, and nobody gets answers from it until the end."""
    said = body.model_dump(exclude={"what"}, exclude_none=True)
    work = training.ask(
        infra_pool(request), body.what, said, changed_by=caller.changed_by
    )
    await _done(work)
    return await _said(request, caller)


@router.delete("/orders")
async def take_back(request: Request, caller: identity_access.Caller = Depends(_admin)):
    """Takes an order back that the server hasn't come for."""
    await _done(training.take_back(infra_pool(request), changed_by=caller.changed_by))
    return await _said(request, caller)


@router.post("/examples", status_code=201)
async def add_examples(
    request: Request,
    body: NewExamples,
    caller: identity_access.Caller = Depends(_admin),
):
    """A file of examples, one in each line: {"messages": [{"role": "user",
    "content": "..."}, {"role": "assistant", "content": "..."}]}. Lines that seem
    to hold a key, a password, an e-mail address or a number of a person aren't
    stored. Names of people aren't found: read the file first. workspace_id: whose
    people may use a model that learns from it, as it can repeat the examples; null:
    everybody in the organisation."""
    pool = infra_pool(request)
    added = await _done(
        training.add_examples(
            pool, body.name, body.text, body.workspace_id, added_by=caller.changed_by
        )
    )
    return {**await _said(request, caller), "added": added}


@router.get("/records/{name}")
async def read_record(
    name: str, request: Request, _: identity_access.Caller = Depends(_reader)
):
    """What a trained model is, as a page to keep, in Markdown: what it was made from,
    what was kept out, how it compares, who did what, and what the organisation has
    to answer itself. Also after the training was deleted. No texts of people."""
    known = training_examples.is_name(name)
    text = await model_record.page(infra_pool(request), name) if known else None
    if text is None:
        raise HTTPException(status_code=404, detail="no model was trained by this name")
    return {"name": name, "markdown": text}


class ExpertAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: str = Field(max_length=40)
    name: str = Field(max_length=400)
    agreed: bool = False


@router.get("/experts")
async def expert_answers(
    request: Request, caller: identity_access.Caller = Depends(_reader)
):
    """The workspaces with answers of experts that a model may learn from, and how
    many. Numbers only. on: whether the setting learning.experts is on."""
    return await _done(learning.workspaces(infra_pool(request)))


@router.post("/experts", status_code=201)
async def add_expert_answers(
    request: Request,
    body: ExpertAnswers,
    caller: identity_access.Caller = Depends(_admin),
):
    """A set of examples from the answers of experts in one workspace, where
    everybody concerned allows it. agreed: the administrator confirms that everybody
    in the workspace may know these answers; only they can ask the new model. Some
    questions are kept back to ask the model afterwards (kept_back). left_out says
    what isn't used: private (it looks like a key or a number of a person), twice,
    long, one_person (more than 100 questions of one person)."""
    pool, by = infra_pool(request), caller.changed_by
    added = await _done(
        training.add_set(
            pool, body.workspace_id, body.name, agreed=body.agreed, added_by=by
        )
    )
    return {**await _said(request, caller), "added": added}


@router.delete("/examples/{key}")
async def delete_examples(
    request: Request, key: str, caller: identity_access.Caller = Depends(_admin)
):
    """Deletes a file of examples. A training that used it keeps its own copy until
    it is deleted too, and a model that learned from it knows it still."""
    work = training.delete_examples(
        infra_pool(request), key, deleted_by=caller.changed_by
    )
    if not await _done(work):
        raise HTTPException(status_code=404, detail="there is no such file")
    return await _said(request, caller)
