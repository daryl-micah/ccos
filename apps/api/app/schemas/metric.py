import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, field_validator

from app.models.enums import MetricSource
from app.schemas.common import IDTimestamps


class MetricBase(BaseModel):
    campaign_influencer_id: uuid.UUID | None = None
    influencer_id: uuid.UUID | None = None
    post_id: uuid.UUID | None = None
    metric_name: str
    metric_value: Decimal
    source: MetricSource = MetricSource.MANUAL
    captured_at: datetime | None = None


def _not_verified(v: MetricSource | None) -> MetricSource | None:
    # "Verified" means creator-authorized Graph data; users can't mint it.
    if v == MetricSource.INSTAGRAM_API:
        raise ValueError("instagram_api metrics come only from the official sync")
    return v


class MetricCreate(MetricBase):
    _check_source = field_validator("source")(_not_verified)


class MetricUpdate(BaseModel):
    metric_name: str | None = None
    metric_value: Decimal | None = None
    source: MetricSource | None = None
    captured_at: datetime | None = None

    _check_source = field_validator("source")(_not_verified)


class MetricOut(MetricBase, IDTimestamps):
    captured_at: datetime
