"""Payments ledger read side: per-CI position, FY roll-up, pending payouts,
TDS suggestion context and the accountant CSV.

Nothing here is stored: payment status per creator and FY totals are derived
at query time (FY by ``paid_on``, Apr-Mar). Every query filters by
``org_id`` and ``deleted_at IS NULL``.
"""

import csv
import io
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import case, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud import owner_where
from app.models import Campaign, CampaignInfluencer, Influencer, Payment
from app.models.enums import CampaignInfluencerStatus, PaymentStatus
from app.services.tds import CAVEAT, TdsSuggestion, fy_bounds, fy_of, priors, suggest_tds

_ZERO = Decimal("0.00")

# CI statuses where the agreed fee is committed, so any unscheduled remainder
# counts towards pending payouts.
COMMITTED = (
    CampaignInfluencerStatus.CONFIRMED,
    CampaignInfluencerStatus.POSTED,
    CampaignInfluencerStatus.COMPLETED,
)


def _sum_status(status: PaymentStatus):
    return func.coalesce(func.sum(case((Payment.status == status, Payment.amount), else_=0)), 0)


def position(agreed: Decimal | None, paid: Decimal, scheduled: Decimal) -> tuple[Decimal, str]:
    """(unplanned remainder, derived status) for one campaign creator."""
    unplanned = max(agreed - paid - scheduled, _ZERO) if agreed is not None else _ZERO
    if agreed is None:
        status = "no_fee"
    elif paid == 0:
        status = "unpaid"
    elif paid < agreed:
        status = "partial"
    elif paid == agreed:
        status = "paid"
    else:
        status = "overpaid"  # cost edited after paying: surface, don't hide
    return unplanned, status


async def ci_statuses(
    db: AsyncSession,
    org_id: str,
    *,
    campaign_id: uuid.UUID | None = None,
    campaign_influencer_id: uuid.UUID | None = None,
    owner: str | None = None,
) -> list[dict]:
    """Agreed / paid / scheduled / unplanned per campaign creator."""
    stmt = (
        select(
            CampaignInfluencer,
            Influencer.name,
            _sum_status(PaymentStatus.PAID).label("paid"),
            _sum_status(PaymentStatus.PENDING).label("scheduled"),
        )
        .join(Influencer, Influencer.id == CampaignInfluencer.influencer_id)
        .join(Campaign, Campaign.id == CampaignInfluencer.campaign_id)
        .outerjoin(
            Payment,
            (Payment.campaign_influencer_id == CampaignInfluencer.id)
            & (Payment.org_id == org_id)
            & Payment.deleted_at.is_(None),
        )
        .where(
            CampaignInfluencer.org_id == org_id,
            CampaignInfluencer.deleted_at.is_(None),
            Campaign.deleted_at.is_(None),
            *owner_where(Campaign, owner),
        )
        .group_by(CampaignInfluencer.id, Influencer.name)
        .order_by(Influencer.name)
    )
    if campaign_id is not None:
        stmt = stmt.where(CampaignInfluencer.campaign_id == campaign_id)
    if campaign_influencer_id is not None:
        stmt = stmt.where(CampaignInfluencer.id == campaign_influencer_id)

    out = []
    for ci, name, paid, scheduled in (await db.execute(stmt)).all():
        agreed = ci.cost
        paid, scheduled = Decimal(paid).quantize(_ZERO), Decimal(scheduled).quantize(_ZERO)
        unplanned, status = position(agreed, paid, scheduled)
        out.append(
            {
                "campaign_influencer_id": ci.id,
                "influencer_id": ci.influencer_id,
                "influencer_name": name,
                "ci_status": ci.status,
                "agreed": agreed,
                "paid": paid,
                "scheduled": scheduled,
                "unplanned": unplanned,
                "status": status,
            }
        )
    return out


async def pending_payouts(
    db: AsyncSession, org_id: str, owner: str | None = None, today: date | None = None
) -> dict:
    """Pending rows + unscheduled remainder on committed creators."""
    today = today or date.today()
    rows = (
        await db.execute(
            select(Payment.influencer_id, Payment.amount, Payment.due_date)
            .join(CampaignInfluencer, CampaignInfluencer.id == Payment.campaign_influencer_id)
            .join(Campaign, Campaign.id == CampaignInfluencer.campaign_id)
            .where(
                Payment.org_id == org_id,
                Payment.deleted_at.is_(None),
                Payment.status == PaymentStatus.PENDING,
                CampaignInfluencer.deleted_at.is_(None),
                Campaign.deleted_at.is_(None),
                *owner_where(Campaign, owner),
            )
        )
    ).all()
    amount = sum((r.amount for r in rows), _ZERO)
    creators = {r.influencer_id for r in rows}
    dues = [r.due_date for r in rows if r.due_date is not None]
    for s in await ci_statuses(db, org_id, owner=owner):
        if s["ci_status"] in COMMITTED and s["unplanned"] > 0:
            amount += s["unplanned"]
            creators.add(s["influencer_id"])
    return {
        "amount": amount,
        "creators": len(creators),
        "oldest_due_date": min(dues) if dues else None,
        "overdue": sum(1 for d in dues if d < today),
    }


async def fy_summary(
    db: AsyncSession,
    org_id: str,
    *,
    fy: str | None = None,
    influencer_id: uuid.UUID | None = None,
) -> list[dict]:
    """Paid totals per creator per FY (Apr-Mar by ``paid_on``)."""
    fy_year = case(
        (extract("month", Payment.paid_on) >= 4, extract("year", Payment.paid_on)),
        else_=extract("year", Payment.paid_on) - 1,
    ).label("fy_year")
    stmt = (
        select(
            Payment.influencer_id,
            Influencer.name,
            Influencer.pan_last4,
            Influencer.pan_status,
            Influencer.gstin,
            fy_year,
            func.sum(Payment.amount),
            func.sum(Payment.tds_amount),
            func.count(),
        )
        .join(Influencer, Influencer.id == Payment.influencer_id)
        .where(
            Payment.org_id == org_id,
            Influencer.org_id == org_id,
            Payment.deleted_at.is_(None),
            Payment.status == PaymentStatus.PAID,
        )
        .group_by(
            Payment.influencer_id,
            Influencer.name,
            Influencer.pan_last4,
            Influencer.pan_status,
            Influencer.gstin,
            fy_year,
        )
        .order_by(fy_year.desc(), Influencer.name)
    )
    if fy:
        lo, hi = fy_bounds(fy)
        stmt = stmt.where(Payment.paid_on.between(lo, hi))
    if influencer_id is not None:
        stmt = stmt.where(Payment.influencer_id == influencer_id)

    out = []
    for inf_id, name, last4, pan_status, gstin, year, gross, tds, n in (
        await db.execute(stmt)
    ).all():
        out.append(
            {
                "influencer_id": inf_id,
                "influencer_name": name,
                "pan_last4": last4,
                "pan_status": pan_status,
                "gstin": gstin,
                "fy": fy_of(date(int(year), 4, 1)),
                "gross": gross,
                "tds": tds,
                "net": gross - tds,
                "payments": n,
            }
        )
    return out


async def suggest_for_ci(
    db: AsyncSession,
    org_id: str,
    ci: CampaignInfluencer,
    *,
    amount: Decimal,
    paid_on: date,
    kind: str,
    exclude_payment_id: uuid.UUID | None = None,
) -> TdsSuggestion:
    """TDS suggestion for a new/edited payment, using this payee's FY history."""
    inf = await db.get(Influencer, ci.influencer_id)
    lo, _hi = fy_bounds(fy_of(paid_on))
    stmt = (
        select(Payment.amount, Payment.tds_amount)
        .where(
            Payment.org_id == org_id,
            Payment.influencer_id == ci.influencer_id,
            Payment.deleted_at.is_(None),
            Payment.status == PaymentStatus.PAID,
            Payment.kind == kind,
            Payment.paid_on.between(lo, paid_on),
        )
        .order_by(Payment.paid_on, Payment.created_at)
    )
    if exclude_payment_id is not None:
        stmt = stmt.where(Payment.id != exclude_payment_id)
    prior_paid, prior_untaxed = priors((await db.execute(stmt)).all())
    return suggest_tds(
        amount,
        kind=kind,
        pan_status=inf.pan_status,
        prior_paid=prior_paid,
        prior_untaxed=prior_untaxed,
    )


CSV_HEADER = [
    "FY",
    "Creator",
    "PAN last4",
    "PAN status",
    "GSTIN",
    "Campaign",
    "Invoice no.",
    "Paid on",
    "Mode",
    "Reference",
    "Gross",
    "TDS section",
    "TDS suggested",
    "TDS deducted",
    "Net",
    "Note",
]


def _cell(value) -> str:
    """Stringify (Decimal stays exact) and defuse spreadsheet formulas."""
    s = "" if value is None else str(value)
    if s and s[0] in "=+-@\t\r":
        return "'" + s
    return s


async def build_payments_csv(db: AsyncSession, org_id: str, fy: str) -> tuple[bytes, str]:
    """One row per paid payment in ``fy``, for the accountant (Excel-openable)."""
    lo, hi = fy_bounds(fy)
    rows = (
        await db.execute(
            select(Payment, Influencer, Campaign.name)
            .join(Influencer, Influencer.id == Payment.influencer_id)
            .join(CampaignInfluencer, CampaignInfluencer.id == Payment.campaign_influencer_id)
            .join(Campaign, Campaign.id == CampaignInfluencer.campaign_id)
            .where(
                Payment.org_id == org_id,
                Influencer.org_id == org_id,
                Payment.deleted_at.is_(None),
                Payment.status == PaymentStatus.PAID,
                Payment.paid_on.between(lo, hi),
            )
            .order_by(Influencer.name, Payment.paid_on, Payment.created_at)
        )
    ).all()

    buf = io.StringIO()
    buf.write("﻿")  # BOM so Excel reads UTF-8 (₹, non-Latin names)
    w = csv.writer(buf)
    w.writerow(CSV_HEADER)
    # Replay each payee's FY history in order so "TDS suggested" matches what
    # the live suggestion would have said when the payment was recorded.
    history: dict[tuple, list[tuple[Decimal, Decimal]]] = {}
    label = fy_of(lo)
    for pay, inf, campaign_name in rows:
        prev = history.setdefault((pay.influencer_id, pay.kind), [])
        prior_paid, prior_untaxed = priors(prev)
        suggested = suggest_tds(
            pay.amount,
            kind=pay.kind,
            pan_status=inf.pan_status,
            prior_paid=prior_paid,
            prior_untaxed=prior_untaxed,
        )
        prev.append((pay.amount, pay.tds_amount))
        w.writerow(
            [
                _cell(v)
                for v in (
                    label,
                    inf.name,
                    inf.pan_last4,
                    inf.pan_status,
                    inf.gstin,
                    campaign_name,
                    pay.invoice_number,
                    pay.paid_on.isoformat(),
                    pay.mode,
                    pay.reference,
                    pay.amount,
                    pay.tds_section or suggested.section,
                    suggested.amount,
                    pay.tds_amount,
                    pay.amount - pay.tds_amount,
                    CAVEAT,
                )
            ]
        )
    return buf.getvalue().encode("utf-8"), f"payments-{label.replace(' ', '-')}.csv"
