import io
from pathlib import Path

from PIL import Image
from sqlalchemy.orm import Session

from app.config import settings
from app.content.captions import summarize
from app.content.images import SIZES, render
from app.content.llm import generate_caption
from app.models import Campaign
from app.repos import campaigns as repo
from app.repos import jobs as jobs_repo
from app.repos import posts as posts_repo
from app.services.errors import NotFound


def create_campaign(
    session: Session, post_id: int, platforms: list[str], brand_name: str | None
) -> Campaign:
    """Generate images and captions for every platform in one transaction; all or nothing."""
    post = posts_repo.get(session, post_id)
    if post is None:
        raise NotFound("post not found")
    source = Image.open(io.BytesIO(post.source_image)) if post.source_image else None
    summary = summarize(post.body)
    media = Path(settings.media_dir)
    media.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    try:
        campaign = repo.add(session, post_id, brand_name)
        for platform in platforms:
            name = f"{campaign.id}_{platform}.png"
            w, h = SIZES[platform]
            entry = repo.add_entry(
                session,
                campaign_id=campaign.id,
                platform=platform,
                caption="",
                image_path=name,
                image_width=w,
                image_height=h,
            )
            entry.caption = generate_caption(
                platform,
                summary,
                entry.id,
                session,
                title=post.title,
                body=post.body,
                url=post.source_url,
                campaign_id=campaign.id,
            )
            written.append(media / name)
            render(platform, source, post.title, brand_name).save(media / name, "PNG")
        session.commit()
    except BaseException:
        session.rollback()
        for f in written:
            f.unlink(missing_ok=True)
        raise
    return get_campaign(session, campaign.id)


def _with_jobs(session: Session, campaigns: list[Campaign]) -> list[Campaign]:
    """Attach `jobs` (newest first) and `cost_micro_usd` for CampaignOut: one query each."""
    by_id: dict[int, list] = {c.id: [] for c in campaigns}
    for job in jobs_repo.for_campaigns(session, list(by_id)) if by_id else []:
        by_id[job.campaign_id].append(job)
    costs = repo.llm_costs(session, list(by_id)) if by_id else {}
    for c in campaigns:
        c.jobs = by_id[c.id]
        c.cost_micro_usd = costs.get(c.id, 0)
    return campaigns


def get_campaign(session: Session, campaign_id: int) -> Campaign:
    campaign = repo.get(session, campaign_id)
    if campaign is None:
        raise NotFound("campaign not found")
    return _with_jobs(session, [campaign])[0]


def list_campaigns(session: Session, post_id: int | None, limit: int) -> list[Campaign]:
    return _with_jobs(session, repo.list_recent(session, post_id, limit))
