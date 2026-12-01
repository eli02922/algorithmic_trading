import numpy as np
import pandas as pd
import pytest

from app.indicators import add_indicators
from app.strategies import STRATEGIES, strategy_events


def make_bars(count: int = 160) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=count, freq="D")
    close = pd.Series(np.linspace(100, 140, count) + np.sin(np.arange(count) / 4), index=index)
    return pd.DataFrame(
        {
            "open": close * 0.999,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 1000 + np.arange(count) % 80,
        },
        index=index,
    )


def test_indicators_include_requested_ema_rsi_macd_and_atr() -> None:
    result = add_indicators(make_bars())

    assert {"ema_9", "ema_21", "ema_50", "rsi_14", "macd", "macd_signal", "atr_14"} <= set(
        result.columns
    )
    assert result["ema_50"].notna().any()
    assert result["rsi_14"].dropna().between(0, 100).all()


def test_strategy_events_return_one_event_column_per_strategy() -> None:
    result = strategy_events(make_bars())

    for strategy in STRATEGIES:
        column = "macd_strategy" if strategy == "macd" else strategy
        assert column in result
        assert set(result[column].unique()) <= {-1, 0, 1}


def test_indicators_reject_incomplete_or_invalid_market_data() -> None:
    with pytest.raises(ValueError, match="missing required columns"):
        add_indicators(pd.DataFrame({"close": [100.0]}))

    bars = make_bars()
    bars.iloc[0, bars.columns.get_loc("low")] = 100.5
    with pytest.raises(ValueError, match="low price is inconsistent"):
        add_indicators(bars)
