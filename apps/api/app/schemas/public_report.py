"""Public (unauthenticated) report payloads.

Explicit allowlist: every field here is safe to show a client. Built
field-by-field in services/public_report.py, never ``model_validate(orm)``,
so a new ORM column can't leak by accident. No ids, notes, owner, org,
budget, cost or metric source.
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PublicReportMeta(_Strict):
    requires_pin: bool
    agency_name: str | None
    agency_logo_url: str | None


class PublicReportRequest(_Strict):
    pin: str | None = Field(default=None, max_length=8)


class PublicCampaign(_Strict):
    name: str
    brand: str | None
    objective: str | None
    status: str
    start_date: date | None
    end_date: date | None


class PublicCreator(_Strict):
    name: str
    handle: str | None
    platform: str | None
    followers: float | None
    city: str | None
    status: str
    metrics: dict[str, float]


class PublicPost(_Strict):
    creator_index: int  # position in ``creators``; no ids leave the server
    url: str
    platform: str
    posted_at: datetime | None
    metrics: dict[str, float]


class PublicReport(_Strict):
    agency_name: str | None
    agency_logo_url: str | None
    campaign: PublicCampaign
    totals: dict[str, float]
    creators: list[PublicCreator]
    posts: list[PublicPost]
