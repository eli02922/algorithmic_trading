import pytest

from app.config import Settings
from app.paper_execution import (
    CLOSED,
    OPEN,
    PENDING,
    PaperOrderStateError,
    paper_account_summary,
    propose_paper_order,
    transition_paper_order,
)
from app.strategies import Signal


def buy_signal(timestamp: str, symbol: str = "PAPERTEST") -> Signal:
    return Signal(
        symbol=symbol,
        strategy="combined",
        action="BUY",
        timestamp=timestamp,
        price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        risk_reward=2.0,
        reasons=("Test signal.",),
    )


@pytest.fixture
def settings() -> Settings:
    return Settings(
        starting_capital=10_000,
        fee_schedule="GENERIC",
        fee_rate=0,
        slippage_rate=0,
    )


def test_order_requires_approval_and_records_paper_close(settings: Settings) -> None:
    signal = buy_signal("2026-12-01T10:00:00+08:00")
    order, duplicate = propose_paper_order(signal, 10, settings)

    assert not duplicate
    assert order.status == PENDING
    assert order.quantity == 10
    reused, duplicate = propose_paper_order(signal, 20, settings)
    assert duplicate
    assert reused.id == order.id
    assert reused.quantity == 10

    opened = transition_paper_order(order.id, "approve", settings)
    assert opened.status == OPEN
    assert paper_account_summary(settings)["available_cash"] == 9_000
    with pytest.raises(PaperOrderStateError, match="Cannot reject"):
        transition_paper_order(order.id, "reject", settings)

    closed = transition_paper_order(order.id, "close", settings, exit_price=110)
    assert closed.status == CLOSED
    assert closed.realized_pnl == 100
    account = paper_account_summary(settings)
    assert account["available_cash"] == 10_000
    assert account["unallocated_profit_cash"] == 100
    assert account["portfolio_value_at_entry_prices"] == 10_100
    assert account["open_positions"] == []


def test_order_quantity_is_limited_by_per_trade_risk_and_cash(settings: Settings) -> None:
    with pytest.raises(ValueError, match="1% maximum risk"):
        propose_paper_order(buy_signal("2026-12-01T10:01:00+08:00"), 21, settings)

    with pytest.raises(ValueError, match="available paper cash"):
        propose_paper_order(
            Signal(
                symbol="CASH",
                strategy="combined",
                action="BUY",
                timestamp="2026-12-01T10:02:00+08:00",
                price=100.0,
                stop_loss=99.9,
                take_profit=100.2,
                risk_reward=2.0,
                reasons=("Cash test.",),
            ),
            1_000,
            settings,
        )


def test_col_fee_schedule_is_applied_to_paper_entry_and_exit() -> None:
    col_settings = Settings(
        starting_capital=10_000,
        fee_schedule="COL_FINANCIAL",
        slippage_rate=0,
    )
    order, _ = propose_paper_order(
        buy_signal("2026-12-01T10:01:30+08:00", symbol="COLFEES"),
        1,
        col_settings,
    )

    assert order.entry_fee == 0.30
    opened = transition_paper_order(order.id, "approve", col_settings)
    closed = transition_paper_order(order.id, "close", col_settings, exit_price=110)

    assert opened.status == OPEN
    assert closed.exit_fee == 0.44
    assert closed.realized_pnl == 9.26


def test_pending_and_open_orders_count_toward_position_limit(settings: Settings) -> None:
    first, _ = propose_paper_order(
        buy_signal("2026-12-01T10:03:00+08:00", symbol="LIMITA"), 10, settings
    )
    second, _ = propose_paper_order(
        buy_signal("2026-12-01T10:04:00+08:00", symbol="LIMITB"), 10, settings
    )
    with pytest.raises(ValueError, match="maximum number"):
        propose_paper_order(
            buy_signal("2026-12-01T10:05:00+08:00", symbol="LIMITC"), 10, settings
        )

    transition_paper_order(first.id, "cancel", settings)
    transition_paper_order(second.id, "cancel", settings)


def test_daily_realized_loss_limit_disables_new_paper_entries(settings: Settings) -> None:
    first, _ = propose_paper_order(
        buy_signal("2026-12-01T10:06:00+08:00", symbol="LOSS1"), 20, settings
    )
    transition_paper_order(first.id, "approve", settings)
    transition_paper_order(first.id, "close", settings, exit_price=95)

    second, _ = propose_paper_order(
        buy_signal("2026-12-01T10:07:00+08:00", symbol="LOSS2"), 19, settings
    )
    transition_paper_order(second.id, "approve", settings)
    transition_paper_order(second.id, "close", settings, exit_price=95)

    third, _ = propose_paper_order(
        buy_signal("2026-12-01T10:08:00+08:00", symbol="LOSS3"), 19, settings
    )
    transition_paper_order(third.id, "approve", settings)
    transition_paper_order(third.id, "close", settings, exit_price=95)

    account = paper_account_summary(settings)
    assert account["daily_loss_limit_reached"] is True
    with pytest.raises(ValueError, match="daily realized-loss limit"):
        propose_paper_order(
            buy_signal("2026-12-01T10:09:00+08:00", symbol="LOSS4"), 1, settings
        )
