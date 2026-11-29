"""payments ledger + influencer tax identity

Revision ID: e7a1c9d40b52
Revises: b2c3d4e5f6a7
Create Date: 2026-11-29 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7a1c9d40b52"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "payments",
        sa.Column("campaign_influencer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("influencer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("tds_amount", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("tds_section", sa.String(length=8), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("mode", sa.String(length=16), nullable=True),
        sa.Column("reference", sa.String(length=128), nullable=True),
        sa.Column("invoice_number", sa.String(length=64), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
        sa.CheckConstraint(
            "tds_amount >= 0 AND tds_amount <= amount", name="ck_payments_tds_range"
        ),
        sa.CheckConstraint(
            "status <> 'paid' OR paid_on IS NOT NULL", name="ck_payments_paid_has_date"
        ),
        sa.ForeignKeyConstraint(
            ["campaign_influencer_id"], ["campaign_influencers.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["influencer_id"], ["influencers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_payments_campaign_influencer_id"), "payments", ["campaign_influencer_id"]
    )
    op.create_index(op.f("ix_payments_org_id"), "payments", ["org_id"])
    op.create_index(op.f("ix_payments_deleted_at"), "payments", ["deleted_at"])
    op.create_index(
        "ix_payments_org_influencer_paid_on", "payments", ["org_id", "influencer_id", "paid_on"]
    )
    op.create_index("ix_payments_org_status", "payments", ["org_id", "status"])

    # No backfill: every existing creator starts with pan_status=missing.
    op.add_column("influencers", sa.Column("pan_last4", sa.String(length=4), nullable=True))
    op.add_column(
        "influencers",
        sa.Column("pan_status", sa.String(length=16), server_default="missing", nullable=False),
    )
    op.add_column("influencers", sa.Column("pan_holder_name", sa.String(length=255), nullable=True))
    op.add_column("influencers", sa.Column("gstin", sa.String(length=15), nullable=True))


def downgrade() -> None:
    op.drop_column("influencers", "gstin")
    op.drop_column("influencers", "pan_holder_name")
    op.drop_column("influencers", "pan_status")
    op.drop_column("influencers", "pan_last4")
    op.drop_index("ix_payments_org_status", table_name="payments")
    op.drop_index("ix_payments_org_influencer_paid_on", table_name="payments")
    op.drop_index(op.f("ix_payments_deleted_at"), table_name="payments")
    op.drop_index(op.f("ix_payments_org_id"), table_name="payments")
    op.drop_index(op.f("ix_payments_campaign_influencer_id"), table_name="payments")
    op.drop_table("payments")
