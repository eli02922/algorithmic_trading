import pandas as pd
from fastapi.testclient import TestClient

from app.api import app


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
