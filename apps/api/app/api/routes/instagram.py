import time
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Tenant, get_tenant
from app.core.config import settings
from app.core.database import get_db
from app.models import Influencer, InstagramConnection
from app.models.enums import InstagramConnectionStatus
from app.schemas.instagram import (
    ConnectLinkCreate,
    ConnectLinkOut,
    InstagramConnectionOut,
    InstagramStatus,
)
from app.services import instagram, instagram_api
from app.tasks import collect_all_instagram

router = APIRouter(prefix="/instagram", tags=["instagram"])

COOLDOWN_SECONDS = 300
# shortcut: in-process dict, per dyno; move to DB if >1 dyno.
_last_run: dict[str, float] = {}


@router.get("/status", response_model=InstagramStatus)
async def instagram_status():
    official = settings.instagram_official_enabled and instagram_api.configured()
    return {**instagram.get_status(), "official_enabled": official}


@router.post("/collect-now")
async def collect_now(background_tasks: BackgroundTasks, tenant: Tenant = Depends(get_tenant)):
    """Snapshot the caller's org's Instagram stats in the background."""
    now = time.monotonic()
    wait = COOLDOWN_SECONDS - (now - _last_run.get(tenant.org_id, -COOLDOWN_SECONDS))
    if wait > 0:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Sync ran recently; try again later",
            headers={"Retry-After": str(int(wait) + 1)},
        )
    _last_run[tenant.org_id] = now
    background_tasks.add_task(collect_all_instagram, org_id=tenant.org_id)
    return {"status": "started"}


@router.post("/connect-links", response_model=ConnectLinkOut, status_code=status.HTTP_201_CREATED)
async def create_connect_link(
    data: ConnectLinkCreate,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """A single-use, 7-day link the creator opens to authorize their account."""
    if not (settings.instagram_official_enabled and instagram_api.configured()):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Instagram API not enabled")
    inf = await db.scalar(
        select(Influencer).where(
            Influencer.id == data.influencer_id,
            Influencer.org_id == tenant.org_id,
            Influencer.deleted_at.is_(None),
        )
    )
    if inf is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Influencer not found")
    # A new link supersedes this creator's unused ones.
    await db.execute(
        update(InstagramConnection)
        .where(
            InstagramConnection.org_id == tenant.org_id,
            InstagramConnection.influencer_id == inf.id,
            InstagramConnection.status == InstagramConnectionStatus.PENDING,
            InstagramConnection.deleted_at.is_(None),
        )
        .values(deleted_at=func.now(), link_token_hash=None)
    )
    token, token_hash = instagram_api.new_link_token()
    db.add(
        InstagramConnection(
            influencer_id=inf.id,
            org_id=tenant.org_id,
            status=InstagramConnectionStatus.PENDING,
            link_token_hash=token_hash,
        )
    )
    await db.flush()
    return {
        "url": f"{settings.web_base_url.rstrip('/')}/connect/instagram/{token}",
        "expires_at": datetime.now(UTC) + instagram_api.LINK_TTL,
    }


@router.get("/connections", response_model=list[InstagramConnectionOut])
async def list_connections(
    influencer_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    stmt = select(InstagramConnection).where(
        InstagramConnection.org_id == tenant.org_id,
        InstagramConnection.deleted_at.is_(None),
    )
    if influencer_id is not None:
        stmt = stmt.where(InstagramConnection.influencer_id == influencer_id)
    return list(await db.scalars(stmt.order_by(InstagramConnection.created_at.desc())))


@router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(
    connection_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Stop syncing: wipe the token and soft-delete. Collected metrics stay."""
    conn = await db.scalar(
        select(InstagramConnection).where(
            InstagramConnection.id == connection_id,
            InstagramConnection.org_id == tenant.org_id,
            InstagramConnection.deleted_at.is_(None),
        )
    )
    if conn is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found")
    conn.status = InstagramConnectionStatus.REVOKED
    conn.access_token_enc = None
    conn.link_token_hash = None
    conn.deleted_at = func.now()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
