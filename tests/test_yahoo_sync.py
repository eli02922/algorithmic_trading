from datetime import date, timedelta, timezone

import pandas as pd

import app.database as database
import app.yahoo_sync as yahoo_sync
from app.config import Settings, get_settings
from app.database import latest_yahoo_bar, read_yahoo_bars, upsert_yahoo_bars


def make_bars(dates: list[str], closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "open": closes,
            "high": [value + 1 for value in closes],
            "low": [value - 1 for value in closes],
            "close": closes,
            "volume": [1000.0] * len(closes),
        },
        index=pd.to_datetime(dates),
    )


def test_incremental_sync_overlaps_and_upserts_recent_bars(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_fetch(symbol, period="2y", *, start=None):
        calls.append({"symbol": symbol, "period": period, "start": start})
        if start is None:
            return make_bars(["2025-01-01", "2025-01-02"], [10.0, 11.0])
        return make_bars(["2025-01-02", "2025-01-03"], [12.0, 13.0])

    monkeypatch.setattr(yahoo_sync, "fetch_daily_bars", fake_fetch)
    settings = Settings()

    yahoo_sync.sync_yahoo_symbol("aapl", settings, full_refresh=True)
    yahoo_sync.sync_yahoo_symbol("AAPL", settings)

    assert calls == [
        {"symbol": "AAPL", "period": "2y", "start": None},
        {"symbol": "AAPL", "period": "2y", "start": date(2024, 12, 30)},
    ]
    latest = latest_yahoo_bar("AAPL")
    assert latest is not None
    assert latest["bar_date"] == date(2025, 1, 3)
    stored = read_yahoo_bars("AAPL", date(2025, 1, 1))
    assert len(stored) == 3
    assert stored[1]["close"] == 12.0


def test_yahoo_watchlist_and_memory_target_are_configurable(monkeypatch) -> None:
    monkeypatch.setenv("YAHOO_SYMBOLS", "AAPL, MSFT")
    monkeypatch.setenv("YAHOO_CACHE_LIMIT_MB", "16")

    settings = get_settings()

    assert settings.yahoo_symbols == ("AAPL", "MSFT")
    assert settings.yahoo_cache_limit_mb == 16


def test_dataframe_cache_evicts_oldest_entry_to_respect_budget() -> None:
    frame = pd.DataFrame({"text": ["x" * 100] * 5000})
    frame_bytes = int(frame.memory_usage(index=True, deep=True).sum())
    cache_limit = int(frame_bytes * 1.5)

    yahoo_sync._put_cached_frame(("CACHE_OLD", "1y", "v1"), frame, cache_limit)
    yahoo_sync._put_cached_frame(("CACHE_NEW", "1y", "v1"), frame, cache_limit)

    assert yahoo_sync._get_cached_frame(("CACHE_OLD", "1y", "v1")) is None
    assert yahoo_sync._get_cached_frame(("CACHE_NEW", "1y", "v1")) is not None
    assert yahoo_sync._frame_cache_bytes <= cache_limit

    yahoo_sync._invalidate_symbol_cache("CACHE_OLD")
    yahoo_sync._invalidate_symbol_cache("CACHE_NEW")


def test_loader_observes_database_updates_from_another_process(monkeypatch) -> None:
    bar_day = date.today() - timedelta(days=2)
    monkeypatch.setattr(
        yahoo_sync,
        "fetch_daily_bars",
        lambda symbol, period="2y", *, start=None: make_bars([bar_day.isoformat()], [10.0]),
    )
    settings = Settings()

    original = yahoo_sync.load_yahoo_daily_bars("CROSSPROC", "1y", settings)
    upsert_yahoo_bars("CROSSPROC", make_bars([bar_day.isoformat()], [12.0]))
    with database.SessionLocal() as session:
        stored_bar = session.get(database.YahooDailyBar, ("CROSSPROC", bar_day))
        assert stored_bar is not None
        fetched_at = stored_bar.fetched_at
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        stored_bar.fetched_at = fetched_at + timedelta(seconds=1)
        session.commit()
    refreshed = yahoo_sync.load_yahoo_daily_bars("CROSSPROC", "1y", settings)

    assert original.iloc[-1]["close"] == 10.0
    assert refreshed.iloc[-1]["close"] == 12.0
    yahoo_sync._invalidate_symbol_cache("CROSSPROC")


def test_yahoo_scheduler_defines_incremental_and_full_refresh_jobs() -> None:
    from app.yahoo_scheduler import create_yahoo_scheduler

    scheduler = create_yahoo_scheduler()
    jobs = {job.id: job for job in scheduler.get_jobs()}

    assert set(jobs) == {"yahoo-daily-incremental", "yahoo-weekly-full-refresh"}
    assert jobs["yahoo-daily-incremental"].kwargs == {"full_refresh": False}
    assert jobs["yahoo-weekly-full-refresh"].kwargs == {"full_refresh": True}
    assert "mon-sat" in str(jobs["yahoo-daily-incremental"].trigger)
    assert "sat" in str(jobs["yahoo-weekly-full-refresh"].trigger)
