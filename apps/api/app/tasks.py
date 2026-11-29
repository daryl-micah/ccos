"""Background jobs: Instagram/YouTube snapshot sync and derived-metric
recompute.

No task queue — these run in-process. ``collect_all_instagram`` is invoked via
FastAPI ``BackgroundTasks`` from the "Sync Now" button
(app/api/routes/instagram.py) and all jobs are invocable from the command
line (app/cli.py) for Heroku Scheduler's daily run.
"""

import logging
from contextlib import asynccontextmanager

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.models import CampaignInfluencer, Influencer
from app.services import instagram, youtube
from app.services.metric_engine import recompute_for_ci

log = logging.getLogger(__name__)


def _normalize_handle(username: str | None) -> str:
    return (username or "").lstrip("@").strip("/").split("/")[-1]


@asynccontextmanager
async def _engine_session():
    """Own engine per job (may run outside request scope); disposed on exit.

    Yields a session factory; each unit of work opens its own session so one
    failure can't poison the rest of the batch.
    """
    engine = create_async_engine(
        settings.database_url, pool_pre_ping=True, connect_args=settings.db_connect_args
    )
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def collect_all_instagram(org_id: str | None = None) -> dict:
    """Snapshot Instagram stats; one org if ``org_id`` is given, else all (trusted callers)."""
    synced = failed = 0
    async with _engine_session() as session:
        stmt = select(Influencer.id, Influencer.instagram_username).where(
            Influencer.instagram_username.is_not(None),
            Influencer.deleted_at.is_(None),
        )
        if org_id is not None:
            stmt = stmt.where(Influencer.org_id == org_id)
        async with session() as db:
            targets = [(i, _normalize_handle(u)) for i, u in (await db.execute(stmt)).all()]
        for inf_id, handle in targets:
            if not handle:
                continue
            try:
                async with session() as db:
                    inf = await db.get(Influencer, inf_id)
                    profile = instagram.fetch_profile(handle)
                    await instagram.store_profile_metrics(db, inf, profile)
                    await db.commit()
                synced += 1
            except Exception:
                log.exception("instagram sync failed for influencer %s", inf_id)
                failed += 1
    return {"synced": synced, "failed": failed}


async def collect_all_youtube() -> dict:
    """Snapshot every influencer's YouTube stats."""
    synced = failed = 0
    async with _engine_session() as session:
        async with session() as db:
            targets = [
                (i, cid or ch)
                for i, cid, ch in (
                    await db.execute(
                        select(
                            Influencer.id, Influencer.youtube_channel_id, Influencer.youtube_channel
                        ).where(
                            Influencer.deleted_at.is_(None),
                            (
                                Influencer.youtube_channel_id.is_not(None)
                                | Influencer.youtube_channel.is_not(None)
                            ),
                        )
                    )
                ).all()
            ]
        for inf_id, identifier in targets:
            if not identifier:
                continue
            try:
                async with session() as db:
                    inf = await db.get(Influencer, inf_id)
                    channel = await youtube.fetch_channel(
                        identifier, settings.youtube_recent_video_limit
                    )
                    await youtube.store_channel_metrics(db, inf, channel)
                    await db.commit()
                synced += 1
            except Exception:
                log.exception("youtube sync failed for influencer %s", inf_id)
                failed += 1
    return {"synced": synced, "failed": failed}


async def recompute_all_metrics() -> dict:
    """Recompute derived KPIs for every campaign-influencer."""
    updated = failed = 0
    async with _engine_session() as session:
        async with session() as db:
            ci_ids = list(
                await db.scalars(
                    select(CampaignInfluencer.id).where(CampaignInfluencer.deleted_at.is_(None))
                )
            )
        for ci_id in ci_ids:
            try:
                async with session() as db:
                    ci = await db.get(CampaignInfluencer, ci_id)
                    updated += len(await recompute_for_ci(db, ci, ci.org_id))
                    await db.commit()
            except Exception:
                log.exception("recompute failed for campaign_influencer %s", ci_id)
                failed += 1
    return {"updated": updated, "failed": failed}
