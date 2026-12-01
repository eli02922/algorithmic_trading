from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    market: str = "PH_STOCKS"
    currency: str = "PHP"
    starting_capital: float = 10_000.0
    risk_per_trade: float = 0.01
    daily_loss_limit: float = 0.02
    max_open_positions: int = 2
    fee_schedule: str = "COL_FINANCIAL"
    fee_rate: float = 0.001
    slippage_rate: float = 0.0005
    yahoo_symbols: tuple[str, ...] = ("AAPL",)
    yahoo_full_refresh_period: str = "2y"
    yahoo_cache_limit_mb: int = 8
    database_url: str = "sqlite:///./trading_agent.db"

    def __post_init__(self) -> None:
        if self.market not in {"PH_STOCKS", "OTHER"}:
            raise ValueError("PAPER_MARKET must be PH_STOCKS or OTHER.")
        if not self.currency.strip():
            raise ValueError("PAPER_CURRENCY cannot be empty.")
        if self.market == "PH_STOCKS" and self.currency.upper() != "PHP":
            raise ValueError("PAPER_CURRENCY must be PHP when PAPER_MARKET=PH_STOCKS.")
        if self.starting_capital <= 0:
            raise ValueError("PAPER_STARTING_CAPITAL must be greater than zero.")
        if not 0 < self.risk_per_trade <= 0.01:
            raise ValueError("RISK_PER_TRADE must be greater than zero and at most 1%.")
        if not 0 < self.daily_loss_limit <= 0.02:
            raise ValueError("DAILY_LOSS_LIMIT must be greater than zero and at most 2%.")
        if not 1 <= self.max_open_positions <= 2:
            raise ValueError("MAX_OPEN_POSITIONS must be between 1 and 2.")
        if self.fee_schedule not in {"COL_FINANCIAL", "GENERIC"}:
            raise ValueError("PAPER_FEE_SCHEDULE must be COL_FINANCIAL or GENERIC.")
        if not 0 <= self.fee_rate < 1:
            raise ValueError("PAPER_FEE_RATE must be between zero and one.")
        if not 0 <= self.slippage_rate < 1:
            raise ValueError("PAPER_SLIPPAGE_RATE must be between zero and one.")
        if self.yahoo_full_refresh_period not in {"6mo", "1y", "2y", "5y", "10y"}:
            raise ValueError("YAHOO_FULL_REFRESH_PERIOD must be 6mo, 1y, 2y, 5y, or 10y.")
        if self.yahoo_cache_limit_mb < 1:
            raise ValueError("YAHOO_CACHE_LIMIT_MB must be at least 1.")
        if not self.database_url:
            raise ValueError("DATABASE_URL cannot be empty.")


def get_settings() -> Settings:
    return Settings(
        market=os.getenv("PAPER_MARKET", "PH_STOCKS").strip().upper(),
        currency=os.getenv("PAPER_CURRENCY", "PHP").strip().upper(),
        starting_capital=float(os.getenv("PAPER_STARTING_CAPITAL", "10000")),
        risk_per_trade=float(os.getenv("RISK_PER_TRADE", "0.01")),
        daily_loss_limit=float(os.getenv("DAILY_LOSS_LIMIT", "0.02")),
        max_open_positions=int(os.getenv("MAX_OPEN_POSITIONS", "2")),
        fee_schedule=os.getenv("PAPER_FEE_SCHEDULE", "COL_FINANCIAL").strip().upper(),
        fee_rate=float(os.getenv("PAPER_FEE_RATE", "0.001")),
        slippage_rate=float(os.getenv("PAPER_SLIPPAGE_RATE", "0.0005")),
        yahoo_symbols=tuple(
            symbol.strip().upper()
            for symbol in os.getenv("YAHOO_SYMBOLS", "AAPL").split(",")
            if symbol.strip()
        ),
        yahoo_full_refresh_period=os.getenv("YAHOO_FULL_REFRESH_PERIOD", "2y").strip(),
        yahoo_cache_limit_mb=int(os.getenv("YAHOO_CACHE_LIMIT_MB", "8")),
        database_url=os.getenv("DATABASE_URL", "sqlite:///./trading_agent.db"),
    )
