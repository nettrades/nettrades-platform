# -*- coding: utf-8 -*-
# FILE: src/core/routes/reviews.py
"""Ask an expert in the organisation (#238). reviews.py does the work.

  GET    /review-fields                 the subjects that people can ask about
  GET    /review-fields/overview        also with numbers    (administrator)
  POST   /review-fields                 a new one            (administrator)
  PUT    /review-fields/{id}            its name and text    (administrator)
  DELETE /review-fields/{id}            no more questions    (administrator)
  GET    /review-fields/{id}/reviewers  who answers for it   (administrator)
  PUT    /review-fields/{id}/reviewers/{person}              (administrator)
  DELETE /review-fields/{id}/reviewers/{person}              (administrator)

  POST   /reviews                       ask; the answer says who sees it
  GET    /reviews?list=asked            also: answered, assigned, waiting
  GET    /reviews/me                    a reviewer's own settings
  PUT    /reviews/me
  GET    /reviews/comparisons           which answer of two is better (comparison.py)
  POST   /reviews/comparisons/{model}/{id}
  GET    /reviews/{id}
  POST   /reviews/{id}/claim            take one that waits for somebody
  POST   /reviews/{id}/answer           approve, correct or answer
  POST   /reviews/{id}/pass             somebody else should answer
  POST   /reviews/{id}/withdraw         no answer is needed any more
  PUT    /reviews/{id}/training         consent and objection
  PUT    /reviews/{id}/sharing          whether colleagues may find it
  DELETE /reviews/{id}                  its texts, for good

Everything under /reviews is done by a signed-in person. A service with the
service key is refused there, and application keys don't work.
"""

import datetime as dt
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import comparison
import files
import ratings
import reviews
from identity import access as identity_access
from routes._shared import infra_pool
from tenancy import names_of

router = APIRouter(tags=["reviews"])

_caller = identity_access.require_principal()
_admin = identity_access.require_principal("admin")


async def _person(caller: identity_access.Caller = Depends(_caller)) -> str:
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="a signed-in person has to do this")
    return caller.principal_id


def _refusal(e: reviews.ReviewError) -> HTTPException:
    status = {reviews.NotFound: 404, reviews.NotNow: 409, reviews.Invalid: 422}
    return HTTPException(status_code=status[type(e)], detail=str(e))


# -----------------------------------------------------------------------------
# Subjects
# -----------------------------------------------------------------------------
class FieldBody(BaseModel):
    name: str = Field(max_length=100)
    about: str = Field("", max_length=500)


@router.get("/review-fields")
async def list_fields(
    request: Request, caller: identity_access.Caller = Depends(_caller)
):
    """The subjects that people can ask about."""
    return {"fields": await reviews.fields(infra_pool(request))}


@router.get("/review-fields/overview")
async def fields_overview(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """The subjects, with how many people answer and how many items wait."""
    return {"fields": await reviews.fields(infra_pool(request), with_counts=True)}


@router.post("/review-fields", status_code=201)
async def add_field(
    body: FieldBody, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Make a subject."""
    try:
        return await reviews.add_field(
            infra_pool(request), body.name, body.about, by=caller.changed_by
        )
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.put("/review-fields/{field_id}", status_code=204)
async def change_field(
    field_id: str,
    body: FieldBody,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """Change a subject's name and text."""
    try:
        await reviews.change_field(
            infra_pool(request), field_id, body.name, body.about, by=caller.changed_by
        )
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.delete("/review-fields/{field_id}", status_code=204)
async def retire_field(
    field_id: str, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Take no more questions about it. Open ones are still answered."""
    try:
        await reviews.retire_field(infra_pool(request), field_id, by=caller.changed_by)
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.get("/review-fields/{field_id}/reviewers")
async def list_reviewers(
    field_id: str, request: Request, caller: identity_access.Caller = Depends(_admin)
):
    """Who answers for a subject, and how much they have to do."""
    try:
        return {"reviewers": await reviews.reviewers(infra_pool(request), field_id)}
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.put("/review-fields/{field_id}/reviewers/{principal_id}", status_code=204)
async def add_reviewer(
    field_id: str,
    principal_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """This person answers for the subject; they get the role reviewer."""
    try:
        await reviews.add_reviewer(
            infra_pool(request), field_id, principal_id, by=caller.changed_by
        )
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.delete("/review-fields/{field_id}/reviewers/{principal_id}", status_code=204)
async def remove_reviewer(
    field_id: str,
    principal_id: str,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    """This person no longer answers for the subject."""
    try:
        await reviews.remove_reviewer(
            infra_pool(request), field_id, principal_id, by=caller.changed_by
        )
    except reviews.ReviewError as e:
        raise _refusal(e) from None


# -----------------------------------------------------------------------------
# Questions
# -----------------------------------------------------------------------------
class AskBody(BaseModel):
    field_id: str = Field(max_length=40)
    question: str = Field(max_length=reviews.LIMITS["question"])
    # What the AI answered, and which model it was: to have it checked.
    ai_answer: str = Field("", max_length=reviews.LIMITS["ai_answer"])
    model: str = Field("", max_length=300)
    note: str = Field("", max_length=reviews.LIMITS["note"])
    conversation: str = Field("", max_length=200)
    data_class: Optional[str] = Field(None, max_length=40)
    special_category: bool = False
    training_consent: Optional[bool] = None
    # Whether the members of the workspace may find it once it is answered.
    share: bool = False


class AnswerBody(BaseModel):
    verdict: Literal["approve", "correct", "answer"]
    answer: str = Field("", max_length=reviews.LIMITS["answer"])


class TrainingBody(BaseModel):
    consent: Optional[bool] = None
    objects: bool = False


class SharingBody(BaseModel):
    share: bool


class AvailabilityBody(BaseModel):
    capacity: int = Field(ge=0, le=100, strict=True)
    away_until: Optional[dt.datetime] = None


async def _workspace(request: Request, person: str) -> str:
    named = request.headers.get(identity_access.WORKSPACE_HEADER, "").strip()
    mine = await files.workspaces_of(infra_pool(request), person)
    if named and named not in mine or not mine:
        raise HTTPException(status_code=403, detail="not a member of the workspace")
    if not named and len(mine) > 1:
        raise HTTPException(
            status_code=400,
            detail="name one of your workspaces in the header X-NETTRADES-Workspace",
        )
    return named or mine[0]


async def _named(pool, items: list[dict], person: str) -> list[dict]:
    """With the names of the people, who sees each item now, and whether the
    answer helped this person."""
    people = ("asked_by", "assigned_to", "answered_by")
    names = await names_of(pool, {i[p] for i in items for p in people if i[p]})
    said = await ratings.given(pool, person, [i["item_id"] for i in items])
    out = []
    for i in items:
        i = i | {f"{p}_name": names.get(i[p], "") for p in people}
        i["my_rating"] = said.get(i["item_id"])
        if i["state"] == "waiting":
            i["seen_by"] = f"you and the experts for {i['field']}"
        else:
            other = i["assigned_to_name"] or i["answered_by_name"]
            i["seen_by"] = f"you and {other}" if other else "you"
        if i["asked_by"] != person:
            i["seen_by"] = None
        out.append(i)
    return out


@router.post("/reviews", status_code=201)
async def ask(body: AskBody, request: Request, person: str = Depends(_person)):
    """Ask the experts of a subject."""
    pool = infra_pool(request)
    workspace_id = await _workspace(request, person)
    try:
        item = await reviews.ask(pool, person, workspace_id, **body.model_dump())
    except reviews.ReviewError as e:
        raise _refusal(e) from None
    return (await _named(pool, [item], person))[0]


@router.get("/reviews")
async def list_reviews(
    request: Request,
    which: Literal["asked", "answered", "assigned", "waiting"] = Query(
        "asked", alias="list"
    ),
    limit: int = Query(50, ge=1, le=reviews.MAX_LIST),
    after: Optional[str] = Query(None, max_length=40),
    person: str = Depends(_person),
):
    """What this person asked or answered (the newest first), or has to do and
    can take (the oldest first)."""
    pool = infra_pool(request)
    try:
        items, following = await reviews.page(
            pool, person, which, limit=limit, after=after
        )
    except reviews.ReviewError as e:
        raise _refusal(e) from None
    return {"reviews": await _named(pool, items, person), "next": following}


@router.get("/reviews/me")
async def my_availability(request: Request, person: str = Depends(_person)):
    """A reviewer's own settings, and the subjects they answer for."""
    try:
        return await reviews.availability(infra_pool(request), person)
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.put("/reviews/me")
async def set_my_availability(
    body: AvailabilityBody, request: Request, person: str = Depends(_person)
):
    """How many questions at a time, and until when none are sent."""
    pool = infra_pool(request)
    try:
        await reviews.set_availability(
            pool, person, capacity=body.capacity, away_until=body.away_until
        )
        return await reviews.availability(pool, person)
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.get("/reviews/comparisons")
async def list_comparisons(request: Request, person: str = Depends(_person)):
    """A model has learned from the experts' answers. For questions that this person
    answered: the right answer (theirs), and a and b, one of the new model and one of
    the model in use. Nothing says which is which. left: how many wait."""
    return await comparison.mine(infra_pool(request), person)


class Judgement(BaseModel):
    better: Literal["a", "b", "both", "neither"]


@router.post("/reviews/comparisons/{name}/{item_id}", status_code=204)
async def judge_comparison(
    name: str,
    item_id: str,
    body: Judgement,
    request: Request,
    person: str = Depends(_person),
):
    """Which answer is better: a, b, both (they are equally good) or neither (both
    are wrong). It can't be changed later: the two texts are deleted with it."""
    try:
        await comparison.judge(infra_pool(request), person, name, item_id, body.better)
    except comparison.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


@router.get("/reviews/{item_id}")
async def get_review(item_id: str, request: Request, person: str = Depends(_person)):
    """One question."""
    pool = infra_pool(request)
    try:
        item = await reviews.get(pool, person, item_id)
    except reviews.ReviewError as e:
        raise _refusal(e) from None
    return (await _named(pool, [item], person))[0]


@router.post("/reviews/{item_id}/claim")
async def claim_review(item_id: str, request: Request, person: str = Depends(_person)):
    """Take a question that waits for somebody."""
    pool = infra_pool(request)
    try:
        item = await reviews.claim(pool, person, item_id)
    except reviews.ReviewError as e:
        raise _refusal(e) from None
    return (await _named(pool, [item], person))[0]


@router.post("/reviews/{item_id}/answer")
async def answer_review(
    item_id: str, body: AnswerBody, request: Request, person: str = Depends(_person)
):
    """approve the AI's answer, correct it, or answer the question."""
    pool = infra_pool(request)
    try:
        item = await reviews.answer(pool, person, item_id, body.verdict, body.answer)
    except reviews.ReviewError as e:
        raise _refusal(e) from None
    return (await _named(pool, [item], person))[0]


@router.post("/reviews/{item_id}/pass", status_code=204)
async def pass_review(item_id: str, request: Request, person: str = Depends(_person)):
    """Somebody else should answer; the next one is asked at once."""
    try:
        await reviews.pass_on(infra_pool(request), person, item_id)
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.post("/reviews/{item_id}/withdraw", status_code=204)
async def withdraw_review(
    item_id: str, request: Request, person: str = Depends(_person)
):
    """No answer is needed any more."""
    try:
        await reviews.withdraw(infra_pool(request), person, item_id)
    except reviews.ReviewError as e:
        raise _refusal(e) from None


@router.put("/reviews/{item_id}/training")
async def review_training(
    item_id: str, body: TrainingBody, request: Request, person: str = Depends(_person)
):
    """Whether it may be used for training: only with the consent of who
    asked. An objection, theirs or of who answered, is against every further
    use, so colleagues don't find it any more either."""
    pool = infra_pool(request)
    try:
        item = await reviews.set_training(
            pool, person, item_id, consent=body.consent, objects=body.objects
        )
    except reviews.ReviewError as e:
        raise _refusal(e) from None
    return (await _named(pool, [item], person))[0]


@router.put("/reviews/{item_id}/sharing")
async def review_sharing(
    item_id: str, body: SharingBody, request: Request, person: str = Depends(_person)
):
    """Whether colleagues in the workspace may find a question of one's own,
    with its answer."""
    pool = infra_pool(request)
    try:
        item = await reviews.set_sharing(pool, person, item_id, body.share)
    except reviews.ReviewError as e:
        raise _refusal(e) from None
    return (await _named(pool, [item], person))[0]


@router.delete("/reviews/{item_id}", status_code=204)
async def delete_review(item_id: str, request: Request, person: str = Depends(_person)):
    """Remove the texts of a question of one's own, for good."""
    try:
        await reviews.delete(infra_pool(request), person, item_id)
    except reviews.ReviewError as e:
        raise _refusal(e) from None
