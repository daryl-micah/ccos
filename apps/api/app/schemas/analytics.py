from datetime import date
from typing import Literal

from pydantic import BaseModel


class ScorecardCampaign(BaseModel):
    campaign_id: str
    name: str
    status: str
    start_date: date | None
    end_date: date | None
    spend: float
    revenue: float
    roas: float | None
    views: float
    engagement_rate: float | None


class OrgBenchmark(BaseModel):
    median_roas: float | None
    median_engagement_rate: float | None


class CreatorScorecard(BaseModel):
    influencer_id: str
    name: str
    city: str | None
    category: str | None
    campaigns: int
    spend: float
    revenue: float
    roas: float | None
    cpv: float | None
    views: float
    avg_engagement_rate: float | None
    avg_engagement_rate_reach: float | None
    on_time_rate: float | None
    posts_delivered: int
    posts_committed: int
    last_collaborated: date | None
    latest_followers: float | None
    repeat_candidate: bool
    org: OrgBenchmark
    rebook: Literal["yes", "maybe", "no", "insufficient_data"]
    reasons: list[str]
    per_campaign: list[ScorecardCampaign]
