from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from app.indicators import add_indicators

STRATEGIES = ("ema_crossover", "rsi", "macd", "combined")


@dataclass(frozen=True)
class Signal:
    symbol: str
    strategy: str
    action: str
    timestamp: str
    price: float
    stop_loss: float | None
    take_profit: float | None
    risk_reward: float | None
    reasons: tuple[str, ...]


def strategy_events(bars: pd.DataFrame) -> pd.DataFrame:
    data = add_indicators(bars)
    previous = data.shift(1)
    volume_confirmed = data["volume"] >= data["volume_mean_20"]

    ema_up = (
        (previous["ema_9"] <= previous["ema_21"])
        & (data["ema_9"] > data["ema_21"])
        & (data["close"] > data["ema_50"])
        & volume_confirmed
    )
    ema_down = (
        (previous["ema_9"] >= previous["ema_21"])
        & (data["ema_9"] < data["ema_21"])
    )

    rsi_up = (
        (previous["rsi_14"] <= 30)
        & (data["rsi_14"] > 30)
        & (data["close"] > data["ema_50"])
        & volume_confirmed
    )
    rsi_down = (
        ((previous["rsi_14"] >= 70) & (data["rsi_14"] < 70))
        | (data["close"] < data["ema_50"])
    )

    macd_up = (
        (previous["macd"] <= previous["macd_signal"])
        & (data["macd"] > data["macd_signal"])
        & (data["close"] > data["ema_50"])
        & volume_confirmed
    )
    macd_down = (
        (previous["macd"] >= previous["macd_signal"])
        & (data["macd"] < data["macd_signal"])
    )

    trend = (data["ema_9"] > data["ema_21"]) & (data["ema_21"] > data["ema_50"])
    momentum = data["rsi_14"].between(45, 70) & (data["rsi_14"] > previous["rsi_14"])
    macd_bullish = data["macd"] > data["macd_signal"]
    volume_bullish = volume_confirmed
    combined_up = (
        trend
        & (data["close"] > data["ema_50"])
        & volume_bullish
        & (momentum | macd_bullish)
    )
    combined_up &= ~combined_up.shift(1, fill_value=False)
    combined_down = (
        (data["ema_9"] < data["ema_21"])
        | (data["close"] < data["ema_50"])
        | ((data["rsi_14"] >= 75) & (data["macd"] < data["macd_signal"]))
    )
    combined_down &= ~combined_down.shift(1, fill_value=False)

    data["ema_crossover"] = _events(ema_up, ema_down)
    data["rsi"] = _events(rsi_up, rsi_down)
    data["macd_strategy"] = _events(macd_up, macd_down)
    data["combined"] = _events(combined_up, combined_down)
    return data


def latest_signal(
    bars: pd.DataFrame,
    symbol: str,
    strategy: str = "combined",
    atr_multiple: float = 1.5,
) -> Signal:
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown strategy '{strategy}'. Choose one of: {', '.join(STRATEGIES)}.")
    if atr_multiple <= 0:
        raise ValueError("ATR stop multiple must be greater than zero.")

    data = strategy_events(bars)
    row = data.iloc[-1]
    event_column = "macd_strategy" if strategy == "macd" else strategy
    event = int(row[event_column]) if pd.notna(row[event_column]) else 0
    action = "BUY" if event == 1 else "SELL" if event == -1 else "HOLD"

    stop_loss = take_profit = risk_reward = None
    if action == "BUY" and pd.notna(row["atr_14"]):
        risk = float(row["atr_14"]) * atr_multiple
        stop_loss = float(row["close"]) - risk
        take_profit = float(row["close"]) + 2 * risk
        risk_reward = (take_profit - float(row["close"])) / (float(row["close"]) - stop_loss)

    reasons = _signal_reasons(row, action, strategy)
    return Signal(
        symbol=symbol,
        strategy=strategy,
        action=action,
        timestamp=str(data.index[-1]),
        price=float(row["close"]),
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_reward=risk_reward,
        reasons=reasons,
    )


def _events(buy: pd.Series, sell: pd.Series) -> pd.Series:
    return pd.Series(0, index=buy.index, dtype="int8").mask(buy.fillna(False), 1).mask(
        sell.fillna(False), -1
    )


def _signal_reasons(row: pd.Series, action: str, strategy: str) -> tuple[str, ...]:
    if action == "HOLD":
        return ("No confirmed entry or exit event on the latest completed bar.",)
    reasons: list[str] = []
    if strategy in ("ema_crossover", "combined"):
        reasons.append("EMA 9/21/50 trend condition.")
    if strategy in ("rsi", "combined"):
        reasons.append("RSI is used with trend/momentum confirmation, not as a standalone trigger.")
    if strategy in ("macd", "combined"):
        reasons.append("MACD momentum condition.")
    if strategy == "combined":
        reasons.append("At least two additional confirmations, including volume, are required.")
    return tuple(reasons)
