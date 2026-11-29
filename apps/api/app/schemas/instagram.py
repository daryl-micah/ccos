import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import IDTimestamps
from app.schemas.metric import MetricOut


class InstagramStatus(BaseModel):
    connected: bool
    username: str | None = None
    source: str | None = None
    # Official API (creator OAuth) is configured and switched on.
    official_enabled: bool = False


class ConnectLinkCreate(BaseModel):
    influencer_id: uuid.UUID


class ConnectLinkOut(BaseModel):
    url: str
    expires_at: datetime


class ConnectLinkInfo(BaseModel):
    influencer_name: str
    authorize_url: str
    expires_at: datetime


class InstagramConnectionOut(IDTimestamps):
    """Never carries the token."""

    influencer_id: uuid.UUID
    ig_user_id: str | None
    username: str | None
    status: str
    token_expires_at: datetime | None
    last_synced_at: datetime | None
    last_error: str | None


class InstagramPostOut(BaseModel):
    shortcode: str
    likes: int
    comments: int
    timestamp: datetime
    caption: str
    url: str


class InstagramSyncResult(BaseModel):
    username: str
    is_private: bool
    followers: int
    following: int
    post_count: int
    avg_likes: float
    avg_comments: float
    engagement_rate: float  # by followers
    engagement_rate_reach: float | None = None  # by views (video/reel)
    posting_frequency: float
    top_posts: list[InstagramPostOut]
    metrics: list[MetricOut]
