from enum import StrEnum


class CampaignStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    COMPLETED = "completed"


class CampaignInfluencerStatus(StrEnum):
    PLANNED = "planned"
    NEGOTIATING = "negotiating"
    CONFIRMED = "confirmed"
    POSTED = "posted"
    COMPLETED = "completed"


class DeliverableType(StrEnum):
    REEL = "reel"
    STORY = "story"
    CAROUSEL = "carousel"
    YOUTUBE_SHORT = "youtube_short"
    YOUTUBE_VIDEO = "youtube_video"


class DeliverableStatus(StrEnum):
    PENDING = "pending"
    POSTED = "posted"
    COMPLETED = "completed"


class Platform(StrEnum):
    INSTAGRAM = "instagram"
    YOUTUBE = "youtube"
    OTHER = "other"


class MetricSource(StrEnum):
    MANUAL = "manual"
    INSTAGRAM = "instagram"
    YOUTUBE = "youtube"
    FIREBASE = "firebase"
    APPSFLYER = "appsflyer"
    BRANCH = "branch"
    CALCULATED = "calculated"


class PaymentStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"
    CANCELLED = "cancelled"


class PaymentMode(StrEnum):
    BANK_TRANSFER = "bank_transfer"
    UPI = "upi"
    CHEQUE = "cheque"
    CASH = "cash"
    OTHER = "other"


class PaymentKind(StrEnum):
    CASH = "cash"
    BARTER = "barter"


class PanStatus(StrEnum):
    MISSING = "missing"
    PROVIDED = "provided"
    VERIFIED = "verified"
