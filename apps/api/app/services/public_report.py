"""Read-only campaign report for a share link (``/r/<token>``).

Reads stored metrics only; never recomputes. Every query is scoped by the
link's own ``org_id`` + ``campaign_id``, never by anything in the request.
"""

from collections import defaultdict

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clerk
from app.models import Metric, ShareLink
from app.models.enums import MetricSource
from app.schemas.public_report import PublicCampaign, PublicCreator, PublicPost, PublicReport
from app.services.reports import _aggregate, _latest_followers, load_campaign_data

# Metrics a client may see. No revenue/roas/cpa/acquisitions: commercially
# sensitive, opt-in later.
PUBLIC_METRICS = [
    "reach",
    "views",
    "impressions",
    "likes",
    "comments",
    "shares",
    "saves",
    "engagement_rate",
    "engagement_rate_reach",
    "cpv",
    "cpm",
]
_RATES = {"engagement_rate", "engagement_rate_reach", "cpv", "cpm"}
_RANK = {MetricSource.MANUAL: 0, MetricSource.CALCULATED: 1}


def _pick(rows: list[Metric]) -> Metric:
    """Manual > calculated > collected; newest within a tier."""
    return min(rows, key=lambda m: (_RANK.get(m.source, 2), -m.captured_at.timestamp()))


def _post_values(rows: list[Metric]) -> dict[str, float]:
    by_name: dict[str, list[Metric]] = defaultdict(list)
    for m in rows:
        if m.metric_name in PUBLIC_METRICS:
            by_name[m.metric_name].append(m)
    return {n: round(float(_pick(ms).metric_value), 4) for n, ms in by_name.items()}


def _creator_values(ci_rows: list[Metric], post_vals: list[dict[str, float]]) -> dict[str, float]:
    """Mirror of the campaign page's getCiMetric, deduped per post by precedence.

    A CI-level manual/collected value wins; else counts sum and rates average
    across posts; else a CI-level calculated value.
    """
    by_name: dict[str, list[Metric]] = defaultdict(list)
    for m in ci_rows:
        if m.metric_name in PUBLIC_METRICS:
            by_name[m.metric_name].append(m)
    out: dict[str, float] = {}
    for name in PUBLIC_METRICS:
        ci = _pick(by_name[name]) if by_name[name] else None
        from_posts = [pv[name] for pv in post_vals if name in pv]
        if ci is not None and (ci.source != MetricSource.CALCULATED or not from_posts):
            out[name] = round(float(ci.metric_value), 4)
        elif from_posts:
            out[name] = _aggregate(from_posts, name)
    return out


async def build_public_report(db: AsyncSession, link: ShareLink) -> PublicReport | None:
    data = await load_campaign_data(db, link.campaign_id, link.org_id)
    if data is None:
        return None

    posts_by_ci = defaultdict(list)
    for p in data.posts:
        posts_by_ci[p.campaign_influencer_id].append(p)
    ci_metrics = defaultdict(list)
    post_metrics = defaultdict(list)
    for m in data.metrics:
        if m.post_id:
            post_metrics[m.post_id].append(m)
        else:
            ci_metrics[m.campaign_influencer_id].append(m)
    followers = await _latest_followers(db, [ci.influencer_id for ci in data.cis], link.org_id)

    creators: list[PublicCreator] = []
    posts: list[PublicPost] = []
    for idx, ci in enumerate(data.cis):
        inf = data.influencers.get(ci.influencer_id)
        ci_posts = sorted(posts_by_ci[ci.id], key=lambda p: (p.posted_at is None, p.posted_at or 0))
        post_vals = [_post_values(post_metrics[p.id]) for p in ci_posts]
        handle, platform = None, None
        if inf and inf.instagram_username:
            handle, platform = inf.instagram_username, "instagram"
        elif inf and inf.youtube_channel:
            handle, platform = inf.youtube_channel, "youtube"
        creators.append(
            PublicCreator(
                name=inf.name if inf else "Unknown",
                handle=handle,
                platform=platform,
                followers=followers.get(ci.influencer_id),
                city=inf.city if inf else None,
                status=ci.status,
                metrics=_creator_values(ci_metrics[ci.id], post_vals),
            )
        )
        posts += [
            PublicPost(
                creator_index=idx,
                url=p.url,
                platform=p.platform,
                posted_at=p.posted_at,
                metrics=vals,
            )
            for p, vals in zip(ci_posts, post_vals, strict=True)
        ]

    totals = {}
    for name in PUBLIC_METRICS:
        values = [c.metrics[name] for c in creators if name in c.metrics]
        if values:
            totals[name] = _aggregate(values, name)

    org = await clerk.get_organization(link.org_id) or {}
    c = data.campaign
    return PublicReport(
        agency_name=org.get("name"),
        agency_logo_url=org.get("image_url"),
        campaign=PublicCampaign(
            name=c.name,
            brand=c.brand,
            objective=c.objective,
            status=c.status,
            start_date=c.start_date,
            end_date=c.end_date,
        ),
        totals=totals,
        creators=creators,
        posts=posts,
    )
