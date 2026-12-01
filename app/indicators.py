from __future__ import annotations

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = ("open", "high", "low", "close", "volume")


def add_indicators(bars: pd.DataFrame) -> pd.DataFrame:
    missing = set(REQUIRED_COLUMNS).difference(bars.columns)
    if missing:
        raise ValueError(f"Market data is missing required columns: {', '.join(sorted(missing))}.")
    if bars.empty:
        raise ValueError("Market data contains no price bars.")

    result = bars.copy().sort_index()
    for column in REQUIRED_COLUMNS:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    if result[list(REQUIRED_COLUMNS)].isna().any().any():
        raise ValueError("Market data contains missing or non-numeric OHLCV values.")
    if (result[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("OHLC prices must be greater than zero.")
    if (result["volume"] < 0).any():
        raise ValueError("Volume cannot be negative.")
    if (result["high"] < result[["open", "close", "low"]].max(axis=1)).any():
        raise ValueError("A bar's high price is inconsistent with its other OHLC prices.")
    if (result["low"] > result[["open", "close", "high"]].min(axis=1)).any():
        raise ValueError("A bar's low price is inconsistent with its other OHLC prices.")

    result["ema_9"] = result["close"].ewm(span=9, adjust=False, min_periods=9).mean()
    result["ema_21"] = result["close"].ewm(span=21, adjust=False, min_periods=21).mean()
    result["ema_50"] = result["close"].ewm(span=50, adjust=False, min_periods=50).mean()

    change = result["close"].diff()
    average_gain = change.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    average_loss = (-change.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    relative_strength = average_gain / average_loss.replace(0, np.nan)
    result["rsi_14"] = 100 - (100 / (1 + relative_strength))
    result.loc[(average_loss == 0) & (average_gain > 0), "rsi_14"] = 100
    result.loc[(average_loss == 0) & (average_gain == 0), "rsi_14"] = 50

    result["macd"] = (
        result["close"].ewm(span=12, adjust=False, min_periods=12).mean()
        - result["close"].ewm(span=26, adjust=False, min_periods=26).mean()
    )
    result["macd_signal"] = result["macd"].ewm(
        span=9, adjust=False, min_periods=9
    ).mean()

    previous_close = result["close"].shift(1)
    true_range = pd.concat(
        [
            result["high"] - result["low"],
            (result["high"] - previous_close).abs(),
            (result["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    result["atr_14"] = true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    result["volume_mean_20"] = result["volume"].rolling(20, min_periods=20).mean()
    return result
