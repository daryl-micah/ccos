"""Background jobs: Instagram/YouTube snapshot sync and derived-metric
recompute.

No task queue — these run in-process. ``collect_all_instagram`` is invoked via
FastAPI ``BackgroundTasks`` from the "Sync Now" button
(app/api/routes/instagram.py) and all jobs are invocable from the command
line (app/cli.py) for Heroku Scheduler's daily run.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.models import CampaignInfluencer, Influencer, InstagramConnection
from app.models.enums import InstagramConnectionStatus
from app.services import instagram, instagram_api, youtube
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


def _active_connections(org_id: str | None = None):
    stmt = select(InstagramConnection.id).where(
        InstagramConnection.status == InstagramConnectionStatus.ACTIVE,
        InstagramConnection.deleted_at.is_(None),
    )
    return stmt if org_id is None else stmt.where(InstagramConnection.org_id == org_id)


async def collect_all_instagram(org_id: str | None = None) -> dict:
    """Snapshot Instagram stats; one org if ``org_id`` is given, else all (trusted callers).

    Creators with an active official connection are synced via the Graph API
    (when ``instagram_official_enabled``); the rest are scraped only while
    ``instagram_scrape_fallback_enabled``.
    """
    synced = failed = skipped = 0
    result: dict = {}
    if settings.instagram_official_enabled:
        result["official"] = await sync_instagram_api(org_id)
    async with _engine_session() as session:
        stmt = select(Influencer.id, Influencer.instagram_username).where(
            Influencer.instagram_username.is_not(None),
            Influencer.deleted_at.is_(None),
        )
        if org_id is not None:
            stmt = stmt.where(Influencer.org_id == org_id)
        async with session() as db:
            targets = [(i, _normalize_handle(u)) for i, u in (await db.execute(stmt)).all()]
            official: set = set()
            if settings.instagram_official_enabled:
                official = set(
                    await db.scalars(
                        select(InstagramConnection.influencer_id).where(
                            InstagramConnection.id.in_(_active_connections(org_id))
                        )
                    )
                )
        for inf_id, handle in targets:
            if not handle:
                continue
            if inf_id in official or not settings.instagram_scrape_fallback_enabled:
                skipped += 1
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
    return {"synced": synced, "failed": failed, "skipped": skipped, **result}


# Small fan-out across connections; each connection's calls stay serial.
API_CONCURRENCY = 3


async def _each_connection(work, org_id: str | None = None) -> dict:
    """Run ``work(db, conn, http)`` per active connection, one short session
    each. Token error 190 marks the connection expired; throttling or other
    errors are recorded and retried on the next run."""
    counts = {"synced": 0, "failed": 0, "expired": 0, "rate_limited": 0}
    if not settings.instagram_official_enabled:
        return {**counts, "disabled": True}
    async with _engine_session() as session, instagram_api.http_client() as http:
        async with session() as db:
            ids = list(await db.scalars(_active_connections(org_id)))
        sem = asyncio.Semaphore(API_CONCURRENCY)

        async def mark(conn_id, **values) -> None:
            async with session() as db:
                await db.execute(
                    update(InstagramConnection)
                    .where(InstagramConnection.id == conn_id)
                    .values(**values)
                )
                await db.commit()

        async def one(conn_id) -> None:
            async with sem:
                try:
                    async with session() as db:
                        await work(db, await db.get(InstagramConnection, conn_id), http)
                        await db.commit()
                    counts["synced"] += 1
                except instagram_api.TokenInvalidError as exc:
                    counts["expired"] += 1
                    await mark(
                        conn_id, status=InstagramConnectionStatus.EXPIRED, last_error=str(exc)
                    )
                except instagram_api.RateLimitedError as exc:
                    counts["rate_limited"] += 1
                    await mark(conn_id, last_error=f"rate limited: {exc}")
                except Exception as exc:
                    log.exception("instagram api job failed for connection %s", conn_id)
                    counts["failed"] += 1
                    await mark(conn_id, last_error=type(exc).__name__)

        await asyncio.gather(*(one(i) for i in ids))
    return counts


async def sync_instagram_api(org_id: str | None = None) -> dict:
    """Account + post insights for every connected creator."""
    return await _each_connection(instagram_api.sync_connection, org_id)


async def refresh_instagram_tokens() -> dict:
    """Refresh tokens expiring within ``REFRESH_WINDOW``; error 190 -> expired."""
    return await _each_connection(instagram_api.refresh_connection)


async def capture_instagram_stories() -> dict:
    """Snapshot live stories; run every 1-2h since stories vanish after 24h."""
    return await _each_connection(instagram_api.capture_stories)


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
