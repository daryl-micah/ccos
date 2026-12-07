from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import Campaign, CampaignInfluencer, Influencer, Metric, Post
from app.models.enums import MetricSource
from app.services.metric_engine import pick, recompute_for_ci, recompute_post_engagement

ORG = "org_a"


async def _ci(db, cost=1000):
    camp = Campaign(name="c", org_id=ORG)
    inf = Influencer(name="i", org_id=ORG)
    db.add_all([camp, inf])
    await db.flush()
    ci = CampaignInfluencer(campaign_id=camp.id, influencer_id=inf.id, cost=cost, org_id=ORG)
    db.add(ci)
    await db.flush()
    return ci


def _m(name, value, source=MetricSource.MANUAL, **scope):
    return Metric(metric_name=name, metric_value=value, source=source, org_id=ORG, **scope)


async def _calc(db, ci):
    rows = await db.scalars(
        select(Metric).where(
            Metric.campaign_influencer_id == ci.id,
            Metric.source == MetricSource.CALCULATED,
            Metric.deleted_at.is_(None),
        )
    )
    return {m.metric_name: float(m.metric_value) for m in rows}


async def test_derived_kpis_and_upsert(db):
    ci = await _ci(db)
    s = {"campaign_influencer_id": ci.id}
    db.add_all(
        [
            _m("followers", 1000, **s),
            _m("likes", 80, **s),
            _m("comments", 10, **s),
            _m("shares", 10, **s),
            _m("views", 10000, **s),
            _m("impressions", 20000, **s),
            _m("installs", 50, **s),
            _m("revenue", 3000, **s),
        ]
    )
    await db.flush()
    await recompute_for_ci(db, ci, ORG)
    got = await _calc(db, ci)
    assert got["engagement_rate"] == 10.0  # (80+10+10)/1000*100, shares included
    assert got["cpv"] == 0.1
    assert got["cpm"] == 50.0
    assert got["cpa"] == 20.0
    assert got["roas"] == 3.0

    await recompute_for_ci(db, ci, ORG)  # again: updated in place, no duplicates
    n = len(list(await db.scalars(select(Metric).where(Metric.source == MetricSource.CALCULATED))))
    assert n == 5


async def test_manual_overrides_calculated(db):
    ci = await _ci(db)
    s = {"campaign_influencer_id": ci.id}
    db.add_all([_m("views", 10000, **s), _m("cpv", 9.99, **s)])
    await db.flush()
    await recompute_for_ci(db, ci, ORG)
    assert "cpv" not in await _calc(db, ci)
    await recompute_for_ci(db, ci, ORG)
    cpv = list(await db.scalars(select(Metric).where(Metric.metric_name == "cpv")))
    assert [(m.source, float(m.metric_value)) for m in cpv] == [(MetricSource.MANUAL, 9.99)]


async def test_post_engagement_rates(db):
    ci = await _ci(db)
    post = Post(campaign_influencer_id=ci.id, url="https://instagram.com/p/x", org_id=ORG)
    db.add(post)
    await db.flush()
    db.add_all(
        [
            _m("followers", 1000, MetricSource.INSTAGRAM, influencer_id=ci.influencer_id),
            _m("likes", 80, post_id=post.id),
            _m("comments", 10, post_id=post.id),
            _m("shares", 10, post_id=post.id),
            _m("views", 5000, post_id=post.id),
        ]
    )
    await db.flush()
    rates = await recompute_post_engagement(db, post.id, ORG)
    assert float(rates["engagement_rate"].metric_value) == 10.0  # / followers
    assert float(rates["engagement_rate_reach"].metric_value) == 2.0  # / views


@pytest.mark.parametrize(
    ("winner", "older_loser"),
    [
        (MetricSource.MANUAL, MetricSource.INSTAGRAM_API),
        (MetricSource.INSTAGRAM_API, MetricSource.INSTAGRAM),
        (MetricSource.INSTAGRAM, MetricSource.CALCULATED),
        (MetricSource.MANUAL, MetricSource.CALCULATED),
    ],
)
def test_pick_ranks_source_before_recency(winner, older_loser):
    now = datetime.now(UTC)
    rows = [
        Metric(metric_name="likes", metric_value=1, source=winner, captured_at=now),
        # the lower-ranked row is newer, and must still lose
        Metric(
            metric_name="likes",
            metric_value=2,
            source=older_loser,
            captured_at=now + timedelta(hours=1),
        ),
    ]
    assert pick(rows).source == winner
    assert pick([]) is None


async def test_er_uses_api_winner_once_per_post(db):
    ci = await _ci(db)
    post = Post(campaign_influencer_id=ci.id, url="https://instagram.com/p/y", org_id=ORG)
    db.add(post)
    await db.flush()
    later = datetime.now(UTC) + timedelta(hours=1)
    s = {"post_id": post.id, "campaign_influencer_id": ci.id}
    db.add_all(
        [
            _m("followers", 1000, MetricSource.INSTAGRAM_API, influencer_id=ci.influencer_id),
            _m("followers", 10, MetricSource.INSTAGRAM, influencer_id=ci.influencer_id),
            _m("likes", 100, MetricSource.INSTAGRAM_API, **s),
            _m("likes", 1, MetricSource.INSTAGRAM, captured_at=later, **s),
        ]
    )
    await db.flush()
    rates = await recompute_post_engagement(db, post.id, ORG)
    assert float(rates["engagement_rate"].metric_value) == 10.0  # 100 / 1000, API wins both
    await recompute_for_ci(db, ci, ORG)
    assert (await _calc(db, ci))["engagement_rate"] == 10.0  # likes counted once per post


def test_pick_ranks_sheet_below_manual_and_api_above_calculated():
    now = datetime.now(UTC)
    rows = [
        Metric(metric_name="v", metric_value=v, source=s, org_id=ORG, captured_at=now)
        for v, s in [
            (1, MetricSource.CALCULATED),
            (2, MetricSource.SHEET),
            (3, MetricSource.INSTAGRAM_API),
            (4, MetricSource.MANUAL),
        ]
    ]
    assert pick(rows).source == MetricSource.MANUAL
    assert pick(rows[:3]).source == MetricSource.INSTAGRAM_API
    assert pick(rows[:2]).source == MetricSource.SHEET
