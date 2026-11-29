"""google_connections and sheet_exports (Sheets push)

Revision ID: f06a5e3c91d2
Revises: c5d6e7f8a9b0
Create Date: 2026-11-29 00:00:00.000000

"""
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f06a5e3c91d2"
down_revision: str | None = "c5d6e7f8a9b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "google_connections",
        *_base_columns(),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("scopes", sa.Text(), nullable=False, server_default=""),
        sa.Column("refresh_token_enc", sa.Text(), nullable=True),
    )
    op.create_table(
        "sheet_exports",
        *_base_columns(),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("target_id", UUID(as_uuid=True), nullable=True),
        sa.Column("spreadsheet_id", sa.String(length=128), nullable=False),
        sa.Column("spreadsheet_url", sa.Text(), nullable=False),
        sa.Column("tab", sa.String(length=100), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
    )
    for table in ("google_connections", "sheet_exports"):
        for col in ("org_id", "user_id", "deleted_at"):
            op.create_index(op.f(f"ix_{table}_{col}"), table, [col], unique=False)
    # One live connection per (org, user).
    op.create_index(
        "uq_google_connections_org_user",
        "google_connections",
        ["org_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    # One sheet per (org, user, kind, target); coalesce so org-wide kinds (null target) collide too.
    op.create_index(
        "uq_sheet_exports_target",
        "sheet_exports",
        [
            "org_id",
            "user_id",
            "kind",
            sa.text("coalesce(target_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
        ],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("sheet_exports")
    op.drop_table("google_connections")
