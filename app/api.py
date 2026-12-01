from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from pandas import DataFrame

from app.backtesting import backtest, compare_strategies
from app.config import Settings, get_settings
from app.database import create_tables, recent_backtests, recent_paper_orders, save_backtest
from app.market_data import (
    MAX_CSV_BYTES,
    MarketDataError,
    parse_daily_bars_csv,
)
from app.paper_execution import (
    PaperOrderNotFoundError,
    PaperOrderStateError,
    paper_account_summary,
    propose_paper_order,
    serialize_paper_order,
    transition_paper_order,
)
from app.strategies import latest_signal
from app.yahoo_scheduler import create_yahoo_scheduler
from app.yahoo_sync import configured_yahoo_status, load_yahoo_daily_bars

StrategyName = Literal["ema_crossover", "rsi", "macd", "combined"]
HistoryPeriod = Literal["6mo", "1y", "2y", "5y", "10y"]
QuoteCurrency = Literal["USD", "PHP", "CAD", "EUR", "GBP", "AUD", "JPY", "HKD"]


class PaperExitRequest(BaseModel):
    exit_price: float = Field(gt=0)


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_tables()
    scheduler = create_yahoo_scheduler()
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="Paper Trading Research API",
    description="Market analysis and historical simulation only. This service cannot place live orders.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "paper_trading_only": True, "live_orders_enabled": False}


@app.get("/config")
def config() -> dict[str, object]:
    settings = get_settings()
    return {
        "mode": "paper",
        "live_orders_enabled": False,
        "starting_capital": settings.starting_capital,
        "risk_per_trade": settings.risk_per_trade,
        "daily_loss_limit": settings.daily_loss_limit,
        "max_open_positions": settings.max_open_positions,
        "fee_schedule": settings.fee_schedule,
        "generic_fee_rate_assumption": (
            settings.fee_rate if settings.fee_schedule == "GENERIC" else None
        ),
        "slippage_rate_assumption": settings.slippage_rate,
        "yahoo_symbols": list(settings.yahoo_symbols),
        "yahoo_full_refresh_period": settings.yahoo_full_refresh_period,
        "yahoo_dataframe_cache_limit_mb": settings.yahoo_cache_limit_mb,
    }


@app.get("/signal/{symbol}")
def signal(
    symbol: str,
    strategy: StrategyName = Query(default="combined"),
    period: HistoryPeriod = Query(default="2y"),
) -> dict[str, object]:
    try:
        bars = load_yahoo_daily_bars(symbol, period, get_settings())
        return latest_signal(bars, symbol.upper(), strategy).__dict__
    except MarketDataError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/backtests/{symbol}/{strategy}")
def run_backtest(
    symbol: str,
    strategy: str,
    period: HistoryPeriod = Query(default="2y"),
    currency: QuoteCurrency = Query(default="USD"),
    starting_capital: float | None = Query(default=None, gt=0),
) -> dict[str, object]:
    try:
        bars = load_yahoo_daily_bars(symbol, period, get_settings())
        yahoo_settings = _yahoo_backtest_settings(currency, starting_capital)
        result = backtest(bars, symbol.upper(), strategy, yahoo_settings)
    except MarketDataError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    response = result.to_dict()
    response["run_id"] = save_backtest(response)
    return response


def _yahoo_backtest_settings(
    currency: QuoteCurrency,
    starting_capital: float | None,
) -> Settings:
    settings = get_settings()
    return replace(
        settings,
        market="OTHER",
        currency=currency,
        fee_schedule="GENERIC",
        starting_capital=(
            starting_capital if starting_capital is not None else settings.starting_capital
        ),
    )


@app.get("/market-data/yahoo/status")
def yahoo_sync_status() -> dict[str, object]:
    return configured_yahoo_status()


@app.get("/market-data/yahoo/{symbol}")
def yahoo_history(
    symbol: str,
    period: HistoryPeriod = Query(default="2y"),
) -> dict[str, object]:
    try:
        bars = load_yahoo_daily_bars(symbol, period, get_settings())
    except MarketDataError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "symbol": symbol.upper(),
        "period": period,
        "bars": [
            {
                "date": timestamp.isoformat(),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            }
            for timestamp, row in bars.iterrows()
        ],
    }


@app.get("/backtests/{symbol}/comparison")
def compare_yahoo_strategies(
    symbol: str,
    period: HistoryPeriod = Query(default="2y"),
    currency: QuoteCurrency = Query(default="USD"),
    starting_capital: float | None = Query(default=None, gt=0),
) -> list[dict[str, object]]:
    try:
        bars = load_yahoo_daily_bars(symbol, period, get_settings())
        settings = _yahoo_backtest_settings(currency, starting_capital)
        comparison = compare_strategies(bars, symbol.upper(), settings)
    except MarketDataError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return comparison.to_dict(orient="records")


async def _uploaded_daily_bars(file: UploadFile) -> DataFrame:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="Upload a .csv file.")
    content = await file.read(MAX_CSV_BYTES + 1)
    await file.close()
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV files must be no larger than 10 MB.")
    try:
        return parse_daily_bars_csv(content)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/csv/{symbol}/comparison")
async def compare_csv_strategies(
    symbol: str,
    starting_capital: float | None = Query(default=None, gt=0),
    file: UploadFile = File(..., description="Daily OHLCV CSV with the documented column names."),
) -> list[dict[str, object]]:
    bars = await _uploaded_daily_bars(file)
    settings = get_settings()
    if starting_capital is not None:
        settings = replace(settings, starting_capital=starting_capital)
    return compare_strategies(bars, symbol.upper(), settings).to_dict(orient="records")


@app.post("/csv/{symbol}/signal")
async def signal_from_csv(
    symbol: str,
    strategy: StrategyName = Query(default="combined"),
    file: UploadFile = File(..., description="Daily OHLCV CSV with the documented column names."),
) -> dict[str, object]:
    bars = await _uploaded_daily_bars(file)
    try:
        return latest_signal(bars, symbol.upper(), strategy).__dict__
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/csv/{symbol}/backtests/{strategy}")
async def backtest_from_csv(
    symbol: str,
    strategy: StrategyName,
    starting_capital: float | None = Query(default=None, gt=0),
    file: UploadFile = File(..., description="Daily OHLCV CSV with the documented column names."),
) -> dict[str, object]:
    bars = await _uploaded_daily_bars(file)
    try:
        settings = get_settings()
        if starting_capital is not None:
            settings = replace(settings, starting_capital=starting_capital)
        result = backtest(bars, symbol.upper(), strategy, settings)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    response = result.to_dict()
    response["run_id"] = save_backtest(response)
    return response


@app.post("/csv/{symbol}/paper-orders/{strategy}")
async def propose_csv_paper_order(
    symbol: str,
    strategy: StrategyName,
    quantity: float = Query(gt=0),
    file: UploadFile = File(..., description="Daily OHLCV CSV with the documented column names."),
) -> dict[str, object]:
    bars = await _uploaded_daily_bars(file)
    try:
        signal = latest_signal(bars, symbol.upper(), strategy)
        order, duplicate = propose_paper_order(signal, quantity, get_settings())
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    response = serialize_paper_order(order)
    response["duplicate_signal"] = duplicate
    return response


@app.get("/paper/orders")
def paper_order_history(limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, object]]:
    return [serialize_paper_order(order) for order in recent_paper_orders(limit)]


@app.get("/paper/account")
def paper_account() -> dict[str, object]:
    return paper_account_summary(get_settings())


@app.post("/paper/orders/{order_id}/approve")
def approve_paper_order(order_id: int) -> dict[str, object]:
    return _transition_response(order_id, "approve")


@app.post("/paper/orders/{order_id}/reject")
def reject_paper_order(order_id: int) -> dict[str, object]:
    return _transition_response(order_id, "reject")


@app.post("/paper/orders/{order_id}/cancel")
def cancel_paper_order(order_id: int) -> dict[str, object]:
    return _transition_response(order_id, "cancel")


@app.post("/paper/orders/{order_id}/close")
def close_paper_order(order_id: int, request: PaperExitRequest) -> dict[str, object]:
    return _transition_response(order_id, "close", request.exit_price)


def _transition_response(
    order_id: int, action: Literal["approve", "reject", "cancel", "close"], exit_price: float | None = None
) -> dict[str, object]:
    try:
        order = transition_paper_order(order_id, action, get_settings(), exit_price)
    except PaperOrderNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except PaperOrderStateError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return serialize_paper_order(order)


@app.get("/backtests")
def backtest_history(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, object]]:
    return [
        {
            "id": run.id,
            "symbol": run.symbol,
            "strategy": run.strategy,
            "fee_schedule": json.loads(run.result_json).get("fee_schedule"),
            "currency": json.loads(run.result_json).get("currency"),
            "starting_capital": run.starting_capital,
            "ending_equity": run.ending_equity,
            "total_return_pct": run.total_return_pct,
            "max_drawdown_pct": run.max_drawdown_pct,
            "total_fees": run.total_fees,
            "created_at": run.created_at.isoformat(),
        }
        for run in recent_backtests(limit)
    ]
