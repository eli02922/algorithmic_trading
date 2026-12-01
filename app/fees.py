from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from app.config import Settings

TradeSide = Literal["BUY", "SELL"]
_CENT = Decimal("0.01")


def transaction_fee(notional: float, side: TradeSide, settings: Settings) -> float:
    if notional < 0:
        raise ValueError("Trade notional cannot be negative.")
    if side not in {"BUY", "SELL"}:
        raise ValueError("Trade side must be BUY or SELL.")
    if settings.fee_schedule == "GENERIC":
        return notional * settings.fee_rate

    gross = Decimal(str(notional))
    commission = _money(gross * Decimal("0.0025"))
    vat = _money(commission * Decimal("0.12"))
    pse_transaction_fee = _money(gross * Decimal("0.00005"))
    sccp_fee = _money(gross * Decimal("0.0001"))
    sales_tax = _money(gross * Decimal("0.001")) if side == "SELL" else Decimal("0")
    return float(commission + vat + pse_transaction_fee + sccp_fee + sales_tax)


def _money(amount: Decimal) -> Decimal:
    return amount.quantize(_CENT, rounding=ROUND_HALF_UP)
