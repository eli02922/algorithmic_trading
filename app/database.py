from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, Text, create_engine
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
