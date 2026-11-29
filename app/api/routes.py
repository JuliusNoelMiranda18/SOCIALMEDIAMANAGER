from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.api.schemas import (
    AdvanceTimeIn,
    CampaignIn,
    CampaignOut,
    JobOut,
    PgId,
    PostIn,
    PostOut,
    ScheduleIn,
)
from app.db import get_session
from app.services import campaigns, jobs, posts, webhooks
from app.services.errors import Conflict, InvalidInput, NotFound

router = APIRouter()
dev_router = APIRouter()  # included by app.main only when DEV_ENDPOINTS=true
Db = Annotated[Session, Depends(get_session)]
CampaignId = Annotated[PgId, Path()]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.post("/posts", status_code=201, response_model=PostOut)
def create_post(data: PostIn, session: Db):
    try:
        return posts.create_post(session, data.title, data.body, data.source_url, data.image_b64)
    except InvalidInput as e:
        raise HTTPException(422, str(e)) from e


@router.get("/posts", response_model=list[PostOut])
def list_posts(session: Db, limit: Limit = 50):
    return posts.list_posts(session, limit)


@router.post("/campaigns", status_code=201, response_model=CampaignOut)
def create_campaign(data: CampaignIn, session: Db):
    try:
        return campaigns.create_campaign(session, data.post_id, data.platforms, data.brand_name)
    except NotFound as e:
        raise HTTPException(404, str(e)) from e


@router.get("/campaigns", response_model=list[CampaignOut])
def list_campaigns(session: Db, post_id: Annotated[PgId | None, Query()] = None, limit: Limit = 50):
    return campaigns.list_campaigns(session, post_id, limit)


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: CampaignId, session: Db):
    try:
        return campaigns.get_campaign(session, campaign_id)
    except NotFound as e:
        raise HTTPException(404, str(e)) from e


def _enqueue(session: Session, campaign_id: int, run_at):
    try:
        return jobs.schedule_campaign(session, campaign_id, run_at)
    except NotFound as e:
        raise HTTPException(404, str(e)) from e
    except Conflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/campaigns/{campaign_id}/publish", status_code=202, response_model=JobOut)
def publish_campaign(campaign_id: CampaignId, session: Db):
    return _enqueue(session, campaign_id, None)  # due now; the worker publishes it


@router.post("/campaigns/{campaign_id}/schedule", status_code=202, response_model=JobOut)
def schedule_campaign(campaign_id: CampaignId, data: ScheduleIn, session: Db):
    return _enqueue(session, campaign_id, data.run_at)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: Annotated[PgId, Path()], session: Db):
    try:
        return jobs.get_job(session, job_id)
    except NotFound as e:
        raise HTTPException(404, str(e)) from e


@router.post("/webhook/social-delivery")
async def social_delivery(
    request: Request,
    session: Db,
    x_timestamp: Annotated[str | None, Header()] = None,
    x_signature: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    raw = await request.body()  # verified as raw bytes before any JSON parsing
    try:
        result = await run_in_threadpool(webhooks.handle, session, raw, x_timestamp, x_signature)
    except InvalidInput as e:
        raise HTTPException(400, str(e)) from e
    return {"result": result}


@dev_router.post("/_dev/advance-time")
def advance_time(data: AdvanceTimeIn, session: Db) -> dict[str, int]:
    return {"shifted": jobs.advance_time(session, data.seconds)}
