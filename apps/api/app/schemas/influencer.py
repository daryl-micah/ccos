import re

from pydantic import BaseModel, Field, SecretStr, field_validator

from app.models.enums import PanStatus
from app.schemas.common import IDTimestamps


class InfluencerBase(BaseModel):
    name: str
    instagram_username: str | None = None
    youtube_channel: str | None = None
    youtube_channel_id: str | None = None
    city: str | None = None
    country: str | None = None
    category: str | None = None
    language: str | None = None
    manager_name: str | None = None
    email: str | None = None
    phone: str | None = None
    notes: str | None = None


class InfluencerCreate(InfluencerBase):
    pass


class InfluencerUpdate(BaseModel):
    name: str | None = None
    instagram_username: str | None = None
    youtube_channel: str | None = None
    youtube_channel_id: str | None = None
    city: str | None = None
    country: str | None = None
    category: str | None = None
    language: str | None = None
    manager_name: str | None = None
    email: str | None = None
    phone: str | None = None
    notes: str | None = None


class InfluencerOut(InfluencerBase, IDTimestamps):
    # Tax identity is read-only here; written via PATCH /influencers/{id}/tax.
    pan_last4: str | None = None
    pan_status: PanStatus = PanStatus.MISSING
    pan_holder_name: str | None = None
    gstin: str | None = None


PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_RE = re.compile(r"^(0[1-9]|[12][0-9]|3[0-8])[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def pan_last4(raw: str) -> str:
    """Validate a full PAN and return only its last 4 chars.

    Raises ``ValueError`` with a message that never contains the input.
    """
    pan = raw.strip().upper()
    if not PAN_RE.match(pan):
        raise ValueError("PAN must be 10 characters like ABCDE1234F")
    return pan[-4:]


class InfluencerTaxUpdate(BaseModel):
    """Write-only tax identity input.

    ``pan`` is the full PAN: the route validates it, keeps the last 4 chars and
    discards the rest (never stored, logged or echoed). It is a ``SecretStr``
    so it is masked in reprs/logs, and it is validated in the route rather
    than here because FastAPI's 422 body would echo a rejected input.
    Send ``pan: null`` to clear it.
    """

    pan: SecretStr | None = None
    pan_verified: bool | None = None
    pan_holder_name: str | None = Field(None, max_length=255)
    gstin: str | None = Field(None, max_length=15)

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().upper()
        if not GSTIN_RE.match(v):
            raise ValueError("GSTIN must be 15 characters, e.g. 27ABCDE1234F1Z5")
        return v
