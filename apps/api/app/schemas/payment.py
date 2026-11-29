import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.models.enums import PaymentKind, PaymentMode, PaymentStatus
from app.schemas.common import IDTimestamps

# Numeric(14, 2): exact to the paisa, never float.
_MONEY = {"max_digits": 14, "decimal_places": 2}


def check_payment(
    *,
    status: str,
    paid_on: date | None,
    mode: str | None,
    amount: Decimal,
    tds_amount: Decimal,
) -> None:
    """Row-level rules shared by create (schema) and patch (merged row)."""
    if status == PaymentStatus.PAID and (paid_on is None or mode is None):
        raise ValueError("A paid payment needs paid_on and mode")
    if tds_amount > amount:
        raise ValueError("tds_amount cannot exceed amount")


class PaymentCreate(BaseModel):
    # influencer_id is derived from the CI server-side, never accepted here.
    campaign_influencer_id: uuid.UUID
    amount: Decimal = Field(gt=0, **_MONEY)
    tds_amount: Decimal = Field(Decimal("0"), ge=0, **_MONEY)
    tds_section: str | None = Field(None, max_length=8)
    status: PaymentStatus = PaymentStatus.PENDING
    due_date: date | None = None
    paid_on: date | None = None
    mode: PaymentMode | None = None
    reference: str | None = Field(None, max_length=128)
    invoice_number: str | None = Field(None, max_length=64)
    kind: PaymentKind = PaymentKind.CASH
    notes: str | None = None

    @model_validator(mode="after")
    def _rules(self):
        check_payment(
            status=self.status,
            paid_on=self.paid_on,
            mode=self.mode,
            amount=self.amount,
            tds_amount=self.tds_amount,
        )
        return self


class PaymentUpdate(BaseModel):
    """Partial update; the route re-checks the merged row with ``check_payment``."""

    amount: Decimal | None = Field(None, gt=0, **_MONEY)
    tds_amount: Decimal | None = Field(None, ge=0, **_MONEY)
    tds_section: str | None = Field(None, max_length=8)
    status: PaymentStatus | None = None
    due_date: date | None = None
    paid_on: date | None = None
    mode: PaymentMode | None = None
    reference: str | None = Field(None, max_length=128)
    invoice_number: str | None = Field(None, max_length=64)
    kind: PaymentKind | None = None
    notes: str | None = None


class PaymentOut(IDTimestamps):
    campaign_influencer_id: uuid.UUID
    influencer_id: uuid.UUID
    amount: Decimal
    tds_amount: Decimal
    tds_section: str | None
    status: PaymentStatus
    due_date: date | None
    paid_on: date | None
    mode: PaymentMode | None
    reference: str | None
    invoice_number: str | None
    kind: PaymentKind
    notes: str | None


class TdsSuggestionOut(BaseModel):
    section: str
    rate: Decimal
    base: Decimal
    amount: Decimal
    reason: str
    fy: str
    caveat: str


class CiPaymentStatus(BaseModel):
    """Derived per campaign-creator payment position (no stored status column)."""

    campaign_influencer_id: uuid.UUID
    influencer_id: uuid.UUID
    influencer_name: str
    ci_status: str
    agreed: Decimal | None
    paid: Decimal
    scheduled: Decimal
    unplanned: Decimal
    status: str  # no_fee | unpaid | partial | paid | overpaid


class FySummaryRow(BaseModel):
    influencer_id: uuid.UUID
    influencer_name: str
    pan_last4: str | None
    pan_status: str
    gstin: str | None
    fy: str
    gross: Decimal
    tds: Decimal
    net: Decimal
    payments: int


class PendingPayouts(BaseModel):
    amount: Decimal
    creators: int
    oldest_due_date: date | None
    overdue: int


class PaymentSummary(BaseModel):
    fy: str | None
    rows: list[FySummaryRow]
    pending: PendingPayouts
