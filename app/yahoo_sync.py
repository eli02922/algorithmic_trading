from __future__ import annotations

import logging
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from threading import Lock, RLock

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, get_settings
from app.database import (
    latest_yahoo_bar,
    read_yahoo_bars,
    upsert_yahoo_bars,
    yahoo_bar_status,
)
from app.market_data import MarketDataError, fetch_daily_bars

logger = logging.getLogger(__name__)
_PERIOD_DAYS = {"6mo": 183, "1y": 365, "2y": 730, "5y": 1825, "10y": 3650}
_frame_cache: OrderedDict[tuple[str, str, str], tuple[pd.DataFrame, int]] = OrderedDict()
_frame_cache_bytes = 0
_cache_lock = RLock()
_sync_lock = Lock()


def _cache_limit_bytes(settings: Settings) -> int:
    return settings.yahoo_cache_limit_mb * 1024 * 1024


def _get_cached_frame(key: tuple[str, str, str]) -> pd.DataFrame | None:
    with _cache_lock:
        cached = _frame_cache.pop(key, None)
        if cached is None:
            return None
        _frame_cache[key] = cached
        return cached[0].copy(deep=True)


def _put_cached_frame(
    key: tuple[str, str, str], bars: pd.DataFrame, limit_bytes: int
) -> None:
    global _frame_cache_bytes
    cached_frame = bars.copy(deep=True)
    frame_bytes = int(cached_frame.memory_usage(index=True, deep=True).sum())
    with _cache_lock:
        old = _frame_cache.pop(key, None)
        if old is not None:
            _frame_cache_bytes -= old[1]
        if frame_bytes > limit_bytes:
            return
        while _frame_cache and _frame_cache_bytes + frame_bytes > limit_bytes:
            _, evicted = _frame_cache.popitem(last=False)
            _frame_cache_bytes -= evicted[1]
        _frame_cache[key] = (cached_frame, frame_bytes)
        _frame_cache_bytes += frame_bytes


def _invalidate_symbol_cache(symbol: str) -> None:
    global _frame_cache_bytes
    normalized_symbol = symbol.strip().upper()
    with _cache_lock:
        for key in [key for key in _frame_cache if key[0] == normalized_symbol]:
            _, removed_bytes = _frame_cache.pop(key)
            _frame_cache_bytes -= removed_bytes


def sync_yahoo_symbol(
    symbol: str,
    settings: Settings,
    *,
    full_refresh: bool = False,
    initial_period: str | None = None,
) -> int:
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("Enter a market symbol.")

    latest = latest_yahoo_bar(normalized_symbol)
    if full_refresh or latest is None:
        bars = fetch_daily_bars(
            normalized_symbol,
            initial_period or settings.yahoo_full_refresh_period,
        )
    else:
        last_date = latest["bar_date"]
        if not isinstance(last_date, date):
            raise TypeError("Stored Yahoo bar date is not a date.")
        bars = fetch_daily_bars(
            normalized_symbol,
            start=last_date - timedelta(days=3),
        )

    if bars.empty:
        raise MarketDataError(f"No daily market data was returned for '{normalized_symbol}'.")
    saved_count = upsert_yahoo_bars(normalized_symbol, bars)
    _invalidate_symbol_cache(normalized_symbol)
    return saved_count


def sync_configured_yahoo_symbols(full_refresh: bool = False) -> dict[str, int]:
    with _sync_lock:
        settings = get_settings()
        results: dict[str, int] = {}
        failures: list[str] = []
        for symbol in settings.yahoo_symbols:
            try:
                results[symbol] = sync_yahoo_symbol(
                    symbol,
                    settings,
                    full_refresh=full_refresh,
                )
            except (MarketDataError, SQLAlchemyError, ValueError, TypeError) as error:
                logger.exception("Yahoo sync failed for %s.", symbol)
                failures.append(f"{symbol}: {error}")
        if failures:
            raise RuntimeError("Yahoo sync failed for " + "; ".join(failures))
        return results


def load_yahoo_daily_bars(
    symbol: str,
    period: str,
    settings: Settings | None = None,
) -> pd.DataFrame:
    settings = settings or get_settings()
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("Enter a market symbol.")
    if period not in _PERIOD_DAYS:
        raise ValueError(f"Period must be one of: {', '.join(sorted(_PERIOD_DAYS))}.")

    latest = latest_yahoo_bar(normalized_symbol)
    if latest is None:
        sync_yahoo_symbol(
            normalized_symbol,
            settings,
            full_refresh=True,
            initial_period=period,
        )
        latest = latest_yahoo_bar(normalized_symbol)
    else:
        fetched_at = latest["fetched_at"]
        if not isinstance(fetched_at, datetime):
            raise TypeError("Stored Yahoo fetch timestamp is not a datetime.")
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - fetched_at > timedelta(hours=24):
            sync_yahoo_symbol(normalized_symbol, settings)
            latest = latest_yahoo_bar(normalized_symbol)

    if latest is None:
        raise MarketDataError(f"No stored daily market data is available for '{normalized_symbol}'.")
    fetched_at = latest["fetched_at"]
    if not isinstance(fetched_at, datetime):
        raise TypeError("Stored Yahoo fetch timestamp is not a datetime.")

    key = (normalized_symbol, period, fetched_at.isoformat())
    cached = _get_cached_frame(key)
    if cached is not None:
        return cached

    start_date = datetime.now(timezone.utc).date() - timedelta(days=_PERIOD_DAYS[period])
    records = read_yahoo_bars(normalized_symbol, start_date)
    if not records:
        raise MarketDataError(f"No stored daily market data is available for '{normalized_symbol}'.")
    bars = pd.DataFrame.from_records(records).set_index("date").sort_index()
    bars.index = pd.to_datetime(bars.index)
    bars = bars[["open", "high", "low", "close", "volume"]]
    _put_cached_frame(key, bars, _cache_limit_bytes(settings))
    return bars


def configured_yahoo_status() -> dict[str, object]:
    settings = get_settings()
    return {
        "symbols": list(settings.yahoo_symbols),
        "incremental_schedule": "Daily, Monday-Saturday at 06:00 Asia/Manila",
        "full_refresh_schedule": "Weekly, Saturday at 06:30 Asia/Manila",
        "full_refresh_period": settings.yahoo_full_refresh_period,
        "dataframe_cache_limit_mb": settings.yahoo_cache_limit_mb,
        "dataframe_cache_limit_is_soft": True,
        "data": [yahoo_bar_status(symbol) for symbol in settings.yahoo_symbols],
    }
