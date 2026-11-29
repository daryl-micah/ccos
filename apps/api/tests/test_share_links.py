import re
from datetime import UTC, datetime, timedelta

import pytest
from alembic.config import Config
from sqlalchemy import select, update

from alembic import command
from app.api.routes import public_reports
from app.core import clerk
from app.core.auth import get_tenant
from app.main import app
from app.models import Campaign, CampaignInfluencer, Influencer, Metric, Post, ShareLink
from app.models.enums import MetricSource
from app.services.public_report import PUBLIC_METRICS
from tests.conftest import ORG_B, ROOT

API = "/api/v1"
PUB = f"{API}/public/reports"
SENTINELS = ["SENTINEL_NOTES", "SENTINEL_OWNER", "777777", "888888", "sentinel@x.com", "org_a"]
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    public_reports._hits.clear()

    async def fake_org(org_id):
        return {"name": f"Agency {org_id[-1].upper()}", "image_url": "https://img.clerk.com/l.png"}

    monkeypatch.setattr(clerk, "get_organization", fake_org)


async def _campaign(db, org, name, creator):
    c = Campaign(
        org_id=org,
        name=name,
        brand="Brand",
        budget=777777,
        notes="SENTINEL_NOTES",
        owner_user_id="SENTINEL_OWNER",
    )
    inf = Influencer(
        org_id=org,
        name=creator,
        instagram_username=f"{creator.lower()}_ig",
        email="sentinel@x.com",
        notes="SENTINEL_NOTES",
    )
    db.add_all([c, inf])
    await db.flush()
    ci = CampaignInfluencer(
        org_id=org, campaign_id=c.id, influencer_id=inf.id, cost=888888, remarks="SENTINEL_NOTES"
    )
    db.add(ci)
    await db.flush()
    post = Post(
        org_id=org, campaign_influencer_id=ci.id, url=f"https://ig/{name}", notes="SENTINEL_NOTES"
    )
    db.add(post)
    await db.flush()

    def m(name, value, source=MetricSource.INSTAGRAM, **scope):
        return Metric(org_id=org, metric_name=name, metric_value=value, source=source, **scope)

    db.add_all(
        [
            m("likes", 100, campaign_influencer_id=ci.id, post_id=post.id),
            m("likes", 150, MetricSource.MANUAL, campaign_influencer_id=ci.id, post_id=post.id),
            m("views", 1000, campaign_influencer_id=ci.id, post_id=post.id),
            m("cpv", 0.5, MetricSource.CALCULATED, campaign_influencer_id=ci.id),
            m("revenue", 999, MetricSource.MANUAL, campaign_influencer_id=ci.id),
            m("followers", 5000, influencer_id=inf.id),
        ]
    )
    await db.commit()
    return c


@pytest.fixture
async def seeded(db):
    x = await _campaign(db, "org_a", "Xcamp", "Xcreator")
    await _campaign(db, "org_a", "Ycamp", "Ycreator")
    z = await _campaign(db, "org_b", "Zcamp", "Zcreator")
    return x, z


async def _share(client, campaign, **body):
    r = await client.post(f"{API}/campaigns/{campaign.id}/share-links", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _token(created):
    return created["url"].removeprefix("/r/")


def _keys(obj):
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


def _headers_ok(r):
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["referrer-policy"] == "no-referrer"


async def test_report_is_allowlisted_and_scoped(client, db, seeded):
    x, _ = seeded
    created = await _share(client, x, label="Client")
    token = _token(created)

    row = await db.scalar(select(ShareLink).where(ShareLink.id == created["id"]))
    assert row.token_hash != token and len(row.token_hash) == 64
    listed = (await client.get(f"{API}/campaigns/{x.id}/share-links")).json()
    assert token not in str(listed) and row.token_hash not in str(listed)
    assert "url" not in listed[0] and listed[0]["has_pin"] is False

    meta = await client.get(f"{PUB}/{token}")
    assert meta.status_code == 200
    assert meta.json() == {
        "requires_pin": False,
        "agency_name": "Agency A",
        "agency_logo_url": "https://img.clerk.com/l.png",
    }
    _headers_ok(meta)

    r = await client.post(f"{PUB}/{token}", json={})
    assert r.status_code == 200, r.text
    _headers_ok(r)
    body = r.json()
    assert body["campaign"]["name"] == "Xcamp"
    assert [c["name"] for c in body["creators"]] == ["Xcreator"]
    creator = body["creators"][0]
    assert creator["followers"] == 5000 and creator["handle"] == "xcreator_ig"
    # Manual post-level likes beat the Instagram row; totals roll up from it.
    assert creator["metrics"]["likes"] == 150 and body["totals"]["likes"] == 150
    assert body["posts"][0]["metrics"] == {"likes": 150, "views": 1000}
    assert body["totals"]["cpv"] == 0.5

    allowed = {
        *("agency_name", "agency_logo_url", "campaign", "totals", "creators", "posts"),
        *("name", "brand", "objective", "status", "start_date", "end_date"),
        *("handle", "platform", "followers", "city", "metrics", "creator_index", "url"),
        "posted_at",
        *PUBLIC_METRICS,
    }
    assert _keys(body) <= allowed
    text = r.text
    for s in [*SENTINELS, "Ycamp", "Ycreator", "Zcamp", "revenue", "manual", "instagram_"]:
        assert s not in text
    assert not UUID_RE.search(text)
    assert token not in text


async def test_dead_links_all_look_unknown(client, db, seeded):
    x, _ = seeded
    revoked, expired, deleted, live = [await _share(client, x) for _ in range(4)]

    assert (await client.delete(f"{API}/share-links/{revoked['id']}")).status_code == 204
    listed = (await client.get(f"{API}/campaigns/{x.id}/share-links")).json()
    assert [link["id"] for link in listed if link["revoked_at"]] == [revoked["id"]]

    past = datetime.now(UTC) - timedelta(minutes=1)
    for link, col in ((expired, "expires_at"), (deleted, "deleted_at")):
        await db.execute(update(ShareLink).where(ShareLink.id == link["id"]).values({col: past}))
    await db.commit()
    tokens = [_token(link) for link in (revoked, expired, deleted)]

    live = _token(live)
    assert (await client.post(f"{PUB}/{live}")).status_code == 200
    await client.delete(f"{API}/campaigns/{x.id}")  # soft-deletes the campaign

    for token in [*tokens, live, "unknown-token"]:
        for r in (await client.get(f"{PUB}/{token}"), await client.post(f"{PUB}/{token}")):
            assert r.status_code == 404 and r.json() == {"detail": "Not found"}, token
            _headers_ok(r)


async def test_pin_lockout(client, db, seeded, monkeypatch):
    x, _ = seeded
    created = await _share(client, x, pin="4321")
    assert created["has_pin"] is True
    token = _token(created)
    assert (await client.get(f"{PUB}/{token}")).json()["requires_pin"] is True

    seen = []
    r = await client.post(f"{PUB}/{token}")
    assert r.status_code == 401
    _headers_ok(r)
    seen.append(r)
    for _ in range(3):
        seen.append(r := await client.post(f"{PUB}/{token}", json={"pin": "0000"}))
        assert r.status_code == 401

    # Counter survived the 401s (committed before responding).
    db.expire_all()
    row = await db.scalar(select(ShareLink).where(ShareLink.id == created["id"]))
    assert row.pin_failed_count == 4

    seen.append(r := await client.post(f"{PUB}/{token}", json={"pin": "0000"}))
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    seen.append(r := await client.post(f"{PUB}/{token}", json={"pin": "4321"}))
    assert r.status_code == 429
    _headers_ok(r)

    later = datetime.now(UTC) + timedelta(minutes=16)
    monkeypatch.setattr(public_reports, "_now", lambda: later)
    seen.append(r := await client.post(f"{PUB}/{token}", json={"pin": "4321"}))
    assert r.status_code == 200
    db.expire_all()
    row = await db.scalar(select(ShareLink).where(ShareLink.id == created["id"]))
    assert row.pin_failed_count == 0 and row.pin_locked_until is None
    assert row.pin_hash and "4321" not in row.pin_hash
    assert all("4321" not in s.text for s in seen)


async def test_pin_must_be_digits(client, seeded):
    x, _ = seeded
    r = await client.post(f"{API}/campaigns/{x.id}/share-links", json={"pin": "12ab"})
    assert r.status_code == 422


async def test_owner_routes_are_org_scoped(client, as_org, seeded):
    x, z = seeded
    link = await _share(client, x)

    as_org(ORG_B)
    assert (await client.get(f"{API}/campaigns/{x.id}/share-links")).status_code == 404
    assert (await client.post(f"{API}/campaigns/{x.id}/share-links", json={})).status_code == 404
    assert (await client.delete(f"{API}/share-links/{link['id']}")).status_code == 404
    z_link = await _share(client, z)
    body = (await client.post(f"{PUB}/{_token(z_link)}")).json()
    assert body["campaign"]["name"] == "Zcamp" and body["agency_name"] == "Agency B"
    assert "Xcamp" not in str(body)

    app.dependency_overrides.pop(get_tenant)
    assert (await client.get(f"{API}/campaigns/{x.id}/share-links")).status_code == 401
    # Public route still needs no auth.
    assert (await client.get(f"{PUB}/{_token(link)}")).status_code == 200


async def test_ip_rate_limit(client):
    codes = [(await client.get(f"{PUB}/nope")).status_code for _ in range(31)]
    assert codes[:30] == [404] * 30 and codes[30] == 429


def test_migration_downgrade_and_back():
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.downgrade(cfg, "-1")
    command.upgrade(cfg, "head")
