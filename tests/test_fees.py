import pytest

from app.config import Settings
from app.fees import transaction_fee


def test_col_fee_schedule_matches_published_buy_and_sell_examples() -> None:
    settings = Settings(fee_schedule="COL_FINANCIAL")

    assert transaction_fee(100_000, "BUY", settings) == 295.00
    assert transaction_fee(104_000, "SELL", settings) == 410.80


def test_col_fee_components_use_symmetric_arithmetic_rounding() -> None:
    settings = Settings(fee_schedule="COL_FINANCIAL")

    assert transaction_fee(1_000, "BUY", settings) == 2.95
    assert transaction_fee(2, "BUY", settings) == 0.01


def test_generic_fee_rate_is_used_only_for_generic_schedule() -> None:
    settings = Settings(fee_schedule="GENERIC", fee_rate=0.001)

    assert transaction_fee(1_000, "BUY", settings) == pytest.approx(1.0)
