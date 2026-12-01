from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from app.config import Settings
from app.fees import transaction_fee
from app.risk_management import daily_loss_limit_reached, position_size
from app.strategies import STRATEGIES, strategy_events

ATR_STOP_MULTIPLE = 1.5


@dataclass(frozen=True)
class BacktestResult:
    symbol: str
    strategy: str
    fee_schedule: str
    currency: str
    starting_capital: float
    ending_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    trades: int
    win_rate_pct: float
    total_fees: float
    trades_log: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def backtest(
    bars: pd.DataFrame,
    symbol: str,
    strategy: str,
    settings: Settings | None = None,
) -> BacktestResult:
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown strategy '{strategy}'. Choose one of: {', '.join(STRATEGIES)}.")
    settings = settings or Settings()
    data = strategy_events(bars)

    cash = settings.starting_capital
    position: dict[str, float | str] | None = None
    trades: list[dict[str, Any]] = []
    equity_curve = [cash]
    total_fees = 0.0
    halted_day: object | None = None
    day_start_equity = cash
    event_column = "macd_strategy" if strategy == "macd" else strategy

    for index in range(1, len(data)):
        previous = data.iloc[index - 1]
        bar = data.iloc[index]
        current_timestamp = data.index[index]
        previous_timestamp = data.index[index - 1]
        current_day = (
            current_timestamp.date()
            if hasattr(current_timestamp, "date")
            else current_timestamp
        )
        previous_day = (
            previous_timestamp.date()
            if hasattr(previous_timestamp, "date")
            else previous_timestamp
        )
        if current_day != previous_day:
            day_start_equity = equity_curve[-1]
            halted_day = None

        if position is not None:
            exit_price, exit_reason = _exit_fill(
                position, bar, previous, settings, event_column
            )
            if exit_price is not None:
                qty = float(position["quantity"])
                exit_fee = transaction_fee(qty * exit_price, "SELL", settings)
                cash += qty * exit_price - exit_fee
                total_fees += exit_fee
                net_pnl = float(position["entry_net_cost"]) * -1 + qty * exit_price - exit_fee
                trades.append(
                    {
                        "entry_time": str(position["entry_time"]),
                        "exit_time": str(data.index[index]),
                        "entry_price": float(position["entry_price"]),
                        "exit_price": exit_price,
                        "quantity": qty,
                        "net_pnl": net_pnl,
                        "exit_reason": exit_reason,
                        "fees": float(position["entry_fee"]) + exit_fee,
                    }
                )
                position = None

        mark_to_market = cash
        if position is not None:
            mark_to_market += float(position["quantity"]) * float(bar["close"])
        equity_curve.append(mark_to_market)

        if daily_loss_limit_reached(day_start_equity, mark_to_market, settings.daily_loss_limit):
            halted_day = current_day

        if position is not None or halted_day == current_day:
            continue
        if int(previous[event_column]) != 1:
            continue
        if pd.isna(previous["atr_14"]) or float(previous["atr_14"]) <= 0:
            continue

        entry_price = float(bar["open"]) * (1 + settings.slippage_rate)
        stop_loss = entry_price - ATR_STOP_MULTIPLE * float(previous["atr_14"])
        if entry_price - stop_loss <= 0:
            continue
        quantity = position_size(
            equity=mark_to_market,
            available_cash=cash,
            entry_price=entry_price,
            stop_loss=stop_loss,
            risk_per_trade=settings.risk_per_trade,
            fee_rate=settings.fee_rate,
            entry_fee_calculator=lambda notional: transaction_fee(notional, "BUY", settings),
            exit_fee_calculator=lambda notional: transaction_fee(notional, "SELL", settings),
        )
        if quantity <= 0:
            continue

        entry_notional = quantity * entry_price
        entry_fee = transaction_fee(entry_notional, "BUY", settings)
        cash -= entry_notional + entry_fee
        total_fees += entry_fee
        position = {
            "entry_time": str(data.index[index]),
            "entry_price": entry_price,
            "quantity": quantity,
            "stop_loss": stop_loss,
            "take_profit": entry_price + 2 * ATR_STOP_MULTIPLE * float(previous["atr_14"]),
            "entry_fee": entry_fee,
            "entry_net_cost": entry_notional + entry_fee,
        }
        exit_price, exit_reason = _exit_fill(position, bar, previous, settings, event_column)
        if exit_price is not None:
            exit_fee = transaction_fee(quantity * exit_price, "SELL", settings)
            cash += quantity * exit_price - exit_fee
            total_fees += exit_fee
            trades.append(
                {
                    "entry_time": str(position["entry_time"]),
                    "exit_time": str(data.index[index]),
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "quantity": quantity,
                    "net_pnl": -float(position["entry_net_cost"])
                    + quantity * exit_price
                    - exit_fee,
                    "exit_reason": exit_reason,
                    "fees": entry_fee + exit_fee,
                }
            )
            position = None
            equity_curve[-1] = cash
        else:
            equity_curve[-1] = cash + quantity * float(bar["close"])

    if position is not None:
        last_bar = data.iloc[-1]
        exit_price = float(last_bar["close"]) * (1 - settings.slippage_rate)
        quantity = float(position["quantity"])
        exit_fee = transaction_fee(quantity * exit_price, "SELL", settings)
        cash += quantity * exit_price - exit_fee
        total_fees += exit_fee
        net_pnl = -float(position["entry_net_cost"]) + quantity * exit_price - exit_fee
        trades.append(
            {
                "entry_time": str(position["entry_time"]),
                "exit_time": str(data.index[-1]),
                "entry_price": float(position["entry_price"]),
                "exit_price": exit_price,
                "quantity": quantity,
                "net_pnl": net_pnl,
                "exit_reason": "end_of_data",
                "fees": float(position["entry_fee"]) + exit_fee,
            }
        )
        equity_curve.append(cash)

    ending_equity = cash
    peak = equity_curve[0]
    max_drawdown = 0.0
    for equity in equity_curve:
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)

    winning_trades = sum(trade["net_pnl"] > 0 for trade in trades)
    return BacktestResult(
        symbol=symbol,
        strategy=strategy,
        fee_schedule=settings.fee_schedule,
        currency=settings.currency,
        starting_capital=settings.starting_capital,
        ending_equity=ending_equity,
        total_return_pct=(ending_equity / settings.starting_capital - 1) * 100,
        max_drawdown_pct=max_drawdown * 100,
        trades=len(trades),
        win_rate_pct=(winning_trades / len(trades) * 100) if trades else 0.0,
        total_fees=total_fees,
        trades_log=tuple(trades),
    )


def compare_strategies(
    bars: pd.DataFrame, symbol: str, settings: Settings | None = None
) -> pd.DataFrame:
    results = [
        backtest(bars, symbol=symbol, strategy=strategy, settings=settings).to_dict()
        for strategy in STRATEGIES
    ]
    return pd.DataFrame(
        [
            {key: value for key, value in result.items() if key != "trades_log"}
            for result in results
        ]
    )


def _exit_fill(
    position: dict[str, float | str],
    bar: pd.Series,
    previous: pd.Series,
    settings: Settings,
    event_column: str,
) -> tuple[float | None, str | None]:
    stop = float(position["stop_loss"])
    target = float(position["take_profit"])
    opening = float(bar["open"])
    low = float(bar["low"])
    high = float(bar["high"])

    if opening <= stop:
        return opening * (1 - settings.slippage_rate), "stop_loss_gap"
    if opening >= target:
        return opening * (1 - settings.slippage_rate), "take_profit_gap"
    if low <= stop:
        return stop * (1 - settings.slippage_rate), "stop_loss"
    if high >= target:
        return target * (1 - settings.slippage_rate), "take_profit"

    exit_event = int(previous[event_column]) == -1
    if exit_event:
        return opening * (1 - settings.slippage_rate), "strategy_exit"
    return None, None
