import sys
from types import SimpleNamespace

import pandas as pd
import pytest

from app.indicators import add_indicators
from app.market_data import MarketDataError, fetch_daily_bars, parse_daily_bars_csv


def test_yahoo_fetch_requests_adjusted_daily_history(monkeypatch: pytest.MonkeyPatch) -> None:
    index = pd.date_range("2025-01-01", periods=2, freq="D")
    response = pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [12.0, 13.0],
            "Low": [9.0, 10.0],
            "Close": [11.0, 12.0],
            "Volume": [100, 110],
        },
        index=index,
    )

    class FakeTicker:
        def __init__(self, symbol: str) -> None:
            assert symbol == "AAPL"

        def history(self, **kwargs: object) -> pd.DataFrame:
            assert kwargs == {"period": "1y", "interval": "1d", "auto_adjust": True}
            return response

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=FakeTicker))

    bars = fetch_daily_bars("AAPL", "1y")

    assert list(bars.columns) == ["open", "high", "low", "close", "volume"]
    assert len(bars) == 2
    assert bars["close"].tolist() == [11.0, 12.0]


def test_yahoo_fetch_supports_incremental_start_date(monkeypatch: pytest.MonkeyPatch) -> None:
    response = pd.DataFrame(
        {
            "Open": [10.0],
            "High": [12.0],
            "Low": [9.0],
            "Close": [11.0],
            "Volume": [100],
        },
        index=pd.date_range("2025-01-02", periods=1, freq="D"),
    )

    class FakeTicker:
        def __init__(self, symbol: str) -> None:
            assert symbol == "AAPL"

        def history(self, **kwargs: object) -> pd.DataFrame:
            assert kwargs == {
                "interval": "1d",
                "auto_adjust": True,
                "start": "2025-01-01",
            }
            return response

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=FakeTicker))

    bars = fetch_daily_bars("AAPL", start=pd.Timestamp("2025-01-01").date())

    assert len(bars) == 1
    assert bars["close"].tolist() == [11.0]


def test_yahoo_fetch_reports_when_no_history_is_available(monkeypatch: pytest.MonkeyPatch) -> None:
    class EmptyTicker:
        def __init__(self, symbol: str) -> None:
            self.symbol = symbol

        def history(self, **kwargs: object) -> pd.DataFrame:
            return pd.DataFrame()

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=EmptyTicker))

    with pytest.raises(MarketDataError, match="No daily market data"):
        fetch_daily_bars("NOTAREALTICKER")


def make_csv(rows: int = 60) -> bytes:
    dates = pd.date_range("2025-01-01", periods=rows, freq="D")
    data = pd.DataFrame(
        {
            "Date": dates,
            "Open": [100 + index for index in range(rows)],
            "High": [102 + index for index in range(rows)],
            "Low": [99 + index for index in range(rows)],
            "Close": [101 + index for index in range(rows)],
            "Volume": [1000 + index for index in range(rows)],
        }
    )
    return data.iloc[::-1].to_csv(index=False).encode("utf-8")


def test_pse_csv_parser_normalizes_headers_and_produces_valid_bars() -> None:
    bars = parse_daily_bars_csv(make_csv())

    assert list(bars.columns) == ["open", "high", "low", "close", "volume"]
    assert len(bars) == 60
    assert bars.index.is_monotonic_increasing
    assert add_indicators(bars)["ema_50"].notna().any()


def test_pse_csv_parser_rejects_missing_columns_invalid_dates_and_duplicate_days() -> None:
    with pytest.raises(ValueError, match="missing"):
        parse_daily_bars_csv(b"date,close\n2025-01-01,10\n")

    with pytest.raises(ValueError, match="no daily bars"):
        parse_daily_bars_csv(b"date,open,high,low,close,volume\n")

    with pytest.raises(ValueError, match="invalid date"):
        parse_daily_bars_csv(
            b"date,open,high,low,close,volume\nnot-a-date,10,11,9,10,100\n"
        )

    duplicate = (
        b"date,open,high,low,close,volume\n"
        b"2025-01-01,10,11,9,10,100\n"
        b"2025-01-01,10,11,9,10,100\n"
    )
    with pytest.raises(ValueError, match="at most one daily bar"):
        parse_daily_bars_csv(duplicate)


def test_pse_csv_parser_rejects_oversized_file() -> None:
    from app.market_data import MAX_CSV_BYTES

    with pytest.raises(ValueError, match="10 MB"):
        parse_daily_bars_csv(b"x" * (MAX_CSV_BYTES + 1))
