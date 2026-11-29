"""Creator payments ledger. Records only: no money movement.

Writes, row-level reads and TDS suggestions need an org admin
(``require_admin``); members can read derived totals (summary, ci-status).
"""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Tenant, get_tenant, require_admin
from app.core.database import get_db
from app.crud import CRUD
from app.models import CampaignInfluencer, Payment
from app.models.enums import PaymentKind, PaymentStatus
from app.schemas.payment import (
    CiPaymentStatus,
    PaymentCreate,
    PaymentOut,
    PaymentSummary,
    PaymentUpdate,
    TdsSuggestionOut,
    check_payment,
)
from app.services import payments
from app.services.tds import CAVEAT, fy_bounds, fy_of

router = APIRouter(prefix="/payments", tags=["payments"])
crud = CRUD(Payment)
ci_crud = CRUD(CampaignInfluencer)


def _fy_range(fy: str) -> tuple[date, date]:
    try:
        return fy_bounds(fy)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


async def _ci_or_404(db: AsyncSession, ci_id: uuid.UUID, org_id: str) -> CampaignInfluencer:
    ci = await ci_crud.get(db, ci_id, org_id=org_id)
    if ci is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "CampaignInfluencer not found")
    return ci


async def _payment_or_404(db: AsyncSession, payment_id: uuid.UUID, org_id: str) -> Payment:
    obj = await crud.get(db, payment_id, org_id=org_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    return obj


@router.get("/summary", response_model=PaymentSummary)
async def payment_summary(
    fy: str | None = Query(None, description="e.g. 2025-26; omit for every FY"),
    influencer_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Paid totals per creator per FY, plus the org's pending payouts."""
    if fy:
        _fy_range(fy)
    return {
        "fy": fy,
        "rows": await payments.fy_summary(db, tenant.org_id, fy=fy, influencer_id=influencer_id),
        "pending": await payments.pending_payouts(db, tenant.org_id),
    }


@router.get("/ci-status", response_model=list[CiPaymentStatus])
async def ci_status(
    campaign_id: uuid.UUID | None = None,
    campaign_influencer_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Derived agreed / paid / scheduled / unplanned per campaign creator."""
    return await payments.ci_statuses(
        db,
        tenant.org_id,
        campaign_id=campaign_id,
        campaign_influencer_id=campaign_influencer_id,
    )


@router.get("/tds-suggestion", response_model=TdsSuggestionOut)
async def tds_suggestion(
    campaign_influencer_id: uuid.UUID,
    amount: Decimal = Query(gt=0, max_digits=14, decimal_places=2),
    paid_on: date | None = None,
    kind: PaymentKind = PaymentKind.CASH,
    payment_id: uuid.UUID | None = Query(None, description="Payment being edited (excluded)"),
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(require_admin),
):
    ci = await _ci_or_404(db, campaign_influencer_id, tenant.org_id)
    paid_on = paid_on or date.today()
    s = await payments.suggest_for_ci(
        db,
        tenant.org_id,
        ci,
        amount=amount,
        paid_on=paid_on,
        kind=kind,
        exclude_payment_id=payment_id,
    )
    return TdsSuggestionOut(
        section=s.section,
        rate=s.rate,
        base=s.base,
        amount=s.amount,
        reason=s.reason,
        fy=fy_of(paid_on),
        caveat=CAVEAT,
    )


@router.get("", response_model=list[PaymentOut])
async def list_payments(
    campaign_influencer_id: uuid.UUID | None = None,
    influencer_id: uuid.UUID | None = None,
    status_: PaymentStatus | None = Query(None, alias="status"),
    fy: str | None = Query(None, description="e.g. 2025-26 (by paid_on)"),
    skip: int = 0,
    limit: int = Query(100, le=500),
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(require_admin),
):
    extra = []
    if fy:
        lo, hi = _fy_range(fy)
        extra.append(Payment.paid_on.between(lo, hi))
    return await crud.list(
        db,
        org_id=tenant.org_id,
        skip=skip,
        limit=limit,
        filters={
            "campaign_influencer_id": campaign_influencer_id,
            "influencer_id": influencer_id,
            "status": status_,
        },
        extra_where=extra,
    )


@router.post("", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
async def create_payment(
    data: PaymentCreate,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(require_admin),
):
    ci = await _ci_or_404(db, data.campaign_influencer_id, tenant.org_id)
    obj = Payment(**data.model_dump(), influencer_id=ci.influencer_id, org_id=tenant.org_id)
    db.add(obj)
    await db.flush()
    await db.refresh(obj)
    return obj


@router.patch("/{payment_id}", response_model=PaymentOut)
async def update_payment(
    payment_id: uuid.UUID,
    data: PaymentUpdate,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(require_admin),
):
    obj = await _payment_or_404(db, payment_id, tenant.org_id)
    changes = data.model_dump(exclude_unset=True)
    for f in ("status", "amount", "tds_amount", "kind"):
        if f in changes and changes[f] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{f} cannot be null")
    checked = ("status", "paid_on", "mode", "amount", "tds_amount")
    try:
        check_payment(**{f: changes.get(f, getattr(obj, f)) for f in checked})
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return await crud.update(db, obj, data)


@router.delete("/{payment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_payment(
    payment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(require_admin),
):
    obj = await _payment_or_404(db, payment_id, tenant.org_id)
    if obj.status == PaymentStatus.PAID:
        # Keeps FY totals and past CSVs reproducible.
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Paid payments can't be deleted; set status to cancelled"
        )
    await crud.remove(db, obj)
