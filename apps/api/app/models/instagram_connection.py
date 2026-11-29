import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    Base,
    OrgScopedMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDMixin,
)
from app.models.enums import InstagramConnectionStatus


class InstagramConnection(Base, UUIDMixin, OrgScopedMixin, TimestampMixin, SoftDeleteMixin):
    """A creator's own Instagram professional account, authorized via official
    OAuth (Instagram API with Instagram Login).

    Created ``pending`` when an org user makes a connect link; the creator
    completing OAuth fills in the account and token and flips it ``active``.
    The token is Fernet-encrypted (``services/instagram_api.py``) and never
    leaves the API.
    """

    __tablename__ = "instagram_connections"
    __table_args__ = (
        Index(
            "uq_instagram_connections_org_ig_user",
            "org_id",
            "ig_user_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    influencer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("influencers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ig_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scopes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    access_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=InstagramConnectionStatus.PENDING, index=True
    )
    # sha256 of the single-use connect-link token; cleared once consumed.
    link_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    influencer: Mapped["Influencer"] = relationship()  # noqa: F821
