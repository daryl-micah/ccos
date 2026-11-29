import io
from datetime import date, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import func

from app.models import Campaign, CampaignInfluencer, Deliverable, Influencer, Metric
from app.models.enums import MetricSource
from app.services.analytics import _on_time_rate, rebook_verdict
from tests.conftest import ORG_B

API = "/api/v1"
ORG = "org_a"


@pytest.mark.parametrize(
    ("args", "verdict", "reason"),
    [
        ((0, 0, 0, None, None, None), "insufficient_data", "Not part of any campaign"),
        ((2, 0, 500, 5, 4, 1), "insufficient_data", "No spend recorded"),
        ((2, 1000, 0, 5, 4, 1), "insufficient_data", "No revenue recorded"),
        ((1, 1000, 2000, 5, 4, 1), "maybe", "Only 1 campaign"),
        ((1, 1000, 500, 5, 4, 1), "no", "below 1"),
        ((3, 1000, 500, 9, 4, 1), "no", "ROAS 0.50 across 3 campaigns (below 1)"),
        ((2, 1000, 2000, 5, 4, 0.8), "yes", "80% of deliverables on time"),
        ((2, 1000, 2000, 3, 4, 1), "maybe", "below org median"),
        ((2, 1000, 2000, 5, 4, 0.5), "maybe", "Only 50% of deliverables on time"),
        ((2, 1000, 2000, None, 4, 1), "maybe", "No engagement rate"),
        ((2, 1000, 2000, 5, 4, None), "maybe", "No deliverable due dates"),
    ],
)
def test_rebook_rule(args, verdict, reason):
    got, reasons = rebook_verdict(*args)
    assert got == verdict
    assert any(reason in r for r in reasons), reasons


def test_on_time_rate():
    today = date(2026, 6, 10)
    d = lambda due, posted=None: Deliverable(type="reel", due_date=due, posted_date=posted)  # noqa: E731
    assert _on_time_rate([], today) is None
    assert _on_time_rate([d(None, today)], today) is None  # no due date: not measurable
    assert _on_time_rate([d(today + timedelta(days=3))], today) is None  # not due yet
    late_unposted = d(today - timedelta(days=1))
    on_time = d(today, today - timedelta(days=1))
    late = d(today - timedelta(days=5), today)
    assert _on_time_rate([late_unposted, on_time, late], today) == round(1 / 3, 4)


def _m(ci, name, value, source=MetricSource.MANUAL):
    return Metric(
        campaign_influencer_id=ci.id,
        metric_name=name,
        metric_value=value,
        source=source,
        org_id=ORG,
    )


async def _seed(db):
    """Star: 2 live campaigns (ROAS 2, ER 6 via manual override, on time) + 1 deleted."""
    star = Influencer(name="Star", org_id=ORG)
    other = Influencer(name="Other", org_id=ORG)
    empty = Influencer(name="Empty", org_id=ORG)
    c1 = Campaign(name="Diwali", org_id=ORG, start_date=date(2026, 10, 1))
    c2 = Campaign(name="Holi", org_id=ORG, start_date=date(2026, 3, 1), end_date=date(2026, 3, 20))
    gone = Campaign(name="Gone", org_id=ORG, deleted_at=func.now())
    db.add_all([star, other, empty, c1, c2, gone])
    await db.flush()
    ci1 = CampaignInfluencer(campaign_id=c1.id, influencer_id=star.id, cost=1000, org_id=ORG)
    ci2 = CampaignInfluencer(campaign_id=c2.id, influencer_id=star.id, cost=1000, org_id=ORG)
    ci_gone = CampaignInfluencer(campaign_id=gone.id, influencer_id=star.id, cost=9e5, org_id=ORG)
    ci_other = CampaignInfluencer(campaign_id=c1.id, influencer_id=other.id, cost=1000, org_id=ORG)
    db.add_all([ci1, ci2, ci_gone, ci_other])
    await db.flush()
    db.add_all(
        [
            _m(ci1, "revenue", 2000),
            _m(ci2, "revenue", 2000),
            _m(ci1, "views", 10000),
            _m(ci1, "engagement_rate", 1, MetricSource.CALCULATED),
            _m(ci1, "engagement_rate", 6),  # manual wins over calculated
            _m(ci2, "engagement_rate", 6),
            _m(ci2, "engagement_rate_reach", 3),
            _m(ci_other, "revenue", 500),
            _m(ci_other, "engagement_rate", 2),
            Deliverable(
                campaign_influencer_id=ci1.id,
                type="reel",
                quantity=2,
                due_date=date(2026, 10, 5),
                posted_date=date(2026, 10, 4),
                org_id=ORG,
            ),
        ]
    )
    await db.commit()
    return star, other, empty


async def test_scorecard_endpoint(client, db, as_org):
    star, other, empty = await _seed(db)

    r = await client.get(f"{API}/analytics/creators/{star.id}/scorecard")
    assert r.status_code == 200, r.text
    sc = r.json()
    assert sc["campaigns"] == 2  # soft-deleted campaign excluded
    assert sc["spend"] == 2000
    assert sc["roas"] == 2.0
    assert sc["avg_engagement_rate"] == 6.0
    assert sc["avg_engagement_rate_reach"] == 3.0
    assert sc["on_time_rate"] == 1.0
    assert sc["posts_committed"] == 2
    assert sc["last_collaborated"] == "2026-10-01"
    assert sc["org"]["median_engagement_rate"] == 4.0  # median of creators 6 and 2
    assert [c["name"] for c in sc["per_campaign"]] == ["Diwali", "Holi"]
    assert sc["rebook"] == "yes", sc["reasons"]

    r = await client.get(f"{API}/analytics/creators/{other.id}/scorecard")
    assert r.json()["rebook"] == "no"  # 1 campaign, ROAS 0.5

    r = await client.get(f"{API}/analytics/creators/{empty.id}/scorecard")
    assert r.json()["rebook"] == "insufficient_data"
    assert r.json()["roas"] is None

    r = await client.get(f"{API}/export/creators/{star.id}/scorecard")
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Scorecard", "Campaigns"]
    assert wb["Scorecard"]["B3"].value == "yes"  # row 1 header, row 2 creator
    assert wb["Campaigns"].max_row == 3  # header + 2 campaigns

    # /analytics creator rankings still served by the shared reducer.
    rows = {c["name"]: c for c in (await client.get(f"{API}/analytics/creators")).json()}
    assert rows["Other"] | {"influencer_id": None} == {
        "influencer_id": None,
        "name": "Other",
        "city": None,
        "category": None,
        "campaigns": 1,
        "spend": 1000.0,
        "revenue": 500.0,
        "roas": 0.5,
        "cpv": None,
        "avg_engagement_rate": 2.0,
        "repeat_candidate": False,
    }

    as_org(ORG_B)
    assert (await client.get(f"{API}/analytics/creators/{star.id}/scorecard")).status_code == 404
    assert (await client.get(f"{API}/export/creators/{star.id}/scorecard")).status_code == 404
