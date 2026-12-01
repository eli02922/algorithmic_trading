from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy import Date, DateTime, Float, Integer, String, Text, UniqueConstraint, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    starting_capital: Mapped[float] = mapped_column(Float, nullable=False)
    ending_equity: Mapped[float] = mapped_column(Float, nullable=False)
    total_return_pct: Mapped[float] = mapped_column(Float, nullable=False)
    max_drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False)
    total_fees: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    result_json: Mapped[str] = mapped_column(Text, nullable=False)


class PaperOrder(Base):
    __tablename__ = "paper_orders"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "strategy", "signal_timestamp", name="uq_paper_order_signal"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    signal_timestamp: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    entry_fee: Mapped[float] = mapped_column(Float, nullable=False)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_fee: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class YahooDailyBar(Base):
    __tablename__ = "yahoo_daily_bars"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    bar_date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float] = mapped_column(Float, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


settings = get_settings()
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def create_tables() -> None:
    Base.metadata.create_all(bind=engine)


def save_backtest(result: dict[str, object]) -> int:
    record = BacktestRun(
        symbol=str(result["symbol"]),
        strategy=str(result["strategy"]),
        starting_capital=float(result["starting_capital"]),
        ending_equity=float(result["ending_equity"]),
        total_return_pct=float(result["total_return_pct"]),
        max_drawdown_pct=float(result["max_drawdown_pct"]),
        total_fees=float(result["total_fees"]),
        result_json=json.dumps(result, allow_nan=False),
    )
    with SessionLocal() as session:
        session.add(record)
        session.commit()
        session.refresh(record)
        return record.id


def recent_backtests(limit: int = 20) -> list[BacktestRun]:
    if not 1 <= limit <= 100:
        raise ValueError("Backtest history limit must be between 1 and 100.")
    with Session(engine) as session:
        return list(
            session.query(BacktestRun)
            .order_by(BacktestRun.created_at.desc(), BacktestRun.id.desc())
            .limit(limit)
        )


def recent_paper_orders(limit: int = 100) -> list[PaperOrder]:
    if not 1 <= limit <= 500:
        raise ValueError("Paper order history limit must be between 1 and 500.")
    with Session(engine) as session:
        return list(
            session.query(PaperOrder)
            .order_by(PaperOrder.created_at.desc(), PaperOrder.id.desc())
            .limit(limit)
        )


def latest_yahoo_bar(symbol: str) -> dict[str, object] | None:
    normalized_symbol = symbol.strip().upper()
    with Session(engine) as session:
        record = (
            session.query(YahooDailyBar)
            .filter(YahooDailyBar.symbol == normalized_symbol)
            .order_by(YahooDailyBar.bar_date.desc())
            .first()
        )
        if record is None:
            return None
        return {
            "bar_date": record.bar_date,
            "fetched_at": record.fetched_at,
        }


def upsert_yahoo_bars(symbol: str, bars: pd.DataFrame) -> int:
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("Enter a market symbol.")
    if bars.empty:
        return 0

    fetched_at = datetime.now(timezone.utc)
    with SessionLocal() as session:
        for timestamp, row in bars.iterrows():
            bar_date = timestamp.date() if hasattr(timestamp, "date") else timestamp
            record = session.get(YahooDailyBar, (normalized_symbol, bar_date))
            if record is None:
                record = YahooDailyBar(
                    symbol=normalized_symbol,
                    bar_date=bar_date,
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["volume"]),
                    fetched_at=fetched_at,
                )
                session.add(record)
            else:
                record.open = float(row["open"])
                record.high = float(row["high"])
                record.low = float(row["low"])
                record.close = float(row["close"])
                record.volume = float(row["volume"])
                record.fetched_at = fetched_at
        session.commit()
    return len(bars)


def read_yahoo_bars(symbol: str, start_date: date) -> list[dict[str, object]]:
    normalized_symbol = symbol.strip().upper()
    with Session(engine) as session:
        records = (
            session.query(YahooDailyBar)
            .filter(
                YahooDailyBar.symbol == normalized_symbol,
                YahooDailyBar.bar_date >= start_date,
            )
            .order_by(YahooDailyBar.bar_date.asc())
            .all()
        )
        return [
            {
                "date": record.bar_date,
                "open": record.open,
                "high": record.high,
                "low": record.low,
                "close": record.close,
                "volume": record.volume,
            }
            for record in records
        ]


def yahoo_bar_status(symbol: str) -> dict[str, object]:
    normalized_symbol = symbol.strip().upper()
    with Session(engine) as session:
        count = (
            session.query(func.count(YahooDailyBar.bar_date))
            .filter(YahooDailyBar.symbol == normalized_symbol)
            .scalar()
        )
        latest_date = (
            session.query(func.max(YahooDailyBar.bar_date))
            .filter(YahooDailyBar.symbol == normalized_symbol)
            .scalar()
        )
        latest_fetch = (
            session.query(func.max(YahooDailyBar.fetched_at))
            .filter(YahooDailyBar.symbol == normalized_symbol)
            .scalar()
        )
    return {
        "symbol": normalized_symbol,
        "bar_count": int(count or 0),
        "latest_bar_date": latest_date.isoformat() if latest_date else None,
        "last_fetched_at": latest_fetch.isoformat() if latest_fetch else None,
    }
