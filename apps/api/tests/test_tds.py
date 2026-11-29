from datetime import date
from decimal import Decimal as D

import pytest

from app.core.config import Settings
from app.services.tds import fy_bounds, fy_of, priors, suggest_tds


def tds(amount, **kw):
    return suggest_tds(D(amount), **{"pan_status": "verified", **kw})


@pytest.mark.parametrize(
    ("d", "label"),
    [
        (date(2026, 3, 31), "FY 2025-26"),
        (date(2026, 4, 1), "FY 2026-27"),
        (date(2028, 2, 29), "FY 2027-28"),
        (date(2026, 1, 15), "FY 2025-26"),  # pre-April lands in the prior FY
        (date(2099, 12, 31), "FY 2099-00"),
    ],
)
def test_fy_of(d, label):
    assert fy_of(d) == label


def test_fy_bounds():
    assert fy_bounds("2025-26") == (date(2025, 4, 1), date(2026, 3, 31))
    assert fy_bounds("FY 2025-26") == fy_bounds("2025-26")
    for bad in ("2025-27", "2025", "FY25-26", ""):
        with pytest.raises(ValueError):
            fy_bounds(bad)


def test_194j_threshold_edge():
    # Strictly above the threshold triggers TDS (CA to confirm ">" vs ">=").
    assert tds("49999").amount == 0
    assert tds("50000").amount == 0
    s = tds("50001")
    assert (s.section, s.rate, s.amount) == ("194J", D("0.10"), D("5000.00"))


def test_catch_up_when_second_payment_crosses():
    s = tds("30000", prior_paid=D("30000"), prior_untaxed=D("30000"))
    assert s.base == D("60000.00")
    assert s.amount == D("6000.00")
    assert "catch-up" in s.reason


def test_194r_barter_threshold():
    assert tds("19999", kind="barter").amount == 0
    assert tds("20000", kind="barter").amount == 0
    s = tds("20001", kind="barter")
    assert (s.section, s.amount) == ("194R", D("2000.00"))
    # Same amount as cash stays under the 194J threshold: separate buckets.
    assert tds("20001", kind="cash").amount == 0


def test_no_pan_higher_rate():
    s = suggest_tds(D("60000"), pan_status="missing")
    assert (s.rate, s.amount) == (D("0.20"), D("12000.00"))
    assert tds("60000", pan_status="provided").rate == D("0.10")
    # Threshold still applies by default; turn it off to deduct from rupee one.
    assert suggest_tds(D("1000"), pan_status="missing").amount == 0
    rules = Settings(tds_no_pan_floor_applies=False)
    assert suggest_tds(D("1000"), pan_status="missing", rules=rules).amount == D("200.00")


def test_rounding_half_up_to_rupee_decimal_only():
    s = tds("33333.33", prior_paid=D("20000"))
    assert s.amount == D("3333.00")  # 3333.333 -> 3333
    s = tds("50005", prior_paid=D("0"))
    assert s.amount == D("5001.00")  # 5000.5 -> 5001 (half-up)
    assert isinstance(s.amount, D)


def test_config_override_changes_result():
    rules = Settings(tds_194j_threshold=D("10000"), tds_194j_rate=D("0.02"))
    assert tds("20000").amount == 0
    assert tds("20000", rules=rules).amount == D("400.00")


@pytest.mark.parametrize("amount", ["0", "-1"])
def test_non_positive_amount_rejected(amount):
    with pytest.raises(ValueError):
        tds(amount)


def test_priors_reset_after_taxed_row():
    rows = [(D("10000"), D("0")), (D("45000"), D("5500")), (D("2000"), D("0"))]
    assert priors(rows) == (D("57000"), D("2000"))
    assert priors([]) == (D("0"), D("0"))
