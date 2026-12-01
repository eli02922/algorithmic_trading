import numpy as np
import pandas as pd
import pytest

from app.backtesting import backtest
from app.config import Settings
from app.fees import transaction_fee
from app.risk_management import daily_loss_limit_reached, position_size
from app.backtesting import _exit_fill


def make_bars(count: int = 220) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=count, freq="D")
    close = 100 + np.linspace(0, 25, count) + 4 * np.sin(np.arange(count) / 5)
    return pd.DataFrame(
        {
            "open": close * 0.999,
            "high": close * 1.015,
            "low": close * 0.985,
            "close": close,
            "volume": 1000 + (np.arange(count) % 30) * 50,
        },
        index=index,
    )


def test_position_size_respects_risk_budget_and_cash_without_leverage() -> None:
    qty = position_size(
        equity=10_000,
        available_cash=1_000,
        entry_price=100,
        stop_loss=90,
        risk_per_trade=0.01,
        fee_rate=0.001,
    )

    assert qty <= 10
    assert qty * (100 - 90) <= 100


def test_position_size_includes_scheduled_entry_and_stop_exit_fees() -> None:
    settings = Settings(fee_schedule="COL_FINANCIAL")
    entry_fee = lambda notional: transaction_fee(notional, "BUY", settings)
    exit_fee = lambda notional: transaction_fee(notional, "SELL", settings)
    qty = position_size(
        equity=10_000,
        available_cash=1_000,
        entry_price=100,
        stop_loss=90,
        risk_per_trade=0.01,
        entry_fee_calculator=entry_fee,
        exit_fee_calculator=exit_fee,
    )

    assert qty * 100 + entry_fee(qty * 100) <= 1_000
    assert (
        qty * 10 + entry_fee(qty * 100) + exit_fee(qty * 90)
        <= 100
    )


def test_daily_loss_limit_stops_new_entries_at_configured_threshold() -> None:
    assert daily_loss_limit_reached(10_000, 9_800, 0.02)
    assert not daily_loss_limit_reached(10_000, 9_801, 0.02)


def test_backtest_is_paper_only_and_reports_costs_and_metrics() -> None:
    settings = Settings(
        market="OTHER",
        currency="USD",
        starting_capital=10_000,
        fee_schedule="GENERIC",
        fee_rate=0.001,
        slippage_rate=0.0005,
    )
    result = backtest(make_bars(), "TEST", "combined", settings)

    assert result.symbol == "TEST"
    assert result.strategy == "combined"
    assert result.fee_schedule == "GENERIC"
    assert result.currency == "USD"
    assert result.starting_capital == 10_000
    assert result.total_fees >= 0
    assert result.max_drawdown_pct >= 0
    assert result.trades == len(result.trades_log)


def test_invalid_strategy_and_unsafe_limits_are_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown strategy"):
        backtest(make_bars(), "TEST", "not-a-strategy")
    with pytest.raises(ValueError, match="at most 1%"):
        Settings(risk_per_trade=0.02)


def test_exit_fill_honors_the_selected_strategy_and_intrabar_stop() -> None:
    settings = Settings(slippage_rate=0)
    position = {"stop_loss": 95.0, "take_profit": 110.0}
    bar = pd.Series({"open": 100.0, "low": 94.0, "high": 105.0})
    prior = pd.Series({"ema_crossover": -1, "combined": 0})

    price, reason = _exit_fill(position, bar, prior, settings, "ema_crossover")

    assert price == 95.0
    assert reason == "stop_loss"


def test_strategy_exit_is_not_borrowed_from_another_strategy() -> None:
    settings = Settings(slippage_rate=0)
    position = {"stop_loss": 90.0, "take_profit": 120.0}
    bar = pd.Series({"open": 100.0, "low": 99.0, "high": 101.0})
    prior = pd.Series({"ema_crossover": 0, "combined": -1})

    price, reason = _exit_fill(position, bar, prior, settings, "ema_crossover")

    assert price is None
    assert reason is None
