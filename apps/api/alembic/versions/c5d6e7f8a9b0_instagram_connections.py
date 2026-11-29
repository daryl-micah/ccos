"""instagram_connections and posts.ig_media_id

Revision ID: c5d6e7f8a9b0
Revises: c3d4e5f6a7b8
Create Date: 2026-11-29 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5d6e7f8a9b0"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "instagram_connections",
        sa.Column("influencer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ig_user_id", sa.String(length=64), nullable=True),
        sa.Column("username", sa.String(length=255), nullable=True),
        sa.Column("scopes", sa.String(length=255), nullable=True),
        sa.Column("access_token_enc", sa.Text(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("link_token_hash", sa.String(length=64), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["influencer_id"], ["influencers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("influencer_id", "ig_user_id", "status", "link_token_hash", "org_id", "deleted_at"):
        op.create_index(
            op.f(f"ix_instagram_connections_{col}"), "instagram_connections", [col], unique=False
        )
    op.create_index(
        "uq_instagram_connections_org_ig_user",
        "instagram_connections",
        ["org_id", "ig_user_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.add_column("posts", sa.Column("ig_media_id", sa.String(length=64), nullable=True))
    op.create_index(
        "uq_posts_org_ig_media_id",
        "posts",
        ["org_id", "ig_media_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_posts_org_ig_media_id", table_name="posts")
    op.drop_column("posts", "ig_media_id")
    op.drop_index("uq_instagram_connections_org_ig_user", table_name="instagram_connections")
    for col in ("influencer_id", "ig_user_id", "status", "link_token_hash", "org_id", "deleted_at"):
        op.drop_index(op.f(f"ix_instagram_connections_{col}"), table_name="instagram_connections")
    op.drop_table("instagram_connections")
