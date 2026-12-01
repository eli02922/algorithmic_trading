from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class RiskLimits:
    risk_per_trade: float = 0.01
    daily_loss_limit: float = 0.02
    max_open_positions: int = 2

    def __post_init__(self) -> None:
        if not 0 < self.risk_per_trade <= 0.01:
            raise ValueError("Risk per trade must be at most 1% of equity.")
        if not 0 < self.daily_loss_limit <= 0.02:
            raise ValueError("Daily loss limit must be at most 2% of equity.")
        if not 1 <= self.max_open_positions <= 2:
            raise ValueError("Maximum open positions must be between 1 and 2.")


def position_size(
    equity: float,
    available_cash: float,
    entry_price: float,
    stop_loss: float,
    risk_per_trade: float = 0.01,
    fee_rate: float = 0.0,
    entry_fee_calculator: Callable[[float], float] | None = None,
    exit_fee_calculator: Callable[[float], float] | None = None,
) -> float:
    values = (equity, available_cash, entry_price, stop_loss, risk_per_trade, fee_rate)
    if any(value < 0 for value in values):
        raise ValueError("Position sizing inputs cannot be negative.")
    if equity == 0 or available_cash == 0:
        return 0.0
    if entry_price <= stop_loss:
        raise ValueError("A long position's stop loss must be below its entry price.")
    if not 0 < risk_per_trade <= 0.01:
        raise ValueError("Risk per trade must be greater than zero and at most 1%.")
    if fee_rate >= 1:
        raise ValueError("Fee rate must be less than 100%.")

    risk_budget = equity * risk_per_trade
    if entry_fee_calculator is None and exit_fee_calculator is None:
        quantity_by_risk = risk_budget / (entry_price - stop_loss)
        quantity_by_cash = available_cash / (entry_price * (1 + fee_rate))
        return max(0.0, min(quantity_by_risk, quantity_by_cash))
    if entry_fee_calculator is None or exit_fee_calculator is None:
        raise ValueError("Both entry and exit fee calculators must be provided.")

    low = 0.0
    high = min(
        risk_budget / (entry_price - stop_loss),
        available_cash / entry_price,
    )
    for _ in range(64):
        quantity = (low + high) / 2
        entry_notional = quantity * entry_price
        exit_notional = quantity * stop_loss
        within_risk = (
            quantity * (entry_price - stop_loss)
            + entry_fee_calculator(entry_notional)
            + exit_fee_calculator(exit_notional)
            <= risk_budget
        )
        within_cash = entry_notional + entry_fee_calculator(entry_notional) <= available_cash
        if within_risk and within_cash:
            low = quantity
        else:
            high = quantity
    return low


def daily_loss_limit_reached(day_start_equity: float, current_equity: float, limit: float) -> bool:
    if day_start_equity <= 0:
        raise ValueError("Day-start equity must be greater than zero.")
    if not 0 < limit <= 0.02:
        raise ValueError("Daily loss limit must be greater than zero and at most 2%.")
    return current_equity <= day_start_equity * (1 - limit)
