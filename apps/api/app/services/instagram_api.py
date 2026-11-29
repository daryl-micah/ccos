"""Official Instagram API client (Instagram API with Instagram Login).

Creators authorize their own Business/Creator account via OAuth; we keep a
Fernet-encrypted long-lived token per ``InstagramConnection`` and pull
first-party insights as ``source=instagram_api`` metrics. instagrapi
(``services/instagram.py``) stays only as the flagged fallback.

Every endpoint, scope, metric name and limit below was written from memory:
re-verify against Meta's current docs before going live (they rename and
deprecate insights metrics often). Keep the mapping tables here, in one place.

Tokens are never logged and never returned by any schema. They travel as an
``access_token`` query param, which httpx only logs at INFO (off by default).
"""

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, MultiFernet
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import CampaignInfluencer, Deliverable, InstagramConnection, Metric, Post
from app.models.enums import DeliverableStatus, DeliverableType, MetricSource, Platform
from app.services.metric_engine import recompute_post_engagement

log = logging.getLogger(__name__)

AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
TOKEN_URL = "https://api.instagram.com/oauth/access_token"
GRAPH_URL = "https://graph.instagram.com"
GRAPH_VERSION = "v23.0"
SCOPES = "instagram_business_basic,instagram_business_manage_insights"

LINK_TTL = timedelta(days=7)
REFRESH_WINDOW = timedelta(days=10)
USAGE_LIMIT = 80  # percent of the call budget at which we back off
RATE_LIMIT_CODES = {4, 17, 32, 613}
INVALID_TOKEN_CODE = 190

# Insights requested per media_product_type. Asking for a metric a type
# doesn't support fails the whole call, hence one list per type.
INSIGHT_METRICS = {
    "FEED": "reach,saved,shares,views,likes,comments,total_interactions",
    "REELS": "reach,saved,shares,views,likes,comments,total_interactions",
    "STORY": "reach,views,replies,navigation,shares",
}
# Graph metric name -> our Metric.metric_name (engine already reads likes,
# comments, shares, views).
METRIC_NAMES = {
    "reach": "reach",
    "saved": "saves",
    "shares": "shares",
    "views": "views",
    "likes": "likes",
    "comments": "comments",
    "total_interactions": "total_interactions",
    "replies": "replies",
    "navigation": "navigation",
}
MEDIA_FIELDS = "id,media_type,media_product_type,permalink,timestamp"

_SHORTCODE = re.compile(r"/(?:p|reels?|tv)/([A-Za-z0-9_-]+)")


class GraphError(Exception):
    """A Graph/OAuth call failed. Messages come from Meta, never contain tokens."""


class TokenInvalidError(GraphError):
    """Error 190: the token expired or was revoked; the creator must reconnect."""


class RateLimitedError(GraphError):
    """Throttled (HTTP 429, codes 4/17/32/613, or usage header over limit)."""


def configured() -> bool:
    return bool(
        settings.meta_app_id
        and settings.meta_app_secret
        and settings.instagram_redirect_uri
        and settings.instagram_token_key
    )


def http_client() -> httpx.AsyncClient:
    """Factory so tests can swap in an ``httpx.MockTransport``."""
    return httpx.AsyncClient(timeout=30)


# --- Secrets -----------------------------------------------------------------


def _fernet() -> MultiFernet:
    keys = [k.strip() for k in settings.instagram_token_key.split(",") if k.strip()]
    return MultiFernet([Fernet(k) for k in keys])


def encrypt_token(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def decrypt_token(token_enc: str) -> str:
    """Raises ``cryptography.fernet.InvalidToken`` if no configured key fits."""
    return _fernet().decrypt(token_enc.encode()).decode()


def hash_link_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_link_token() -> tuple[str, str]:
    """(token for the URL, sha256 to store). The token doubles as OAuth state."""
    token = secrets.token_urlsafe(32)
    return token, hash_link_token(token)


def authorize_url(state: str) -> str:
    return f"{AUTHORIZE_URL}?" + urlencode(
        {
            "client_id": settings.meta_app_id,
            "redirect_uri": settings.instagram_redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "state": state,
        }
    )


def parse_signed_request(signed_request: str) -> dict:
    """Verify a Meta ``signed_request`` (HMAC-SHA256 with the app secret)."""

    def b64(part: str) -> bytes:
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))

    try:
        sig_part, payload_part = signed_request.split(".", 1)
        sig = b64(sig_part)
        payload = json.loads(b64(payload_part))
    except ValueError as exc:
        raise ValueError("malformed signed_request") from exc
    expected = hmac.new(
        settings.meta_app_secret.encode(), payload_part.encode(), hashlib.sha256
    ).digest()
    if not settings.meta_app_secret or not hmac.compare_digest(sig, expected):
        raise ValueError("bad signature")
    if str(payload.get("algorithm", "")).upper() != "HMAC-SHA256" or not payload.get("user_id"):
        raise ValueError("unexpected payload")
    return payload


# --- HTTP --------------------------------------------------------------------


def _check(resp: httpx.Response) -> dict:
    """Return the JSON body or raise the mapped GraphError."""
    try:
        body = resp.json()
    except ValueError:
        body = {}
    err = body.get("error") if isinstance(body, dict) else None
    if resp.status_code == 429:
        raise RateLimitedError("HTTP 429")
    if resp.is_success and not err:
        return body
    err = err if isinstance(err, dict) else {}
    code = err.get("code")
    msg = err.get("message") or body.get("error_message") or f"HTTP {resp.status_code}"
    if code == INVALID_TOKEN_CODE:
        raise TokenInvalidError(msg)
    if code in RATE_LIMIT_CODES:
        raise RateLimitedError(msg)
    raise GraphError(msg)


def _usage_percent(headers: httpx.Headers) -> float:
    """Highest usage figure in X-App-Usage / X-Business-Use-Case-Usage."""
    peak = 0.0
    for name in ("x-app-usage", "x-business-use-case-usage"):
        try:
            data = json.loads(headers.get(name) or "{}")
        except ValueError:
            continue
        # BUC usage is {account_id: [{call_count, ...}]}; app usage is flat.
        entries = [e for v in data.values() if isinstance(v, list) for e in v] or [data]
        for entry in entries:
            for key in ("call_count", "total_time", "total_cputime"):
                if isinstance(entry.get(key), int | float):
                    peak = max(peak, float(entry[key]))
    return peak


class GraphClient:
    """One connection's calls, made serially. Stops itself near the call budget."""

    def __init__(self, token: str, http: httpx.AsyncClient):
        self._token = token
        self._http = http
        self.throttled = False

    async def get(self, path: str, **params) -> dict:
        if self.throttled:
            raise RateLimitedError("usage over limit")
        resp = await self._http.get(
            f"{GRAPH_URL}/{GRAPH_VERSION}/{path}", params={**params, "access_token": self._token}
        )
        if _usage_percent(resp.headers) >= USAGE_LIMIT:
            self.throttled = True  # finish this call, stop before the next
        return _check(resp)

    async def me(self) -> dict:
        return await self.get("me", fields="user_id,username,followers_count,media_count")

    async def media(self) -> list[dict]:
        # shortcut: first page only (latest 50 media); paginate if campaigns
        # track older posts.
        return (await self.get("me/media", fields=MEDIA_FIELDS, limit=50)).get("data", [])

    async def stories(self) -> list[dict]:
        return (await self.get("me/stories", fields=MEDIA_FIELDS)).get("data", [])

    async def insights(self, media_id: str, product_type: str | None) -> dict[str, float]:
        metrics = INSIGHT_METRICS.get(product_type or "FEED", INSIGHT_METRICS["FEED"])
        return parse_insights(await self.get(f"{media_id}/insights", metric=metrics))


def parse_insights(payload: dict) -> dict[str, float]:
    """Map a Graph insights payload to our metric names; unknown names are skipped."""
    out: dict[str, float] = {}
    for item in payload.get("data", []):
        name = METRIC_NAMES.get(item.get("name"))
        if name is None:
            log.info("ignoring unmapped instagram insight %r", item.get("name"))
            continue
        values = item.get("values") or []
        value = values[-1].get("value") if values else (item.get("total_value") or {}).get("value")
        if isinstance(value, int | float):
            out[name] = float(value)
    return out


async def exchange_code(http: httpx.AsyncClient, code: str) -> tuple[str, str, datetime, str]:
    """OAuth code -> (ig_user_id, long-lived token, expires_at, scopes)."""
    body = _check(
        await http.post(
            TOKEN_URL,
            data={
                "client_id": settings.meta_app_id,
                "client_secret": settings.meta_app_secret,
                "grant_type": "authorization_code",
                "redirect_uri": settings.instagram_redirect_uri,
                "code": code,
            },
        )
    )
    body = body["data"][0] if isinstance(body.get("data"), list) else body
    perms = body.get("permissions") or ""
    long = _check(
        await http.get(
            f"{GRAPH_URL}/access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": settings.meta_app_secret,
                "access_token": body["access_token"],
            },
        )
    )
    expires_at = datetime.now(UTC) + timedelta(seconds=int(long.get("expires_in", 0)))
    scopes = ",".join(perms) if isinstance(perms, list) else str(perms)
    return str(body["user_id"]), long["access_token"], expires_at, scopes


async def refresh_token(http: httpx.AsyncClient, token: str) -> tuple[str, datetime]:
    """Extend a long-lived token (it must be at least 24h old)."""
    body = _check(
        await http.get(
            f"{GRAPH_URL}/refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": token},
        )
    )
    return body["access_token"], datetime.now(UTC) + timedelta(seconds=int(body["expires_in"]))


# --- Storage -----------------------------------------------------------------


def shortcode(url: str | None) -> str | None:
    m = _SHORTCODE.search(url or "")
    return m.group(1) if m else None


async def store_post_metrics(db: AsyncSession, post: Post, values: dict[str, float]) -> None:
    """Replace this post's instagram_api rows with a fresh snapshot, then
    recompute its engagement rates."""
    existing = await db.scalars(
        select(Metric).where(
            Metric.post_id == post.id,
            Metric.org_id == post.org_id,
            Metric.source == MetricSource.INSTAGRAM_API,
            Metric.deleted_at.is_(None),
        )
    )
    for old in existing.all():
        old.deleted_at = func.now()
    for name, value in values.items():
        db.add(
            Metric(
                campaign_influencer_id=post.campaign_influencer_id,
                post_id=post.id,
                metric_name=name,
                metric_value=Decimal(str(value)),
                source=MetricSource.INSTAGRAM_API,
                org_id=post.org_id,
            )
        )
    await db.flush()
    await recompute_post_engagement(db, post.id, post.org_id)


async def sync_connection(db: AsyncSession, conn: InstagramConnection, http) -> None:
    """Account snapshot plus insights for every tracked post we can match."""
    client = GraphClient(decrypt_token(conn.access_token_enc), http)
    me = await client.me()
    conn.username = me.get("username") or conn.username
    # Influencer scope is history (one row per snapshot), like the scraper.
    for graph_name, name in (("followers_count", "followers"), ("media_count", "post_count")):
        if isinstance(me.get(graph_name), int):
            db.add(
                Metric(
                    influencer_id=conn.influencer_id,
                    metric_name=name,
                    metric_value=Decimal(me[graph_name]),
                    source=MetricSource.INSTAGRAM_API,
                    org_id=conn.org_id,
                )
            )

    posts = list(
        await db.scalars(
            select(Post)
            .join(CampaignInfluencer, CampaignInfluencer.id == Post.campaign_influencer_id)
            .where(
                CampaignInfluencer.influencer_id == conn.influencer_id,
                Post.org_id == conn.org_id,
                Post.platform == Platform.INSTAGRAM,
                Post.deleted_at.is_(None),
            )
        )
    )
    if posts:
        media = await client.media()
        by_id = {m["id"]: m for m in media}
        by_code = {shortcode(m.get("permalink")): m for m in media}
        for post in posts:
            m = by_id.get(post.ig_media_id) or by_code.get(shortcode(post.url))
            if m is not None:
                values = await client.insights(m["id"], m.get("media_product_type"))
                await store_post_metrics(db, post, values)

    conn.last_synced_at = func.now()
    conn.last_error = None
    await db.flush()


async def capture_stories(db: AsyncSession, conn: InstagramConnection, http) -> None:
    """Snapshot live stories (they vanish after 24h). A new story is attached
    to the creator's oldest pending STORY deliverable; the last snapshot
    stays after the story expires because nothing deletes it."""
    client = GraphClient(decrypt_token(conn.access_token_enc), http)
    for story in await client.stories():
        post = await db.scalar(
            select(Post).where(
                Post.org_id == conn.org_id,
                Post.ig_media_id == story["id"],
                Post.deleted_at.is_(None),
            )
        )
        if post is None:
            deliverable = await db.scalar(
                select(Deliverable)
                .join(
                    CampaignInfluencer,
                    CampaignInfluencer.id == Deliverable.campaign_influencer_id,
                )
                .where(
                    CampaignInfluencer.influencer_id == conn.influencer_id,
                    CampaignInfluencer.deleted_at.is_(None),
                    Deliverable.org_id == conn.org_id,
                    Deliverable.type == DeliverableType.STORY,
                    Deliverable.status == DeliverableStatus.PENDING,
                    Deliverable.deleted_at.is_(None),
                )
                .order_by(Deliverable.created_at)
                .limit(1)
            )
            if deliverable is None:
                # shortcut: stories with no pending STORY deliverable are not
                # stored; add influencer-scope story metrics if agencies ask.
                continue
            deliverable.status = DeliverableStatus.POSTED
            ts = story.get("timestamp")
            post = Post(
                campaign_influencer_id=deliverable.campaign_influencer_id,
                deliverable_id=deliverable.id,
                url=story.get("permalink") or f"https://www.instagram.com/stories/{story['id']}/",
                platform=Platform.INSTAGRAM,
                posted_at=datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z") if ts else None,
                ig_media_id=story["id"],
                org_id=conn.org_id,
            )
            db.add(post)
            await db.flush()
        await store_post_metrics(db, post, await client.insights(story["id"], "STORY"))
    await db.flush()


async def refresh_connection(db: AsyncSession, conn: InstagramConnection, http) -> None:
    if conn.token_expires_at and conn.token_expires_at - datetime.now(UTC) > REFRESH_WINDOW:
        return
    token, expires_at = await refresh_token(http, decrypt_token(conn.access_token_enc))
    conn.access_token_enc = encrypt_token(token)
    conn.token_expires_at = expires_at
    await db.flush()
