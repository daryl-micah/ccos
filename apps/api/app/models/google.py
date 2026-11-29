import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, OrgScopedMixin, SoftDeleteMixin, TimestampMixin, UUIDMixin


class GoogleConnection(Base, UUIDMixin, OrgScopedMixin, TimestampMixin, SoftDeleteMixin):
    """A user's Google OAuth grant (scope drive.file), per (org, user).

    Per user, not per org, so one employee leaving doesn't expose the others'
    Drives. Only the refresh token is stored, Fernet-encrypted; access tokens
    are minted on demand and never persisted. Disconnect blanks the token and
    soft-deletes the row.
    """

    __tablename__ = "google_connections"

    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scopes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)


class SheetExport(Base, UUIDMixin, OrgScopedMixin, TimestampMixin, SoftDeleteMixin):
    """The spreadsheet a user's export of (kind, target) syncs into.

    One row per (org_id, user_id, kind, target_id); target_id is null for
    org-wide kinds (tracker). Re-sync overwrites ``tab`` only.
    """

    __tablename__ = "sheet_exports"

    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    spreadsheet_id: Mapped[str] = mapped_column(String(128), nullable=False)
    spreadsheet_url: Mapped[str] = mapped_column(Text, nullable=False)
    tab: Mapped[str] = mapped_column(String(100), nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
