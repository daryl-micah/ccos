import io
from datetime import UTC, datetime

from openpyxl import load_workbook

from app.models import Agency, Campaign, CampaignInfluencer, Deliverable, Influencer, Metric, Post
from tests.conftest import ORG_B

API = "/api/v1"
ORG = "org_a"
EVIL = '=HYPERLINK("http://x","y")'


async def seed(db) -> Campaign:
    """One campaign: an agency creator with a live post, and a WIP creator with no post."""
    camp = Campaign(name="Summer Launch", brand="Acme", org_id=ORG)
    agency = Agency(name="Talent Co", org_id=ORG)
    a = Influencer(name="राज, Kumar", instagram_username="raj", city="Pune", org_id=ORG)
    b = Influencer(name=EVIL, org_id=ORG)
    db.add_all([camp, agency, a, b])
    await db.flush()
    ci_a = CampaignInfluencer(
        campaign_id=camp.id, influencer_id=a.id, agency_id=agency.id, cost=1000, org_id=ORG
    )
    ci_b = CampaignInfluencer(campaign_id=camp.id, influencer_id=b.id, cost=500, org_id=ORG)
    db.add_all([ci_a, ci_b])
    await db.flush()
    deliv = Deliverable(campaign_influencer_id=ci_a.id, type="reel", org_id=ORG)
    db.add(deliv)
    await db.flush()
    post = Post(
        campaign_influencer_id=ci_a.id,
        deliverable_id=deliv.id,
        url="https://instagram.com/p/1",
        posted_at=datetime(2026, 5, 1, 10, tzinfo=UTC),
        org_id=ORG,
    )
    db.add(post)
    await db.flush()
    s = {"campaign_influencer_id": ci_a.id, "org_id": ORG, "source": "manual"}
    db.add_all(
        [
            Metric(metric_name="views", metric_value=2000, post_id=post.id, **s),
            Metric(metric_name="likes", metric_value=150, post_id=post.id, **s),
            Metric(metric_name="revenue", metric_value=3000, **s),
            Metric(
                metric_name="followers",
                metric_value=12000,
                influencer_id=a.id,
                org_id=ORG,
                source="manual",
            ),
        ]
    )
    await db.commit()
    return camp


def xlsx_cells(content: bytes) -> list[list]:
    ws = load_workbook(io.BytesIO(content)).active
    return [ws.title, *[list(r) for r in ws.iter_rows(values_only=True)]]


# Captured from the pre-refactor builders: the row layer must not change xlsx output.
GOLDEN_FIRST_ROWS = {
    "creators": [
        "Creators",
        "Summer_Launch_creators.xlsx",
        ["Creator", "Instagram", "Closed by", "Contact", "City", "Category", "Status", "Cost"],
        ["राज, Kumar", "raj", "Talent Co", None, "Pune", None, "planned", 1000],
    ],
    "posts": [
        "Posts",
        "Summer_Launch_posts.xlsx",
        ["Posted at", "Creator", "Instagram", "Platform", "Live link", "Deliverable", "Likes"],
        [
            "2026-05-01 10:00:00+00:00",
            "राज, Kumar",
            "raj",
            "instagram",
            "https://instagram.com/p/1",
            "reel",
            150,
        ],
    ],
    "poa": [
        "POA - Supply",
        "Summer_Launch_poa.xlsx",
        ["Live Month", "Platform", "Content Type", "Agency Name", "Creator Name"],
        ["2026-05-01", "instagram", "reel", "Talent Co", "राज, Kumar"],
    ],
    "tracker": [
        "Tracker",
        "campaigns_tracker.xlsx",
        ["Campaign", "Brand", "Status", "Budget", "Start", "End", "Creators", "Posts", "Spend"],
        ["Summer Launch", "Acme", "draft", None, None, None, 2, 1, 1500],
    ],
}


def _url(kind, camp):
    return "/export/tracker" if kind == "tracker" else f"/export/campaigns/{camp.id}/{kind}"


async def test_xlsx_output_unchanged(client, db):
    camp = await seed(db)
    for kind, (tab, filename, headers, first) in GOLDEN_FIRST_ROWS.items():
        r = await client.get(API + _url(kind, camp))
        assert r.status_code == 200, (kind, r.text)
        assert r.headers["content-disposition"].endswith(filename)
        cells = xlsx_cells(r.content)
        assert cells[0] == tab
        assert cells[1][: len(headers)] == headers
        assert cells[2][: len(first)] == first


async def test_csv_bom_escaping_and_utf8(client, db):
    camp = await seed(db)
    r = await client.get(f"{API}/export/campaigns/{camp.id}/creators", params={"format": "csv"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"].endswith("Summer_Launch_creators.csv")
    assert r.content.startswith("﻿".encode())
    text = r.content.decode("utf-8-sig")
    assert '"राज, Kumar",raj,Talent Co' in text  # comma quoted, Hindi intact
    assert "'=HYPERLINK" in text  # formula neutralised
    assert ",=" not in text and "\n=" not in text


async def test_csv_every_kind_and_404_cross_org(client, db, as_org):
    camp = await seed(db)
    for kind in GOLDEN_FIRST_ROWS:
        r = await client.get(API + _url(kind, camp), params={"format": "csv"})
        assert r.status_code == 200, kind
    as_org(ORG_B)
    r = await client.get(f"{API}/export/campaigns/{camp.id}/posts", params={"format": "csv"})
    assert r.status_code == 404
    assert (await client.get(f"{API}/export/tracker", params={"format": "pdf"})).status_code == 422
