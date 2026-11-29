"""Unauthenticated, read-only campaign report behind a share-link token.

First unauthenticated data egress in the app. No get_tenant / CRUD helpers:
the org and campaign come only from the share_links row the token hashes to.
Unknown, revoked, expired, deleted-link and deleted-campaign all return the
same 404 body so the endpoint is not an oracle.
"""

import hmac
import math
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clerk
from app.core.database import get_db
from app.core.share_tokens import hash_token, verify_pin
from app.models import Campaign, ShareLink
from app.schemas.public_report import PublicReportMeta, PublicReportRequest
from app.services.public_report import build_public_report

MAX_PIN_ATTEMPTS = 5
LOCKOUT = timedelta(minutes=15)
RATE_LIMIT = 30  # requests per IP per minute

# shortcut: in-process sliding window, per worker and reset on deploy; move to
# Redis / proxy limits when running >1 worker. The per-link DB lockout below
# is the real guard and holds across workers.
_hits: dict[str, deque[float]] = defaultdict(deque)


def _now() -> datetime:
    return datetime.now(UTC)


def rate_limit(request: Request) -> None:
    # First X-Forwarded-For hop is the client IP the BFF sets; Heroku's router
    # appends after it. Spoofable by direct callers, hence the DB lockout.
    fwd = request.headers.get("x-forwarded-for", "")
    key = fwd.split(",")[0].strip() or (request.client.host if request.client else "?")
    now = time.monotonic()
    q = _hits[key]
    while q and q[0] <= now - 60:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        raise HTTPException(429, "Too many requests", headers={"Retry-After": "60"})
    q.append(now)


router = APIRouter(prefix="/public/reports", tags=["public"], dependencies=[Depends(rate_limit)])

NOT_FOUND = {"detail": "Not found"}


async def _live_link(db: AsyncSession, token: str) -> ShareLink | None:
    token_hash = hash_token(token)
    now = _now()
    link = await db.scalar(
        select(ShareLink)
        .join(
            Campaign,
            (Campaign.id == ShareLink.campaign_id) & (Campaign.org_id == ShareLink.org_id),
        )
        .where(
            ShareLink.token_hash == token_hash,
            ShareLink.deleted_at.is_(None),
            ShareLink.revoked_at.is_(None),
            or_(ShareLink.expires_at.is_(None), ShareLink.expires_at > now),
            Campaign.deleted_at.is_(None),
        )
    )
    if link is None or not hmac.compare_digest(link.token_hash, token_hash):
        return None
    return link


def _locked(until: datetime) -> JSONResponse:
    retry = max(1, math.ceil((until - _now()).total_seconds()))
    return JSONResponse(
        {"detail": "Too many attempts"}, status_code=429, headers={"Retry-After": str(retry)}
    )


async def _check_pin(db: AsyncSession, link: ShareLink, pin: str | None) -> JSONResponse | None:
    """None if the PIN is right; else the 401/429 response.

    The attempt is counted atomically *before* verifying, guarded by the lock,
    so a parallel burst across workers still gets at most 5 guesses. Every
    branch commits before returning: get_db rolls back on raise.
    """
    now = _now()
    n = await db.scalar(
        update(ShareLink)
        .where(
            ShareLink.id == link.id,
            or_(ShareLink.pin_locked_until.is_(None), ShareLink.pin_locked_until <= now),
        )
        .values(pin_failed_count=ShareLink.pin_failed_count + 1)
        .returning(ShareLink.pin_failed_count)
    )
    if n is None:  # locked; nothing was written
        return _locked(link.pin_locked_until or now + LOCKOUT)

    if n <= MAX_PIN_ATTEMPTS and pin and verify_pin(pin, link.pin_hash):
        await db.execute(
            update(ShareLink)
            .where(ShareLink.id == link.id)
            .values(pin_failed_count=0, pin_locked_until=None)
        )
        await db.commit()
        return None

    if n >= MAX_PIN_ATTEMPTS:
        until = now + LOCKOUT
        await db.execute(
            update(ShareLink)
            .where(ShareLink.id == link.id)
            .values(pin_failed_count=0, pin_locked_until=until)
        )
        await db.commit()
        return _locked(until)

    await db.commit()
    return JSONResponse({"detail": "Invalid PIN"}, status_code=401)


@router.get("/{token}", response_model=PublicReportMeta)
async def report_meta(token: str, db: AsyncSession = Depends(get_db)):
    link = await _live_link(db, token)
    if link is None:
        return JSONResponse(NOT_FOUND, status_code=404)
    org = await clerk.get_organization(link.org_id) or {}
    return PublicReportMeta(
        requires_pin=link.pin_hash is not None,
        agency_name=org.get("name"),
        agency_logo_url=org.get("image_url"),
    )


@router.post("/{token}")
async def report(
    token: str,
    body: PublicReportRequest | None = None,
    db: AsyncSession = Depends(get_db),
):
    link = await _live_link(db, token)
    if link is None:
        return JSONResponse(NOT_FOUND, status_code=404)
    if link.pin_hash is not None:
        denied = await _check_pin(db, link, body.pin if body else None)
        if denied is not None:
            return denied
        await db.refresh(link)

    out = await build_public_report(db, link)
    if out is None:
        return JSONResponse(NOT_FOUND, status_code=404)
    link.last_viewed_at = _now()
    return JSONResponse(out.model_dump(mode="json"))
