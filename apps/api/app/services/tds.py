"""TDS suggestion and Indian financial-year helpers. Pure: no DB, no I/O.

CA VERIFICATION REQUIRED BEFORE SHIPPING. Sections, rates, thresholds and
their per-payee/per-FY semantics come from the product brief, not verified
law. Every rate/threshold is read from ``Settings`` (env-overridable), never
hard-coded here. The result is only a suggestion: the user may override the
payment's ``tds_amount`` and the manual value always wins.

Rules encoded (decision 6 of the payments plan):
- cash fees -> 194J, barter (benefit/perquisite) -> 194R; the two accumulate
  separately.
- per payee, per FY, per section: once cumulative paid (including this
  payment) goes strictly above the threshold, deduct on this payment plus any
  earlier payments in the FY that had no TDS deducted (catch-up).
- PAN missing -> higher of the section rate and the no-PAN rate (206AA).
- rounding: half-up to the rupee.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.core.config import Settings, settings
from app.models.enums import PanStatus, PaymentKind

CAVEAT = "Suggested - verify with your CA"

_FY_RE = re.compile(r"^(?:FY\s*)?(\d{4})-(\d{2})$")
_ZERO = Decimal("0.00")


def fy_start_year(d: date) -> int:
    """Start year of the Apr-Mar financial year containing ``d``."""
    return d.year if d.month >= 4 else d.year - 1


def fy_of(d: date) -> str:
    """``date(2026, 3, 31)`` -> ``"FY 2025-26"``."""
    y = fy_start_year(d)
    return f"FY {y}-{(y + 1) % 100:02d}"


def fy_bounds(fy: str) -> tuple[date, date]:
    """``"2025-26"`` or ``"FY 2025-26"`` -> (2025-04-01, 2026-03-31)."""
    m = _FY_RE.match(fy.strip())
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
        raise ValueError(f"Invalid financial year {fy!r}; expected e.g. 2025-26")
    y = int(m.group(1))
    return date(y, 4, 1), date(y + 1, 3, 31)


def priors(rows: Iterable[tuple[Decimal, Decimal]]) -> tuple[Decimal, Decimal]:
    """(prior_paid, prior_untaxed) from earlier ``(amount, tds_amount)`` rows.

    ``rows`` must be in payment order. Untaxed amounts before the last row
    that had TDS deducted are treated as covered by that row's catch-up.
    """
    paid = untaxed = _ZERO
    for amount, tds in rows:
        paid += amount
        untaxed = untaxed + amount if tds == 0 else _ZERO
    return paid, untaxed


@dataclass(frozen=True)
class TdsSuggestion:
    section: str
    rate: Decimal
    base: Decimal
    amount: Decimal
    reason: str


def suggest_tds(
    amount: Decimal,
    *,
    kind: str = PaymentKind.CASH,
    pan_status: str = PanStatus.MISSING,
    prior_paid: Decimal = _ZERO,
    prior_untaxed: Decimal = _ZERO,
    rules: Settings | None = None,
) -> TdsSuggestion:
    """Suggest TDS for one payment.

    ``prior_paid``: this payee's earlier paid amounts in the same FY and
    section. ``prior_untaxed``: the part of ``prior_paid`` on which no TDS was
    deducted (picked up as catch-up when the threshold is first crossed).
    """
    if amount <= 0:
        raise ValueError("amount must be positive")
    rules = rules or settings
    if kind == PaymentKind.BARTER:
        section, rate, threshold = "194R", rules.tds_194r_rate, rules.tds_194r_threshold
    else:
        section, rate, threshold = "194J", rules.tds_194j_rate, rules.tds_194j_threshold

    no_pan = pan_status == PanStatus.MISSING
    if no_pan:
        rate = max(rate, rules.tds_no_pan_rate)
    cumulative = prior_paid + amount
    threshold_applies = not no_pan or rules.tds_no_pan_floor_applies

    if threshold_applies and cumulative <= threshold:
        return TdsSuggestion(
            section,
            rate,
            _ZERO,
            _ZERO,
            f"FY total {cumulative:.2f} is within the {section} threshold of {threshold:.2f}",
        )

    base = (amount + prior_untaxed).quantize(Decimal("0.01"))
    tds = (base * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))
    parts = [f"{section} at {rate * 100:.0f}% on {base:.2f}"]
    if prior_untaxed > 0:
        parts.append(f"includes catch-up on {prior_untaxed:.2f} paid earlier without TDS")
    if no_pan:
        parts.append("no PAN on file (206AA higher rate)")
    return TdsSuggestion(section, rate, base, tds, "; ".join(parts))
