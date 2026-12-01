import pandas as pd
import pytest

from app.indicators import add_indicators
from app.market_data import parse_daily_bars_csv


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
