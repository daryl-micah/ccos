import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    Base,
    OrgScopedMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDMixin,
)
from app.models.enums import PaymentKind, PaymentStatus


class Payment(Base, UUIDMixin, OrgScopedMixin, TimestampMixin, SoftDeleteMixin):
    """One payment event (instalment) owed/paid to a creator for a campaign.

    A ledger row, not a measurement — so it lives here, not in ``Metric``.
    The agreed fee stays on ``CampaignInfluencer.cost``.
    """

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
        CheckConstraint("tds_amount >= 0 AND tds_amount <= amount", name="ck_payments_tds_range"),
        CheckConstraint(
            "status <> 'paid' OR paid_on IS NOT NULL", name="ck_payments_paid_has_date"
        ),
        Index("ix_payments_org_influencer_paid_on", "org_id", "influencer_id", "paid_on"),
        Index("ix_payments_org_status", "org_id", "status"),
    )

    campaign_influencer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_influencers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Denormalized from the CI (like org_id) for per-creator FY roll-ups.
    influencer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("influencers.id", ondelete="CASCADE"),
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tds_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0"), server_default=text("0")
    )
    tds_section: Mapped[str | None] = mapped_column(String(8), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=PaymentStatus.PENDING)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    invoice_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default=PaymentKind.CASH)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    campaign_influencer: Mapped["CampaignInfluencer"] = relationship(  # noqa: F821
        back_populates="payments"
    )
