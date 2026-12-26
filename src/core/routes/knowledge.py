# -*- coding: utf-8 -*-
# FILE: src/core/routes/knowledge.py
"""What a workspace already knows about a question (#238). knowledge.py does
the work.

  POST /knowledge/search   earlier answers of experts to a similar question

For a signed-in person, in one of their workspaces: the one in the header
X-NETTRADES-Workspace, else the same one as for the chat. The question is in
the body, because addresses are written to logs.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import knowledge
import ratings
from identity import access as identity_access
from routes._shared import infra_pool
from tenancy import names_of

router = APIRouter(tags=["knowledge"])

_caller = identity_access.require_principal()


class SearchBody(BaseModel):
    question: str = Field(max_length=50_000)
    limit: int = Field(3, ge=1, le=knowledge.MAX_FOUND)


@router.post("/knowledge/search")
async def search(
    body: SearchBody,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    """Earlier answers to a similar question, the best first; often none."""
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="a signed-in person has to do this")
    workspace_id = await identity_access.persons_workspace(request)
    pool = infra_pool(request)
    found = await knowledge.search(pool, workspace_id, body.question, limit=body.limit)
    names = await names_of(pool, {f["author"] for f in found})
    ids = [f["source_id"] for f in found]
    said = await ratings.given(pool, caller.principal_id, ids)
    return {
        "found": [
            {
                "source": f["source"],
                "source_id": f["source_id"],
                "question": f["question"],
                "answer": f["answer"],
                "author_name": names.get(f["author"], ""),
                "made_at": f["made_at"],
                "score": f["score"],
                "mine": f["author"] == caller.principal_id,
                "my_rating": said.get(f["source_id"]),
            }
            for f in found
        ]
    }
