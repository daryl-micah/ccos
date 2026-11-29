"""Official Instagram API: OAuth, tokens, mapping, jobs, Meta callbacks.

Graph is mocked with ``httpx.MockTransport``; instagrapi is monkeypatched.
Nothing here touches the network.
"""

import base64
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app import tasks
from app.core.config import settings
from app.models import (
    Campaign,
    CampaignInfluencer,
    Deliverable,
    Influencer,
    InstagramConnection,
    Metric,
    Post,
)
from app.models.enums import DeliverableType, InstagramConnectionStatus, MetricSource
from app.services import instagram, instagram_api

SECRET = "app-secret"
TOKEN = "LONG-LIVED-TOKEN-123"


@pytest.fixture(autouse=True)
def meta_env(monkeypatch):
    for name, value in {
        "meta_app_id": "123",
        "meta_app_secret": SECRET,
        "instagram_redirect_uri": "https://api.test/api/v1/instagram/oauth/callback",
        "instagram_token_key": Fernet.generate_key().decode(),
        "instagram_official_enabled": True,
        "instagram_scrape_fallback_enabled": True,
    }.items():
        monkeypatch.setattr(settings, name, value)


def graph(monkeypatch, handler):
    """Route every Graph/OAuth call to ``handler(request) -> httpx.Response``."""
    calls: list[httpx.Request] = []

    def record(request):
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(
        instagram_api,
        "http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(record)),
    )
    return calls


def signed(payload: dict, secret: str = SECRET) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode().rstrip("=") + "." + body


async def seed(
    db, org="org_a", ig_user_id="1789", url="https://www.instagram.com/reel/ABC/", token=TOKEN
):
    camp = Campaign(name="c", org_id=org)
    inf = Influencer(name="Creator", instagram_username="creator", org_id=org)
    db.add_all([camp, inf])
    await db.flush()
    ci = CampaignInfluencer(campaign_id=camp.id, influencer_id=inf.id, cost=100, org_id=org)
    db.add(ci)
    await db.flush()
    post = Post(campaign_influencer_id=ci.id, url=url, org_id=org)
    conn = InstagramConnection(
        influencer_id=inf.id,
        org_id=org,
        ig_user_id=ig_user_id,
        status=InstagramConnectionStatus.ACTIVE,
        access_token_enc=instagram_api.encrypt_token(token),
        token_expires_at=datetime.now(UTC) + timedelta(days=50),
    )
    db.add_all([post, conn])
    await db.commit()
    return inf, ci, post, conn


def ok_graph(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("/me"):
        return httpx.Response(
            200,
            json={
                "user_id": "1789",
                "username": "creator",
                "followers_count": 1000,
                "media_count": 42,
            },
        )  # noqa: E501
    if path.endswith("/me/media"):
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "m1",
                        "media_product_type": "REELS",
                        "permalink": "https://www.instagram.com/reel/ABC/",
                    }
                ]
            },
        )  # noqa: E501
    if path.endswith("/me/stories"):
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "s1",
                        "media_product_type": "STORY",
                        "timestamp": "2026-11-29T10:00:00+0000",
                    }
                ]
            },
        )  # noqa: E501
    if path.endswith("/insights"):
        return httpx.Response(
            200,
            json={
                "data": [
                    {"name": "reach", "values": [{"value": 900}]},
                    {"name": "saved", "values": [{"value": 7}]},
                    {"name": "shares", "values": [{"value": 5}]},
                    {"name": "views", "values": [{"value": 2000}]},
                    {"name": "likes", "values": [{"value": 80}]},
                    {"name": "comments", "values": [{"value": 15}]},
                    {"name": "brand_new_metric", "values": [{"value": 1}]},
                ]
            },
        )
    return httpx.Response(404, json={"error": {"code": 100, "message": "unknown path"}})


async def api_rows(db, **where):
    stmt = select(Metric).where(
        Metric.source == MetricSource.INSTAGRAM_API, Metric.deleted_at.is_(None)
    )
    for k, v in where.items():
        stmt = stmt.where(getattr(Metric, k) == v)
    return {m.metric_name: float(m.metric_value) for m in await db.scalars(stmt)}


# --- pure helpers -------------------------------------------------------------


def test_token_round_trip_and_wrong_key_fails(monkeypatch):
    enc = instagram_api.encrypt_token(TOKEN)
    assert TOKEN not in enc and instagram_api.decrypt_token(enc) == TOKEN
    old_key = settings.instagram_token_key
    monkeypatch.setattr(settings, "instagram_token_key", Fernet.generate_key().decode())
    with pytest.raises(Exception):  # noqa: B017 - InvalidToken
        instagram_api.decrypt_token(enc)
    # rotation: new key first, old key still decrypts
    monkeypatch.setattr(
        settings, "instagram_token_key", f"{Fernet.generate_key().decode()},{old_key}"
    )  # noqa: E501
    assert instagram_api.decrypt_token(enc) == TOKEN


def test_parse_insights_ignores_unknown():
    payload = ok_graph(httpx.Request("GET", "https://graph.instagram.com/v23.0/m1/insights")).json()
    got = instagram_api.parse_insights(payload)
    assert got == {
        "reach": 900,
        "saves": 7,
        "shares": 5,
        "views": 2000,
        "likes": 80,
        "comments": 15,
    }  # noqa: E501


def test_signed_request():
    assert (
        instagram_api.parse_signed_request(signed({"algorithm": "HMAC-SHA256", "user_id": "9"}))[
            "user_id"
        ]
        == "9"
    )  # noqa: E501
    with pytest.raises(ValueError):
        instagram_api.parse_signed_request(
            signed({"algorithm": "HMAC-SHA256", "user_id": "9"}, "wrong")
        )  # noqa: E501
    with pytest.raises(ValueError):
        instagram_api.parse_signed_request("garbage")


# --- OAuth flow ---------------------------------------------------------------


async def test_connect_flow_single_use_and_no_token_leak(
    client, session_factory, monkeypatch, caplog
):  # noqa: E501
    async with session_factory() as db:
        inf = Influencer(name="Creator", org_id="org_a")
        db.add(inf)
        await db.commit()

    def oauth(request):
        if request.url.host == "api.instagram.com":
            return httpx.Response(
                200,
                json={
                    "access_token": "SHORT",
                    "user_id": 1789,
                    "permissions": ["instagram_business_basic"],
                },
            )  # noqa: E501
        if request.url.path == "/access_token":
            return httpx.Response(200, json={"access_token": TOKEN, "expires_in": 5184000})
        return ok_graph(request)

    graph(monkeypatch, oauth)
    caplog.set_level(logging.DEBUG)

    r = await client.post("/api/v1/instagram/connect-links", json={"influencer_id": str(inf.id)})
    assert r.status_code == 201
    token = r.json()["url"].rsplit("/", 1)[1]

    info = await client.get(f"/api/v1/instagram/connect/{token}")
    assert info.status_code == 200 and info.json()["influencer_name"] == "Creator"
    assert f"state={token}" in info.json()["authorize_url"]

    cb = await client.get("/api/v1/instagram/oauth/callback", params={"state": token, "code": "c"})
    assert cb.status_code == 200 and "@creator" in cb.text

    # reuse rejected
    again = await client.get(
        "/api/v1/instagram/oauth/callback", params={"state": token, "code": "c"}
    )  # noqa: E501
    assert again.status_code == 400
    assert (await client.get(f"/api/v1/instagram/connect/{token}")).status_code == 404

    conns = (
        await client.get("/api/v1/instagram/connections", params={"influencer_id": str(inf.id)})
    ).json()  # noqa: E501
    assert [c["status"] for c in conns] == ["active"]
    assert TOKEN not in json.dumps(conns) and "access_token" not in json.dumps(conns)
    assert TOKEN not in caplog.text
    async with session_factory() as db:
        row = await db.scalar(select(InstagramConnection))
        assert row.ig_user_id == "1789" and TOKEN not in row.access_token_enc


async def test_expired_link_and_meta_error(client, session_factory, monkeypatch):
    async with session_factory() as db:
        inf = Influencer(name="Creator", org_id="org_a")
        db.add(inf)
        await db.flush()
        token, h = instagram_api.new_link_token()
        old, h_old = instagram_api.new_link_token()
        db.add_all(
            [
                InstagramConnection(influencer_id=inf.id, org_id="org_a", link_token_hash=h),
                InstagramConnection(
                    influencer_id=inf.id,
                    org_id="org_a",
                    link_token_hash=h_old,
                    created_at=datetime.now(UTC) - timedelta(days=8),
                ),
            ]
        )
        await db.commit()
    assert (await client.get(f"/api/v1/instagram/connect/{old}")).status_code == 404

    graph(
        monkeypatch,
        lambda r: httpx.Response(400, json={"error_message": "Invalid code", "code": 400}),
    )  # noqa: E501
    cb = await client.get(
        "/api/v1/instagram/oauth/callback", params={"state": token, "code": "bad"}
    )  # noqa: E501
    assert cb.status_code == 400
    assert (await client.get(f"/api/v1/instagram/connect/{token}")).status_code == 200  # retryable


async def test_connect_link_other_org_404(client, session_factory, as_org):
    from tests.conftest import ORG_B

    async with session_factory() as db:
        inf = Influencer(name="Creator", org_id="org_a")
        db.add(inf)
        await db.commit()
    as_org(ORG_B)
    r = await client.post("/api/v1/instagram/connect-links", json={"influencer_id": str(inf.id)})
    assert r.status_code == 404


async def test_users_cannot_create_verified_metrics(client):
    r = await client.post(
        "/api/v1/metrics",
        json={"metric_name": "likes", "metric_value": 1, "source": "instagram_api"},
    )
    assert r.status_code == 422


# --- jobs ---------------------------------------------------------------------


async def test_sync_stores_api_metrics_and_skips_scrape(session_factory, monkeypatch):
    async with session_factory() as db:
        inf, ci, post, conn = await seed(db)
    graph(monkeypatch, ok_graph)
    scraped = []
    monkeypatch.setattr(instagram, "fetch_profile", lambda h: scraped.append(h))

    result = await tasks.collect_all_instagram()
    assert result["official"]["synced"] == 1 and result["skipped"] == 1
    assert scraped == []  # connected -> instagrapi never called

    async with session_factory() as db:
        assert (await api_rows(db, post_id=post.id))["saves"] == 7
        assert (await api_rows(db, influencer_id=inf.id))["followers"] == 1000
        er = await db.scalar(
            select(Metric).where(
                Metric.post_id == post.id,
                Metric.metric_name == "engagement_rate",
                Metric.deleted_at.is_(None),
            )
        )
        assert float(er.metric_value) == 10.0  # (80+15+5) / 1000 API followers

    await tasks.sync_instagram_api()  # idempotent per source
    async with session_factory() as db:
        n = await db.scalars(
            select(Metric).where(
                Metric.post_id == post.id,
                Metric.metric_name == "saves",
                Metric.deleted_at.is_(None),
            )
        )
        assert len(n.all()) == 1


async def test_flags_gate_scrape(session_factory, monkeypatch):
    async with session_factory() as db:
        db.add(Influencer(name="x", instagram_username="unconnected", org_id="org_a"))
        await db.commit()
    scraped = []
    monkeypatch.setattr(instagram, "fetch_profile", lambda h: scraped.append(h))
    monkeypatch.setattr(settings, "instagram_scrape_fallback_enabled", False)
    assert (await tasks.collect_all_instagram())["skipped"] == 1
    assert scraped == []
    with pytest.raises(instagram.NotConnectedError):
        instagram.fetch_post("https://www.instagram.com/p/x/")

    monkeypatch.setattr(settings, "instagram_official_enabled", False)
    assert (await tasks.sync_instagram_api())["disabled"] is True


async def test_expired_connection_falls_back_to_scrape(session_factory, monkeypatch):
    async with session_factory() as db:
        *_, conn = await seed(db)
        conn = await db.get(InstagramConnection, conn.id)
        conn.status = InstagramConnectionStatus.EXPIRED
        await db.commit()
    graph(monkeypatch, ok_graph)
    scraped = []
    monkeypatch.setattr(instagram, "fetch_profile", lambda h: scraped.append(h))

    async def fake_store(db, inf, profile):
        return []

    monkeypatch.setattr(instagram, "store_profile_metrics", fake_store)
    await tasks.collect_all_instagram()
    assert scraped == ["creator"]


async def test_error_190_expires_and_429_keeps_others_running(session_factory, monkeypatch):
    tokens = {}
    async with session_factory() as db:
        for ig_id, t in (("1", "T-BAD"), ("2", "T-LIMIT"), ("3", TOKEN)):
            *_, conn = await seed(db, ig_user_id=ig_id, token=t)
            tokens[t] = conn.id

    def handler(request):
        t = request.url.params["access_token"]
        if t == "T-BAD":
            return httpx.Response(400, json={"error": {"code": 190, "message": "expired"}})
        if t == "T-LIMIT":
            return httpx.Response(429)
        return ok_graph(request)

    graph(monkeypatch, handler)
    result = await tasks.sync_instagram_api()
    assert result == {"synced": 1, "failed": 0, "expired": 1, "rate_limited": 1}
    async with session_factory() as db:
        assert (await db.get(InstagramConnection, tokens["T-BAD"])).status == "expired"
        lim = await db.get(InstagramConnection, tokens["T-LIMIT"])
        assert lim.status == "active" and "rate limited" in lim.last_error
        assert TOKEN not in (lim.last_error or "")


async def test_usage_header_stops_connection(monkeypatch):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(
            200, json={"data": []}, headers={"X-App-Usage": json.dumps({"call_count": 85})}
        )  # noqa: E501

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        c = instagram_api.GraphClient(TOKEN, http)
        await c.media()
        with pytest.raises(instagram_api.RateLimitedError):
            await c.media()
    assert calls == 1


async def test_refresh_near_expiry_only(session_factory, monkeypatch):
    async with session_factory() as db:
        *_, far = await seed(db, ig_user_id="1")
        *_, near = await seed(db, ig_user_id="2")
        row = await db.get(InstagramConnection, near.id)
        row.token_expires_at = datetime.now(UTC) + timedelta(days=3)
        await db.commit()

    calls = graph(
        monkeypatch,
        lambda r: httpx.Response(200, json={"access_token": "NEW", "expires_in": 5184000}),
    )
    await tasks.refresh_instagram_tokens()
    assert len(calls) == 1 and calls[0].url.path == "/refresh_access_token"
    async with session_factory() as db:
        row = await db.get(InstagramConnection, near.id)
        assert instagram_api.decrypt_token(row.access_token_enc) == "NEW"
        assert row.token_expires_at > datetime.now(UTC) + timedelta(days=50)


async def test_story_capture_dedupes_and_keeps_snapshot(session_factory, monkeypatch):
    async with session_factory() as db:
        inf, ci, post, conn = await seed(db)
        db.add(
            Deliverable(campaign_influencer_id=ci.id, type=DeliverableType.STORY, org_id="org_a")
        )  # noqa: E501
        await db.commit()
    graph(monkeypatch, ok_graph)
    await tasks.capture_instagram_stories()
    await tasks.capture_instagram_stories()  # same story again: no duplicate post

    def gone(request):
        if request.url.path.endswith("/me/stories"):
            return httpx.Response(200, json={"data": []})
        return ok_graph(request)

    graph(monkeypatch, gone)
    await tasks.capture_instagram_stories()

    async with session_factory() as db:
        stories = list(await db.scalars(select(Post).where(Post.ig_media_id == "s1")))
        assert len(stories) == 1 and stories[0].deliverable_id is not None
        assert (await api_rows(db, post_id=stories[0].id))["reach"] == 900


# --- Meta callbacks -----------------------------------------------------------


async def test_deauthorize_and_data_deletion(client, session_factory):
    async with session_factory() as db:
        inf, ci, post, conn = await seed(db, ig_user_id="777")
        _, _, other_post, other = await seed(db, org="org_b", ig_user_id="888")
        for p in (post, other_post):
            db.add(
                Metric(
                    post_id=p.id,
                    campaign_influencer_id=p.campaign_influencer_id,
                    metric_name="reach",
                    metric_value=5,
                    source=MetricSource.INSTAGRAM_API,
                    org_id=p.org_id,
                )
            )
        await db.commit()

    bad = await client.post(
        "/api/v1/instagram/deauthorize",
        data={"signed_request": signed({"algorithm": "HMAC-SHA256", "user_id": "777"}, "nope")},
    )  # noqa: E501
    assert bad.status_code == 400

    sr = signed({"algorithm": "HMAC-SHA256", "user_id": "777"})
    assert (
        await client.post("/api/v1/instagram/deauthorize", data={"signed_request": sr})
    ).status_code == 200  # noqa: E501
    async with session_factory() as db:
        row = await db.get(InstagramConnection, conn.id)
        assert row.status == "revoked" and row.access_token_enc is None

    r = await client.post("/api/v1/instagram/data-deletion", data={"signed_request": sr})
    assert r.status_code == 200 and r.json()["confirmation_code"] and r.json()["url"]
    async with session_factory() as db:
        assert (await db.get(InstagramConnection, conn.id)).deleted_at is not None
        assert await api_rows(db, post_id=post.id) == {}
        # other org / other IG user untouched
        assert (await db.get(InstagramConnection, other.id)).status == "active"
        assert await api_rows(db, post_id=other_post.id) == {"reach": 5}
