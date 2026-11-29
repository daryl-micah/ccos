"""Light, explicit async CRUD helper shared by routers.

Soft-delete aware: list/get ignore rows with ``deleted_at`` set, and
``remove`` performs a soft delete (never destroys history).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import Base

# Filter value meaning "rows with no owner" — Clerk user ids are always
# "user_..." so this can't collide with a real one. Needed because the
# ``filters`` dict below treats None as "no filter", not "IS NULL".
UNASSIGNED = "unassigned"


def owner_where(model, owner: str | None) -> list[ColumnElement[bool]]:
    """Where-clauses for an ``owner_user_id`` filter (None = no filter)."""
    if owner is None:
        return []
    if owner == UNASSIGNED:
        return [model.owner_user_id.is_(None)]
    return [model.owner_user_id == owner]


class CRUD[ModelT: Base]:
    def __init__(self, model: type[ModelT]):
        self.model = model

    async def get(self, db: AsyncSession, obj_id: uuid.UUID, *, org_id: str) -> ModelT | None:
        result = await db.execute(
            select(self.model).where(
                self.model.id == obj_id,
                self.model.org_id == org_id,
                self.model.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    async def exists(self, db: AsyncSession, obj_id: uuid.UUID, *, org_id: str) -> bool:
        """Whether ``obj_id`` exists in ``org_id`` — for validating FK references."""
        return await self.get(db, obj_id, org_id=org_id) is not None

    async def list(
        self,
        db: AsyncSession,
        *,
        org_id: str,
        skip: int = 0,
        limit: int = 100,
        filters: dict | None = None,
        extra_where: Sequence[ColumnElement[bool]] = (),
    ) -> list[ModelT]:
        stmt = select(self.model).where(
            self.model.org_id == org_id, self.model.deleted_at.is_(None)
        )
        for field, value in (filters or {}).items():
            if value is not None:
                stmt = stmt.where(getattr(self.model, field) == value)
        for clause in extra_where:
            stmt = stmt.where(clause)
        stmt = stmt.order_by(self.model.created_at.desc()).offset(skip).limit(limit)
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def count(self, db: AsyncSession, *, org_id: str, filters: dict | None = None) -> int:
        stmt = (
            select(func.count())
            .select_from(self.model)
            .where(self.model.org_id == org_id, self.model.deleted_at.is_(None))
        )
        for field, value in (filters or {}).items():
            if value is not None:
                stmt = stmt.where(getattr(self.model, field) == value)
        result = await db.execute(stmt)
        return int(result.scalar_one())

    async def create(self, db: AsyncSession, data: BaseModel, *, org_id: str) -> ModelT:
        obj = self.model(**data.model_dump(exclude_unset=True), org_id=org_id)
        db.add(obj)
        await db.flush()
        await db.refresh(obj)
        return obj

    async def update(self, db: AsyncSession, obj: ModelT, data: BaseModel) -> ModelT:
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(obj, field, value)
        await db.flush()
        await db.refresh(obj)
        return obj

    async def remove(self, db: AsyncSession, obj: ModelT) -> None:
        """Soft delete with recursive cascading to child models."""
        import sqlalchemy as sa

        from app.models import (
            Agency,
            Campaign,
            CampaignInfluencer,
            Deliverable,
            Influencer,
            Insight,
            Metric,
            Payment,
            Post,
        )

        now = sa.func.now()
        org_id = obj.org_id
        obj.deleted_at = now

        if isinstance(obj, Campaign):
            # Soft-delete all campaign influencers of this campaign
            ci_stmt = sa.select(CampaignInfluencer).where(
                CampaignInfluencer.campaign_id == obj.id,
                CampaignInfluencer.org_id == org_id,
                CampaignInfluencer.deleted_at.is_(None),
            )
            cis = (await db.execute(ci_stmt)).scalars().all()
            for ci in cis:
                await self.remove(db, ci)

        elif isinstance(obj, Influencer):
            # Soft-delete all campaign influencers of this influencer
            ci_stmt = sa.select(CampaignInfluencer).where(
                CampaignInfluencer.influencer_id == obj.id,
                CampaignInfluencer.org_id == org_id,
                CampaignInfluencer.deleted_at.is_(None),
            )
            cis = (await db.execute(ci_stmt)).scalars().all()
            for ci in cis:
                await self.remove(db, ci)

        elif isinstance(obj, CampaignInfluencer):
            # Soft-delete deliverables
            deliv_stmt = sa.select(Deliverable).where(
                Deliverable.campaign_influencer_id == obj.id,
                Deliverable.org_id == org_id,
                Deliverable.deleted_at.is_(None),
            )
            delivs = (await db.execute(deliv_stmt)).scalars().all()
            for d in delivs:
                d.deleted_at = now

            # Soft-delete posts
            post_stmt = sa.select(Post).where(
                Post.campaign_influencer_id == obj.id,
                Post.org_id == org_id,
                Post.deleted_at.is_(None),
            )
            posts = (await db.execute(post_stmt)).scalars().all()
            for p in posts:
                p.deleted_at = now
                # Soft-delete metrics linked to the post
                metric_stmt = sa.select(Metric).where(
                    Metric.post_id == p.id,
                    Metric.org_id == org_id,
                    Metric.deleted_at.is_(None),
                )
                metrics = (await db.execute(metric_stmt)).scalars().all()
                for m in metrics:
                    m.deleted_at = now

            # Soft-delete metrics direct on CI (no post_id)
            metric_stmt = sa.select(Metric).where(
                Metric.campaign_influencer_id == obj.id,
                Metric.org_id == org_id,
                Metric.post_id.is_(None),
                Metric.deleted_at.is_(None),
            )
            metrics = (await db.execute(metric_stmt)).scalars().all()
            for m in metrics:
                m.deleted_at = now

            # Soft-delete insights (Insight has no post_id — it's scoped only
            # to the campaign_influencer, never to an individual post).
            insight_stmt = sa.select(Insight).where(
                Insight.campaign_influencer_id == obj.id,
                Insight.org_id == org_id,
                Insight.deleted_at.is_(None),
            )
            insights = (await db.execute(insight_stmt)).scalars().all()
            for ins in insights:
                ins.deleted_at = now

            # Soft-delete payments (they drop out of FY totals; restore brings
            # them back with the campaign).
            payment_stmt = sa.select(Payment).where(
                Payment.campaign_influencer_id == obj.id,
                Payment.org_id == org_id,
                Payment.deleted_at.is_(None),
            )
            for pay in (await db.execute(payment_stmt)).scalars().all():
                pay.deleted_at = now

        elif isinstance(obj, Agency):
            # Nullify agency_id on all campaign influencers (analogous to SET NULL)
            ci_stmt = sa.select(CampaignInfluencer).where(
                CampaignInfluencer.agency_id == obj.id,
                CampaignInfluencer.org_id == org_id,
            )
            cis = (await db.execute(ci_stmt)).scalars().all()
            for ci in cis:
                ci.agency_id = None

        await db.flush()

    async def get_archived(
        self, db: AsyncSession, obj_id: uuid.UUID, *, org_id: str
    ) -> ModelT | None:
        """Fetch a soft-deleted row (deleted_at set) — for restore."""
        result = await db.execute(
            select(self.model).where(
                self.model.id == obj_id,
                self.model.org_id == org_id,
                self.model.deleted_at.is_not(None),
            )
        )
        return result.scalar_one_or_none()

    async def list_archived(
        self, db: AsyncSession, *, org_id: str, skip: int = 0, limit: int = 100
    ) -> list[ModelT]:
        """List soft-deleted rows, most recently archived first."""
        stmt = (
            select(self.model)
            .where(self.model.org_id == org_id, self.model.deleted_at.is_not(None))
            .order_by(self.model.deleted_at.desc())
            .offset(skip)
            .limit(limit)
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def restore(self, db: AsyncSession, obj: ModelT) -> None:
        """Reverse a soft delete, cascading to children a Campaign owns."""
        import sqlalchemy as sa

        from app.models import (
            Campaign,
            CampaignInfluencer,
            Deliverable,
            Insight,
            Metric,
            Payment,
            Post,
        )

        org_id = obj.org_id
        obj.deleted_at = None

        if isinstance(obj, Campaign):
            ci_ids = (
                (
                    await db.execute(
                        sa.select(CampaignInfluencer.id).where(
                            CampaignInfluencer.campaign_id == obj.id,
                            CampaignInfluencer.org_id == org_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            await db.execute(
                sa.update(CampaignInfluencer)
                .where(
                    CampaignInfluencer.campaign_id == obj.id,
                    CampaignInfluencer.org_id == org_id,
                )
                .values(deleted_at=None)
            )
            if ci_ids:
                for model in (Deliverable, Post, Metric, Insight, Payment):
                    await db.execute(
                        sa.update(model)
                        .where(
                            model.campaign_influencer_id.in_(ci_ids),
                            model.org_id == org_id,
                        )
                        .values(deleted_at=None)
                    )

        await db.flush()
        # ``updated_at`` (onupdate=func.now()) is expired by the flush; reload it
        # so serializing the restored row doesn't lazy-load outside the session.
        await db.refresh(obj)
