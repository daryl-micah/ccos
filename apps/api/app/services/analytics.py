"""Cross-campaign analytics (PRODUCT.md Phase 6).

Answers: which creators / cities / categories perform best, lowest CPV,
highest ROAS, best campaign, and repeat-collaboration candidates.

Aggregations run in Python over the (small) working set. Per
campaign-influencer we derive spend, revenue, views and a resolved
engagement_rate (manual overrides win), then roll those up by creator,
city, category and campaign.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud import owner_where
from app.models import Campaign, CampaignInfluencer, Deliverable, Influencer, Metric, Post
from app.models.enums import MetricSource
from app.services.reports import _latest_followers


@dataclass
class _CiStats:
    spend: float = 0.0
    revenue: float = 0.0
    views: float = 0.0
    engagement_rate: float | None = None
    engagement_rate_reach: float | None = None
    campaign_id: str = ""
    influencer_id: str = ""


def _roas(spend: float, revenue: float) -> float | None:
    return round(revenue / spend, 4) if spend > 0 else None


def _cpv(spend: float, views: float) -> float | None:
    return round(spend / views, 4) if views > 0 else None


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


async def _ci_stats(
    db: AsyncSession, org_id: str, owner: str | None = None
) -> tuple[dict, dict[str, Influencer], dict[str, Campaign], dict[str, _CiStats]]:
    """Load the org's working set. ``owner`` narrows it to one user's campaigns.

    This is the single chokepoint every ranking below derives from, so
    filtering the campaign set here scopes all of them. Ownership lives only
    on Campaign (see models/campaign.py), hence the filter is applied to
    campaigns and then propagated to their campaign_influencers.
    """
    cis = list(
        await db.scalars(
            select(CampaignInfluencer).where(
                CampaignInfluencer.org_id == org_id,
                CampaignInfluencer.deleted_at.is_(None),
            )
        )
    )
    influencers = {
        str(i.id): i
        for i in await db.scalars(
            select(Influencer).where(Influencer.org_id == org_id, Influencer.deleted_at.is_(None))
        )
    }
    campaigns = {
        str(c.id): c
        for c in await db.scalars(
            select(Campaign).where(
                Campaign.org_id == org_id,
                Campaign.deleted_at.is_(None),
                *owner_where(Campaign, owner),
            )
        )
    }
    if owner is not None:
        cis = [ci for ci in cis if str(ci.campaign_id) in campaigns]
    metrics = list(
        await db.scalars(select(Metric).where(Metric.org_id == org_id, Metric.deleted_at.is_(None)))
    )

    by_ci_name: dict[str, dict[str, list[Metric]]] = defaultdict(lambda: defaultdict(list))
    for m in metrics:
        by_ci_name[str(m.campaign_influencer_id)][m.metric_name].append(m)

    def resolved_rate(rows: list[Metric]) -> float | None:
        if not rows:
            return None
        manual = [m for m in rows if m.source != MetricSource.CALCULATED]
        pool = manual or rows
        return _avg([float(m.metric_value) for m in pool])

    stats: dict[str, _CiStats] = {}
    for ci in cis:
        names = by_ci_name.get(str(ci.id), {})
        stats[str(ci.id)] = _CiStats(
            spend=float(ci.cost) if ci.cost is not None else 0.0,
            revenue=sum(float(m.metric_value) for m in names.get("revenue", [])),
            views=sum(float(m.metric_value) for m in names.get("views", [])),
            engagement_rate=resolved_rate(names.get("engagement_rate", [])),
            engagement_rate_reach=resolved_rate(names.get("engagement_rate_reach", [])),
            campaign_id=str(ci.campaign_id),
            influencer_id=str(ci.influencer_id),
        )
    return cis, influencers, campaigns, stats


@dataclass
class _Agg:
    spend: float = 0.0
    revenue: float = 0.0
    views: float = 0.0
    posts: int = 0
    campaigns: set = field(default_factory=set)
    influencers: set = field(default_factory=set)
    rates: list = field(default_factory=list)
    reach_rates: list = field(default_factory=list)


def _by_creator(cis, stats: dict[str, _CiStats]) -> dict[str, _Agg]:
    """Roll campaign-influencer stats up per creator (rankings + scorecard)."""
    agg: dict[str, _Agg] = defaultdict(_Agg)
    for ci in cis:
        s = stats[str(ci.id)]
        a = agg[s.influencer_id]
        a.spend += s.spend
        a.revenue += s.revenue
        a.views += s.views
        a.campaigns.add(s.campaign_id)
        if s.engagement_rate is not None:
            a.rates.append(s.engagement_rate)
        if s.engagement_rate_reach is not None:
            a.reach_rates.append(s.engagement_rate_reach)
    return agg


def _creator_row(inf_id: str, inf: Influencer | None, a: _Agg) -> dict:
    return {
        "influencer_id": inf_id,
        "name": inf.name if inf else "Unknown",
        "city": inf.city if inf else None,
        "category": inf.category if inf else None,
        "campaigns": len(a.campaigns),
        "spend": round(a.spend, 2),
        "revenue": round(a.revenue, 2),
        "roas": _roas(a.spend, a.revenue),
        "cpv": _cpv(a.spend, a.views),
        "avg_engagement_rate": _avg(a.rates),
        "repeat_candidate": len(a.campaigns) > 1 and (_roas(a.spend, a.revenue) or 0) >= 1,
    }


async def creator_rankings(db: AsyncSession, org_id: str, owner: str | None = None) -> list[dict]:
    cis, influencers, _campaigns, stats = await _ci_stats(db, org_id, owner)
    rows = [
        _creator_row(inf_id, influencers.get(inf_id), a)
        for inf_id, a in _by_creator(cis, stats).items()
    ]
    rows.sort(key=lambda r: (r["roas"] is not None, r["roas"] or 0), reverse=True)
    return rows


async def _group_by(
    db: AsyncSession, org_id: str, key: str, owner: str | None = None
) -> list[dict]:
    cis, influencers, _campaigns, stats = await _ci_stats(db, org_id, owner)
    agg: dict[str, _Agg] = defaultdict(_Agg)
    for ci in cis:
        s = stats[str(ci.id)]
        inf = influencers.get(s.influencer_id)
        bucket = (getattr(inf, key) if inf else None) or "Unknown"
        a = agg[bucket]
        a.spend += s.spend
        a.revenue += s.revenue
        a.views += s.views
        a.influencers.add(s.influencer_id)
        if s.engagement_rate is not None:
            a.rates.append(s.engagement_rate)

    rows = [
        {
            key: bucket,
            "creators": len(a.influencers),
            "spend": round(a.spend, 2),
            "revenue": round(a.revenue, 2),
            "roas": _roas(a.spend, a.revenue),
            "cpv": _cpv(a.spend, a.views),
            "avg_engagement_rate": _avg(a.rates),
        }
        for bucket, a in agg.items()
    ]
    rows.sort(key=lambda r: (r["roas"] is not None, r["roas"] or 0), reverse=True)
    return rows


async def city_rankings(db: AsyncSession, org_id: str, owner: str | None = None) -> list[dict]:
    return await _group_by(db, org_id, "city", owner)


async def category_rankings(db: AsyncSession, org_id: str, owner: str | None = None) -> list[dict]:
    return await _group_by(db, org_id, "category", owner)


async def campaign_rankings(db: AsyncSession, org_id: str, owner: str | None = None) -> list[dict]:
    cis, _influencers, campaigns, stats = await _ci_stats(db, org_id, owner)
    agg: dict[str, _Agg] = defaultdict(_Agg)
    for ci in cis:
        s = stats[str(ci.id)]
        a = agg[s.campaign_id]
        a.spend += s.spend
        a.revenue += s.revenue
        a.views += s.views
        a.influencers.add(s.influencer_id)
        if s.engagement_rate is not None:
            a.rates.append(s.engagement_rate)

    rows = []
    for camp_id, a in agg.items():
        c = campaigns.get(camp_id)
        rows.append(
            {
                "campaign_id": camp_id,
                "name": c.name if c else "Unknown",
                "status": c.status if c else None,
                "creators": len(a.influencers),
                "spend": round(a.spend, 2),
                "revenue": round(a.revenue, 2),
                "roas": _roas(a.spend, a.revenue),
                "avg_engagement_rate": _avg(a.rates),
            }
        )
    rows.sort(key=lambda r: (r["roas"] is not None, r["roas"] or 0), reverse=True)
    return rows


# --- Creator scorecard + rebook flag -----------------------------------------

# Rebook rule v1 thresholds. Guesses; tune once there is enough history.
REBOOK_MIN_CAMPAIGNS = 2
REBOOK_MIN_ROAS = 1.0
REBOOK_MIN_ON_TIME = 0.8


def _median(values: list[float]) -> float | None:
    return round(median(values), 4) if values else None


def rebook_verdict(
    campaigns: int,
    spend: float,
    revenue: float,
    engagement_rate: float | None,
    org_median_er: float | None,
    on_time_rate: float | None,
) -> tuple[str, list[str]]:
    """Return (yes | maybe | no | insufficient_data, human-readable reasons)."""
    if campaigns == 0:
        return "insufficient_data", ["Not part of any campaign yet"]
    missing = [name for name, v in (("spend", spend), ("revenue", revenue)) if v <= 0]
    if missing:
        # Zero revenue almost always means "not tracked", not a real zero.
        return "insufficient_data", [f"No {' or '.join(missing)} recorded"]

    roas = revenue / spend
    roas_ok = roas >= REBOOK_MIN_ROAS
    plural = "s" if campaigns > 1 else ""
    reasons = [
        f"ROAS {roas:.2f} across {campaigns} campaign{plural} "
        f"({'meets' if roas_ok else 'below'} {REBOOK_MIN_ROAS:g})"
    ]
    if campaigns < REBOOK_MIN_CAMPAIGNS:
        # One campaign is too little history for a confident "yes".
        reasons.append(f"Only 1 campaign (need {REBOOK_MIN_CAMPAIGNS} for a yes)")
        return ("maybe" if roas_ok else "no"), reasons
    if not roas_ok:
        return "no", reasons

    missed = 0
    if engagement_rate is None or org_median_er is None:
        missed += 1
        reasons.append("No engagement rate to compare with the org median")
    elif engagement_rate >= org_median_er:
        reasons.append(f"ER {engagement_rate:.2f}% at or above org median {org_median_er:.2f}%")
    else:
        missed += 1
        reasons.append(f"ER {engagement_rate:.2f}% below org median {org_median_er:.2f}%")

    if on_time_rate is None:
        missed += 1
        reasons.append("No deliverable due dates to measure on-time delivery")
    elif on_time_rate >= REBOOK_MIN_ON_TIME:
        reasons.append(f"{on_time_rate:.0%} of deliverables on time")
    else:
        missed += 1
        reasons.append(
            f"Only {on_time_rate:.0%} of deliverables on time (target {REBOOK_MIN_ON_TIME:.0%})"
        )
    return ("yes" if missed == 0 else "maybe"), reasons


def _on_time_rate(deliverables: list[Deliverable], today: date) -> float | None:
    """Share of due deliverables posted by their due date; unposted past-due ones count late."""
    due = [d for d in deliverables if d.due_date and (d.posted_date or d.due_date < today)]
    if not due:
        return None
    on_time = sum(1 for d in due if d.posted_date and d.posted_date <= d.due_date)
    return round(on_time / len(due), 4)


async def creator_scorecard(db: AsyncSession, org_id: str, influencer_id: uuid.UUID) -> dict | None:
    """Cross-campaign scorecard for one creator; None if not in this org."""
    cis, influencers, campaigns, stats = await _ci_stats(db, org_id)
    key = str(influencer_id)
    inf = influencers.get(key)
    if inf is None:
        return None

    org_rows = [_creator_row(i, influencers.get(i), a) for i, a in _by_creator(cis, stats).items()]
    mine = [ci for ci in cis if str(ci.influencer_id) == key and str(ci.campaign_id) in campaigns]
    agg = _by_creator(mine, stats).get(key, _Agg())
    row = _creator_row(key, inf, agg)

    ci_ids = [ci.id for ci in mine] or [uuid.uuid4()]
    deliverables = list(
        await db.scalars(
            select(Deliverable).where(
                Deliverable.org_id == org_id,
                Deliverable.deleted_at.is_(None),
                Deliverable.campaign_influencer_id.in_(ci_ids),
            )
        )
    )
    posts_delivered = await db.scalar(
        select(func.count(Post.id)).where(
            Post.org_id == org_id,
            Post.deleted_at.is_(None),
            Post.campaign_influencer_id.in_(ci_ids),
        )
    )
    followers = (await _latest_followers(db, [inf.id], org_id)).get(inf.id)

    org = {
        "median_roas": _median([r["roas"] for r in org_rows if r["roas"] is not None]),
        "median_engagement_rate": _median(
            [r["avg_engagement_rate"] for r in org_rows if r["avg_engagement_rate"] is not None]
        ),
    }
    on_time = _on_time_rate(deliverables, date.today())
    rebook, reasons = rebook_verdict(
        row["campaigns"],
        agg.spend,
        agg.revenue,
        row["avg_engagement_rate"],
        org["median_engagement_rate"],
        on_time,
    )

    per_campaign = []
    for ci in mine:
        c, s = campaigns[str(ci.campaign_id)], stats[str(ci.id)]
        per_campaign.append(
            {
                "campaign_id": str(c.id),
                "name": c.name,
                "status": ci.status,
                "start_date": c.start_date,
                "end_date": c.end_date,
                "spend": round(s.spend, 2),
                "revenue": round(s.revenue, 2),
                "roas": _roas(s.spend, s.revenue),
                "views": round(s.views, 2),
                "engagement_rate": s.engagement_rate,
            }
        )
    per_campaign.sort(key=lambda r: r["start_date"] or date.min, reverse=True)
    dates = [d for c in per_campaign for d in (c["end_date"], c["start_date"]) if d]

    return {
        **row,
        "views": round(agg.views, 2),
        "avg_engagement_rate_reach": _avg(agg.reach_rates),
        "on_time_rate": on_time,
        "posts_delivered": posts_delivered or 0,
        "posts_committed": sum(d.quantity for d in deliverables),
        "last_collaborated": max(dates) if dates else None,
        "latest_followers": followers,
        "org": org,
        "rebook": rebook,
        "reasons": reasons,
        "per_campaign": per_campaign,
    }
