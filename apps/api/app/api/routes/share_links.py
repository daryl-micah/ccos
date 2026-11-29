"""Owner-side management of public report links (authenticated, org-scoped)."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Tenant, get_tenant
from app.core.database import get_db
from app.core.share_tokens import hash_pin, hash_token, new_token
from app.crud import CRUD
from app.models import Campaign, ShareLink

router = APIRouter(tags=["share-links"])
campaign_crud = CRUD(Campaign)


class ShareLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    expires_in_days: int | None = Field(default=None, ge=1, le=365)
    label: str | None = Field(default=None, max_length=120)


class ShareLinkOut(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    label: str | None
    has_pin: bool
    expires_at: datetime | None
    revoked_at: datetime | None
    last_viewed_at: datetime | None
    created_at: datetime


class ShareLinkCreated(ShareLinkOut):
    url: str  # shown once; only the hash is stored


def _out(link: ShareLink) -> dict:
    # Built by hand so token_hash / pin_hash can never be serialized.
    return {
        "id": link.id,
        "campaign_id": link.campaign_id,
        "label": link.label,
        "has_pin": link.pin_hash is not None,
        "expires_at": link.expires_at,
        "revoked_at": link.revoked_at,
        "last_viewed_at": link.last_viewed_at,
        "created_at": link.created_at,
    }


async def _campaign_or_404(db: AsyncSession, campaign_id: uuid.UUID, org_id: str) -> None:
    if not await campaign_crud.exists(db, campaign_id, org_id=org_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found")


@router.post(
    "/campaigns/{campaign_id}/share-links",
    response_model=ShareLinkCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_share_link(
    campaign_id: uuid.UUID,
    data: ShareLinkCreate,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    await _campaign_or_404(db, campaign_id, tenant.org_id)
    token = new_token()
    link = ShareLink(
        org_id=tenant.org_id,
        campaign_id=campaign_id,
        token_hash=hash_token(token),
        pin_hash=hash_pin(data.pin) if data.pin else None,
        expires_at=(
            datetime.now(UTC) + timedelta(days=data.expires_in_days)
            if data.expires_in_days
            else None
        ),
        created_by=tenant.user_id,
        label=data.label,
    )
    db.add(link)
    await db.flush()
    await db.refresh(link)
    return {**_out(link), "url": f"/r/{token}"}


@router.get("/campaigns/{campaign_id}/share-links", response_model=list[ShareLinkOut])
async def list_share_links(
    campaign_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    await _campaign_or_404(db, campaign_id, tenant.org_id)
    links = await db.scalars(
        select(ShareLink)
        .where(
            ShareLink.campaign_id == campaign_id,
            ShareLink.org_id == tenant.org_id,
            ShareLink.deleted_at.is_(None),
        )
        .order_by(ShareLink.created_at.desc())
    )
    return [_out(link) for link in links]


@router.delete("/share-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share_link(
    link_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    link = await db.scalar(
        select(ShareLink).where(
            ShareLink.id == link_id,
            ShareLink.org_id == tenant.org_id,
            ShareLink.deleted_at.is_(None),
        )
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share link not found")
    if link.revoked_at is None:
        link.revoked_at = datetime.now(UTC)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
