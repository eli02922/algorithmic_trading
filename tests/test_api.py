import pandas as pd
from fastapi.testclient import TestClient

import app.api as api_module
from app.api import app
from app.config import get_settings
from app.database import create_tables
from app.market_data import parse_daily_bars_csv
from app.paper_execution import propose_paper_order
from app.strategies import Signal


def make_csv() -> bytes:
    dates = pd.date_range("2025-01-01", periods=60, freq="D")
    data = pd.DataFrame(
        {
            "date": dates,
            "open": range(100, 160),
            "high": range(102, 162),
            "low": range(99, 159),
            "close": range(101, 161),
            "volume": range(1000, 1060),
        }
    )
    return data.to_csv(index=False).encode("utf-8")


def test_health_and_config_explicitly_disable_live_orders() -> None:
    with TestClient(app) as client:
        health = client.get("/health")
        config = client.get("/config")

    assert health.status_code == 200
    assert health.json()["paper_trading_only"] is True
    assert health.json()["live_orders_enabled"] is False
    assert config.status_code == 200
    assert config.json()["mode"] == "paper"
    assert config.json()["live_orders_enabled"] is False


def test_api_schema_rejects_unknown_strategy() -> None:
    with TestClient(app) as client:
        response = client.get("/signal/SPY?strategy=unrecognized")

    assert response.status_code == 422


def test_pse_csv_signal_endpoint_accepts_valid_daily_bars() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/csv/TEST/signal",
            files={"file": ("prices.csv", make_csv(), "text/csv")},
        )

    assert response.status_code == 200
    assert response.json()["symbol"] == "TEST"
    assert response.json()["action"] in {"BUY", "SELL", "HOLD"}


def test_pse_csv_signal_endpoint_rejects_non_csv_uploads() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/csv/TEST/signal",
            files={"file": ("prices.txt", b"not a csv", "text/plain")},
        )

    assert response.status_code == 415


def test_pse_csv_backtest_endpoint_returns_a_saved_paper_run() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/csv/TEST/backtests/combined",
            files={"file": ("prices.csv", make_csv(), "text/csv")},
        )

    assert response.status_code == 200
    assert response.json()["symbol"] == "TEST"
    assert response.json()["run_id"] > 0


def test_yahoo_backtest_endpoint_records_quote_currency(monkeypatch) -> None:
    monkeypatch.setattr(
        api_module,
        "load_yahoo_daily_bars",
        lambda symbol, period, settings: parse_daily_bars_csv(make_csv()),
    )

    with TestClient(app) as client:
        response = client.post(
            "/backtests/AAPL/combined?currency=USD&starting_capital=25000"
        )

    assert response.status_code == 200
    assert response.json()["currency"] == "USD"
    assert response.json()["fee_schedule"] == "GENERIC"
    assert response.json()["starting_capital"] == 25000


def test_yahoo_history_endpoint_returns_cached_daily_bars(monkeypatch) -> None:
    monkeypatch.setattr(
        api_module,
        "load_yahoo_daily_bars",
        lambda symbol, period, settings: parse_daily_bars_csv(make_csv()),
    )

    with TestClient(app) as client:
        response = client.get("/market-data/yahoo/AAPL?period=1y")

    assert response.status_code == 200
    assert response.json()["symbol"] == "AAPL"
    assert len(response.json()["bars"]) == 60
    assert response.json()["bars"][0]["close"] == 101


def test_yahoo_strategy_comparison_accepts_capital_setting(monkeypatch) -> None:
    monkeypatch.setattr(
        api_module,
        "load_yahoo_daily_bars",
        lambda symbol, period, settings: parse_daily_bars_csv(make_csv()),
    )

    with TestClient(app) as client:
        response = client.get(
            "/backtests/AAPL/comparison?currency=USD&starting_capital=25000"
        )

    assert response.status_code == 200
    assert {row["strategy"] for row in response.json()} == {
        "ema_crossover",
        "rsi",
        "macd",
        "combined",
    }
    assert {row["starting_capital"] for row in response.json()} == {25000}


def test_yahoo_status_reports_schedule_and_cache_configuration() -> None:
    with TestClient(app) as client:
        response = client.get("/market-data/yahoo/status")

    assert response.status_code == 200
    status = response.json()
    assert status["symbols"] == ["AAPL"]
    assert status["dataframe_cache_limit_mb"] == 8
    assert status["dataframe_cache_limit_is_soft"] is True
    assert "06:00 Asia/Manila" in status["incremental_schedule"]


def test_paper_approval_and_close_endpoints_only_change_simulated_order_state() -> None:
    create_tables()
    order, _ = propose_paper_order(
        Signal(
            symbol="APITEST",
            strategy="combined",
            action="BUY",
            timestamp="2026-12-01T10:09:00+08:00",
            price=100.0,
            stop_loss=95.0,
            take_profit=110.0,
            risk_reward=2.0,
            reasons=("Test signal.",),
        ),
        1,
        get_settings(),
    )

    with TestClient(app) as client:
        approved = client.post(f"/paper/orders/{order.id}/approve")
        closed = client.post(f"/paper/orders/{order.id}/close", json={"exit_price": 105})
        account = client.get("/paper/account")

    assert approved.status_code == 200
    assert approved.json()["status"] == "PAPER_OPEN"
    assert closed.status_code == 200
    assert closed.json()["status"] == "PAPER_CLOSED"
    assert account.status_code == 200
    assert account.json()["mode"] == "paper"
