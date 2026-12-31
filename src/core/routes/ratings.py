# -*- coding: utf-8 -*-
# FILE: src/core/routes/ratings.py
"""Whether an answer helped (#238), and how a session went (#609). ratings.py
does the work.

  PUT /ratings/answers/{request_id}   an answer of a model that I got; the ID
                                      is the header X-Request-Id of the answer
  PUT /ratings/reviews/{item_id}      an answer of an expert
  GET /ratings/models?days=30         numbers for each model   (administrator)
  GET /ratings/examples?days=90       rated answers with their questions, where
                                      the person allows it     (administrator)
  POST /ratings/session/ask           whether to ask the person now
  GET, PUT /ratings/session           whether they want to be asked
  POST /ratings/sessions              how the session went: bad, fine or good
  GET /ratings/sessions?days=90       for each model and version of the platform
                                                               (administrator)

helpful is true or false; null takes the rating back. All but the numbers is for
a signed-in person. What was asked or answered is never part of a rating. With
"example" the person allows administrators to read both, for this answer.
"""

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

import conversations
import ratings
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/ratings", tags=["ratings"])

_caller = identity_access.require_principal()
_admin = identity_access.require_principal("admin")
_confirmed = identity_access.require_principal("admin", recent=True)


def _person(caller: identity_access.Caller) -> str:
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="a signed-in person has to do this")
    return caller.principal_id


class Example(BaseModel):
    """Where the answer is in the person's own conversations."""

    conversation_id: str = Field(max_length=40)
    number: int = Field(ge=1, le=2**31 - 1)


class AnswerRating(BaseModel):
    helpful: Optional[bool]
    reason: Optional[Literal[ratings.REASONS]] = None
    # Administrators may read this answer and its question. Left out: they may
    # not, also when they could before.
    example: Optional[Example] = None


class ReviewRating(BaseModel):
    helpful: Optional[bool]


class SessionChoice(BaseModel):
    wanted: bool


class SessionRating(BaseModel):
    rating: Literal[ratings.SESSION]
    # The IDs of its answers, from their header X-Request-Id
    requests: list[Annotated[str, Field(pattern=r"^req_[0-9a-f]{32}$")]] = Field(
        min_length=1, max_length=50
    )


@router.put("/answers/{request_id}", status_code=204)
async def rate_answer(
    request_id: str,
    body: AnswerRating,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    """Whether an answer of a model helped, and if not, why. With "example",
    administrators may read this answer and its question; without it, they
    can't, also when they could before."""
    where = body.example and (body.example.conversation_id, body.example.number)
    try:
        await ratings.rate_answer(
            infra_pool(request),
            _person(caller),
            request_id,
            body.helpful,
            body.reason,
            where,
        )
    except ratings.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except ratings.NotOffered as e:
        raise HTTPException(status_code=403, detail=str(e)) from None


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


@router.get("/examples")
async def rated_examples(
    request: Request,
    response: Response,
    days: int = Query(90, ge=1, le=3650),
    workspace_id: Optional[str] = Query(None, max_length=40),
    limit: int = Query(100, ge=1, le=100),
    before: Optional[str] = Query(None, max_length=200),
    caller: identity_access.Caller = Depends(_confirmed),
):
    """Rated answers with their questions, where the person who asked allows
    administrators to read them. They don't say who it was. Each page that is
    read is on record. next: what to send as before to get the page after."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return await ratings.examples(
            infra_pool(request),
            by=_person(caller),
            days=days,
            workspace_id=workspace_id,
            limit=limit,
            before=before,
        )
    except ratings.NotOffered as e:
        raise HTTPException(status_code=403, detail=str(e)) from None
    except conversations.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


@router.post("/session/ask")
async def ask_about_the_session(
    request: Request, caller: identity_access.Caller = Depends(_caller)
):
    """Whether to ask this person now how the session went. It says yes at most
    once in the days that the administrator set."""
    return {"ask": await ratings.may_ask(infra_pool(request), _person(caller))}


@router.get("/session")
async def session_choice(
    request: Request, caller: identity_access.Caller = Depends(_caller)
):
    """Whether this person wants to be asked, and how often people are asked: at
    most once in ask_days days, 0 for never. examples: whether a rating can come
    with its question and answer."""
    return await ratings.session_choice(infra_pool(request), _person(caller))


@router.put("/session")
async def choose_session(
    body: SessionChoice,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    """Turns the question about sessions on or off for this person."""
    who, pool = _person(caller), infra_pool(request)
    await ratings.choose_session(pool, who, body.wanted)
    return await ratings.session_choice(pool, who)


@router.post("/sessions", status_code=204)
async def rate_session(
    body: SessionRating,
    request: Request,
    caller: identity_access.Caller = Depends(_caller),
):
    """How the session with these answers went, after the Coordinator said that
    the person may be asked."""
    try:
        await ratings.rate_session(
            infra_pool(request), _person(caller), body.rating, body.requests
        )
    except ratings.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@router.get("/sessions")
async def rated_sessions(
    request: Request,
    days: int = Query(90, ge=1, le=3650),
    workspace_id: Optional[str] = Query(None, max_length=40),
    caller: identity_access.Caller = Depends(_admin),
):
    """How sessions went, for each model and version of the platform, in one
    workspace or in all. "said" is null for fewer than 5 people."""
    pool = infra_pool(request)
    return {"sessions": await ratings.sessions(pool, days, workspace_id)}
