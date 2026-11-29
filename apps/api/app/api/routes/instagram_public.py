"""Public Instagram OAuth + Meta callback routes.

Mounted on ``app`` in main.py, outside ``api_router``: the creator opening a
connect link has no CCOS login, and Meta's deauthorize / data-deletion
callbacks are server-to-server. Each request is authorized by the single-use
connect-link token (OAuth ``state``) or by Meta's signed_request.
"""

import html
import logging
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, status
from fastapi.responses import HTMLResponse
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models import CampaignInfluencer, Influencer, InstagramConnection, Metric
from app.models.enums import InstagramConnectionStatus, MetricSource
from app.schemas.instagram import ConnectLinkInfo
from app.services import instagram_api

log = logging.getLogger(__name__)

router = APIRouter(prefix="/instagram", tags=["instagram-public"])


async def _pending(db: AsyncSession, token: str) -> InstagramConnection | None:
    """The unused, unexpired pending connection a link token points at."""
    if not token:
        return None
    conn = await db.scalar(
        select(InstagramConnection).where(
            InstagramConnection.link_token_hash == instagram_api.hash_link_token(token),
            InstagramConnection.status == InstagramConnectionStatus.PENDING,
            InstagramConnection.deleted_at.is_(None),
        )
    )
    if conn is None or conn.created_at + instagram_api.LINK_TTL < datetime.now(UTC):
        return None
    return conn


def _page(message: str, status_code: int = 200) -> HTMLResponse:
    body = (
        "<!doctype html><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Instagram connection</title>"
        "<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;padding:0 1rem'>"
        f"<p>{html.escape(message)}</p></body>"
    )
    return HTMLResponse(body, status_code=status_code)


@router.get("/connect/{token}", response_model=ConnectLinkInfo)
async def resolve_connect_link(token: str, db: AsyncSession = Depends(get_db)):
    conn = await _pending(db, token)
    if conn is None or not instagram_api.configured():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is invalid or has expired")
    inf = await db.get(Influencer, conn.influencer_id)
    return {
        "influencer_name": inf.name,
        "authorize_url": instagram_api.authorize_url(token),
        "expires_at": conn.created_at + instagram_api.LINK_TTL,
    }


@router.get("/oauth/callback", response_class=HTMLResponse)
async def oauth_callback(
    state: str = "",
    code: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    conn = await _pending(db, state)
    if conn is None:
        return _page("This connect link is invalid, expired or already used.", 400)
    if error or not code:
        # Leave the link usable so the creator can try again.
        return _page("Instagram connection was cancelled. Open the link again to retry.", 400)
    try:
        async with instagram_api.http_client() as http:
            ig_user_id, token, expires_at, scopes = await instagram_api.exchange_code(http, code)
            me = await instagram_api.GraphClient(token, http).me()
    except instagram_api.GraphError as exc:
        log.warning("instagram oauth failed for connection %s: %s", conn.id, exc)
        return _page(
            "Instagram did not accept the connection. Only Business or Creator accounts "
            "can connect; switch your account type in Instagram settings and retry.",
            400,
        )

    ig_user_id = str(me.get("user_id") or ig_user_id)
    # Reconnecting an account this org already knows reuses its row.
    target = await db.scalar(
        select(InstagramConnection).where(
            InstagramConnection.org_id == conn.org_id,
            InstagramConnection.ig_user_id == ig_user_id,
            InstagramConnection.deleted_at.is_(None),
        )
    )
    conn.link_token_hash = None
    if target is None:
        target = conn
    else:
        conn.deleted_at = func.now()
        target.influencer_id = conn.influencer_id
    target.ig_user_id = ig_user_id
    target.username = me.get("username")
    target.scopes = scopes
    target.access_token_enc = instagram_api.encrypt_token(token)
    target.token_expires_at = expires_at
    target.status = InstagramConnectionStatus.ACTIVE
    target.last_error = None
    await db.flush()
    who = f"@{target.username}" if target.username else "Your Instagram account"
    return _page(f"{who} is connected. You can close this page.")


def _user_id(signed_request: str) -> str:
    try:
        return str(instagram_api.parse_signed_request(signed_request)["user_id"])
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid signed_request") from exc


async def _revoke(db: AsyncSession, ig_user_id: str, *, delete: bool) -> int:
    """Revoke every org's connection to this IG account (Meta's request is per
    user, not per org). ``delete`` also soft-deletes the connection and its
    instagram_api metrics."""
    conns = list(
        await db.scalars(
            select(InstagramConnection).where(
                InstagramConnection.ig_user_id == ig_user_id,
                InstagramConnection.deleted_at.is_(None),
            )
        )
    )
    for conn in conns:
        conn.status = InstagramConnectionStatus.REVOKED
        conn.access_token_enc = None
        if not delete:
            continue
        conn.deleted_at = func.now()
        cis = select(CampaignInfluencer.id).where(
            CampaignInfluencer.influencer_id == conn.influencer_id,
            CampaignInfluencer.org_id == conn.org_id,
        )
        await db.execute(
            update(Metric)
            .where(
                Metric.org_id == conn.org_id,
                Metric.source == MetricSource.INSTAGRAM_API,
                Metric.deleted_at.is_(None),
                or_(
                    Metric.influencer_id == conn.influencer_id,
                    Metric.campaign_influencer_id.in_(cis),
                ),
            )
            .values(deleted_at=func.now())
        )
    await db.flush()
    return len(conns)


@router.post("/deauthorize")
async def deauthorize(signed_request: str = Form(...), db: AsyncSession = Depends(get_db)):
    """Meta calls this when a creator removes the app in Instagram settings."""
    await _revoke(db, _user_id(signed_request), delete=False)
    return {"ok": True}


@router.post("/data-deletion")
async def data_deletion(signed_request: str = Form(...), db: AsyncSession = Depends(get_db)):
    """Meta data-deletion callback; must answer with a status URL and code."""
    user_id = _user_id(signed_request)
    count = await _revoke(db, user_id, delete=True)
    code = secrets.token_hex(8)
    log.info("instagram data deletion %s: %d connection(s)", code, count)
    return {
        "url": f"{settings.web_base_url.rstrip('/')}/privacy-policy#data-deletion",
        "confirmation_code": code,
    }
