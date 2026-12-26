# -*- coding: utf-8 -*-
# FILE: src/core/routes/ratings.py
"""Whether an answer helped (#238). ratings.py does the work.

  PUT /ratings/answers/{request_id}   an answer of a model that I got; the ID
                                      is the header X-Request-Id of the answer
  PUT /ratings/reviews/{item_id}      an answer of an expert
  GET /ratings/models?days=30         numbers for each model   (administrator)

helpful is true or false; null takes the rating back. The first two are for a
signed-in person. What was asked or answered is never part of a rating.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

import ratings
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/ratings", tags=["ratings"])

_caller = identity_access.require_principal()
_admin = identity_access.require_principal("admin")


def _person(caller: identity_access.Caller) -> str:
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="a signed-in person has to do this")
    return caller.principal_id


class AnswerRating(BaseModel):
    helpful: Optional[bool]
    reason: Optional[Literal[ratings.REASONS]] = None


class ReviewRating(BaseModel):
    helpful: Optional[bool]


@router.put("/answers/{request_id}", status_code=204)
async def rate_answer(
    request_id: str,
    body: AnswerRating,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    """Whether an answer of a model helped, and if not, why."""
    try:
        await ratings.rate_answer(
            infra_pool(request), _person(caller), request_id, body.helpful, body.reason
        )
    except ratings.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@router.put("/reviews/{item_id}", status_code=204)
async def rate_review(
    item_id: str,
    body: ReviewRating,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    """Whether an answer of an expert helped."""
    try:
        await ratings.rate_expert(
            infra_pool(request), _person(caller), item_id, body.helpful
        )
    except ratings.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@router.get("/models")
async def rated_models(
    request: Request,
    days: int = Query(30, ge=1, le=3650),
    caller: identity_access.Caller = Depends(_admin),
):
    """How often the answers of each model helped."""
    return {"models": await ratings.models(infra_pool(request), days)}
