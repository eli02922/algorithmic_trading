from __future__ import annotations

from datetime import date, datetime
from io import BytesIO

import pandas as pd

MAX_CSV_BYTES = 10 * 1024 * 1024
CSV_COLUMNS = ("date", "open", "high", "low", "close", "volume")


class MarketDataError(RuntimeError):
    """Raised when the selected market-data source cannot provide usable bars."""


def fetch_daily_bars(
    symbol: str,
    period: str = "2y",
    *,
    start: date | datetime | None = None,
) -> pd.DataFrame:
    if not symbol.strip():
        raise ValueError("Enter a market symbol.")
    allowed_periods = {"6mo", "1y", "2y", "5y", "10y"}
    if start is None and period not in allowed_periods:
        raise ValueError(f"Period must be one of: {', '.join(sorted(allowed_periods))}.")

    try:
        import yfinance as yf
    except ImportError as error:
        raise MarketDataError(
            "yfinance is not installed. Install the project requirements before requesting market data."
        ) from error

    history_options: dict[str, object] = {
        "interval": "1d",
        "auto_adjust": True,
    }
    if start is None:
        history_options["period"] = period
    else:
        history_options["start"] = start.isoformat()

    raw = yf.Ticker(symbol.strip()).history(**history_options)
    if raw.empty:
        raise MarketDataError(f"No daily market data was returned for '{symbol}'.")

    raw.columns = [str(column).lower().replace(" ", "_") for column in raw.columns]
    missing = {"open", "high", "low", "close", "volume"}.difference(raw.columns)
    if missing:
        raise MarketDataError(f"Market-data response is missing columns: {', '.join(sorted(missing))}.")
    return raw[["open", "high", "low", "close", "volume"]].dropna()


def parse_daily_bars_csv(content: bytes) -> pd.DataFrame:
    if not content:
        raise ValueError("The uploaded CSV is empty.")
    if len(content) > MAX_CSV_BYTES:
        raise ValueError("CSV files must be no larger than 10 MB.")

    try:
        data = pd.read_csv(BytesIO(content), encoding="utf-8-sig")
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as error:
        raise ValueError("The uploaded file is not a readable UTF-8 CSV.") from error

    data.columns = [str(column).strip().lower() for column in data.columns]
    missing = set(CSV_COLUMNS).difference(data.columns)
    if missing:
        raise ValueError(
            "CSV must contain date, open, high, low, close, and volume columns; "
            f"missing: {', '.join(sorted(missing))}."
        )
    if data.empty:
        raise ValueError("CSV contains no daily bars.")

    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    if data["date"].isna().any():
        raise ValueError("CSV contains an invalid date.")
    data = data.set_index("date").sort_index()
    if data.index.has_duplicates:
        raise ValueError("CSV must contain at most one daily bar per date.")
    return data[["open", "high", "low", "close", "volume"]]
