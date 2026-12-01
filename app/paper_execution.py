from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import PaperOrder, SessionLocal
from app.fees import transaction_fee
from app.strategies import STRATEGIES, Signal

PENDING = "PENDING_APPROVAL"
OPEN = "PAPER_OPEN"
CLOSED = "PAPER_CLOSED"
REJECTED = "REJECTED"
CANCELLED = "CANCELLED"
ACTIVE_STATUSES = (PENDING, OPEN)

PaperAction = Literal["approve", "reject", "cancel", "close"]


class PaperOrderNotFoundError(LookupError):
    pass


class PaperOrderStateError(ValueError):
    pass


def propose_paper_order(
    signal: Signal, quantity: float, settings: Settings
) -> tuple[PaperOrder, bool]:
    symbol = signal.symbol.strip().upper()
    if not symbol:
        raise ValueError("A symbol is required for a paper order.")
    if signal.action != "BUY":
        raise ValueError("Only confirmed BUY signals can be proposed as paper orders.")
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError("Paper share quantity must be a positive finite number.")
    if signal.strategy not in STRATEGIES:
        raise ValueError("The paper order strategy is not supported.")
    if signal.stop_loss is None or signal.take_profit is None or signal.risk_reward is None:
        raise ValueError("The signal must have valid entry, stop, target, and at least 2:1 reward/risk.")
    prices = (signal.price, signal.stop_loss, signal.take_profit, signal.risk_reward)
    if any(not math.isfinite(value) for value in prices):
        raise ValueError("The signal's entry, stop, target, and reward/risk must be finite.")
    if (
        signal.price <= 0
        or signal.stop_loss <= 0
        or signal.take_profit <= signal.price
        or signal.stop_loss >= signal.price
        or (signal.take_profit - signal.price) / (signal.price - signal.stop_loss) < 2
        or signal.risk_reward < 2
    ):
        raise ValueError("The signal must have valid entry, stop, target, and at least 2:1 reward/risk.")

    with SessionLocal() as session:
        existing = _find_signal_order(session, symbol, signal.strategy, signal.timestamp)
        if existing is not None:
            return existing, True

        _ensure_daily_loss_not_reached(session, settings)
        active_orders = _active_orders(session)
        if len(active_orders) >= settings.max_open_positions:
            raise ValueError("The maximum number of pending and open paper positions is reached.")

        entry_price = signal.price * (1 + settings.slippage_rate)
        stop_loss = signal.stop_loss
        take_profit = max(
            signal.take_profit,
            entry_price + 2 * (entry_price - stop_loss),
        )
        estimated_entry_fee = transaction_fee(quantity * entry_price, "BUY", settings)
        estimated_exit_fee = transaction_fee(quantity * stop_loss, "SELL", settings)
        planned_risk = quantity * (entry_price - stop_loss) + estimated_entry_fee + estimated_exit_fee
        realized_pnl = _closed_realized_pnl(session)
        risk_equity = max(0.0, settings.starting_capital + min(0.0, realized_pnl))
        if planned_risk > risk_equity * settings.risk_per_trade:
            raise ValueError("This quantity exceeds the configured 1% maximum risk per trade.")

        committed_cash = sum(
            order.quantity * order.entry_price + order.entry_fee for order in active_orders
        )
        required_cash = quantity * entry_price + estimated_entry_fee
        available_cash = risk_equity - committed_cash
        if required_cash > available_cash:
            raise ValueError("This quantity exceeds available paper cash; leverage is disabled.")

        order = PaperOrder(
            symbol=symbol,
            strategy=signal.strategy,
            signal_timestamp=signal.timestamp,
            status=PENDING,
            quantity=quantity,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            entry_fee=estimated_entry_fee,
        )
        session.add(order)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = _find_signal_order(session, symbol, signal.strategy, signal.timestamp)
            if existing is None:
                raise
            return existing, True
        session.refresh(order)
        return order, False


def transition_paper_order(
    order_id: int,
    action: PaperAction,
    settings: Settings,
    exit_price: float | None = None,
) -> PaperOrder:
    with SessionLocal.begin() as session:
        order = session.query(PaperOrder).filter(PaperOrder.id == order_id).one_or_none()
        if order is None:
            raise PaperOrderNotFoundError(f"Paper order {order_id} was not found.")

        if action in ("approve", "reject", "cancel"):
            if order.status != PENDING:
                raise PaperOrderStateError(
                    f"Cannot {action} paper order {order_id} from status {order.status}."
                )
            if action == "approve":
                _ensure_daily_loss_not_reached(session, settings)
                other_active = [
                    item
                    for item in _active_orders(session)
                    if item.id != order.id
                ]
                if len(other_active) >= settings.max_open_positions:
                    raise ValueError("The maximum number of pending and open paper positions is reached.")
                other_committed_cash = sum(
                    item.quantity * item.entry_price + item.entry_fee for item in other_active
                )
                required_cash = order.quantity * order.entry_price + order.entry_fee
                realized_pnl = _closed_realized_pnl(session)
                risk_equity = max(0.0, settings.starting_capital + min(0.0, realized_pnl))
                planned_risk = (
                    order.quantity * (order.entry_price - order.stop_loss)
                    + order.entry_fee
                    + transaction_fee(
                        order.quantity * order.stop_loss, "SELL", settings
                    )
                )
                if planned_risk > risk_equity * settings.risk_per_trade:
                    raise ValueError("This quantity exceeds the configured 1% maximum risk per trade.")
                available_cash = risk_equity - other_committed_cash
                if required_cash > available_cash:
                    raise ValueError("Insufficient paper cash to approve this order.")
                order.status = OPEN
            elif action == "reject":
                order.status = REJECTED
            else:
                order.status = CANCELLED
        elif action == "close":
            if order.status != OPEN:
                raise PaperOrderStateError(
                    f"Cannot close paper order {order_id} from status {order.status}."
                )
            if exit_price is None or not math.isfinite(exit_price) or exit_price <= 0:
                raise ValueError("A positive finite manual paper exit price is required.")
            exit_fee = transaction_fee(order.quantity * exit_price, "SELL", settings)
            order.exit_price = exit_price
            order.exit_fee = exit_fee
            order.realized_pnl = (
                order.quantity * (exit_price - order.entry_price) - order.entry_fee - exit_fee
            )
            order.closed_at = datetime.now(timezone.utc)
            order.status = CLOSED
        else:
            raise ValueError(f"Unsupported paper order action '{action}'.")

        session.flush()
        session.refresh(order)
        return order


def paper_account_summary(settings: Settings) -> dict[str, object]:
    with SessionLocal() as session:
        orders = list(session.query(PaperOrder).all())
        realized_pnl = sum(
            order.realized_pnl or 0.0 for order in orders if order.status == CLOSED
        )
        active_orders = [order for order in orders if order.status in ACTIVE_STATUSES]
        open_orders = [order for order in active_orders if order.status == OPEN]
        committed_cash = sum(
            order.quantity * order.entry_price + order.entry_fee for order in active_orders
        )
        trading_cash = settings.starting_capital + min(0.0, realized_pnl)
        available_cash = max(0.0, trading_cash - committed_cash)
        unallocated_profit_cash = max(0.0, realized_pnl)
        portfolio_value = available_cash + sum(
            order.quantity * order.entry_price for order in open_orders
        ) + unallocated_profit_cash
        daily_pnl = _daily_realized_pnl(orders)
        daily_loss_limit_reached = (
            daily_pnl <= -settings.starting_capital * settings.daily_loss_limit
        )
        return {
            "mode": "paper",
            "currency": settings.currency,
            "starting_capital": settings.starting_capital,
            "available_cash": available_cash,
            "portfolio_value_at_entry_prices": portfolio_value,
            "unallocated_profit_cash": unallocated_profit_cash,
            "realized_pnl": realized_pnl,
            "daily_realized_pnl_utc": daily_pnl,
            "daily_loss_limit_reached": daily_loss_limit_reached,
            "pending_approvals": sum(order.status == PENDING for order in active_orders),
            "open_positions": [_serialize_order(order) for order in open_orders],
        }


def serialize_paper_order(order: PaperOrder) -> dict[str, object]:
    return _serialize_order(order)


def _find_signal_order(
    session: Session, symbol: str, strategy: str, signal_timestamp: str
) -> PaperOrder | None:
    return (
        session.query(PaperOrder)
        .filter(
            PaperOrder.symbol == symbol,
            PaperOrder.strategy == strategy,
            PaperOrder.signal_timestamp == signal_timestamp,
        )
        .one_or_none()
    )


def _active_orders(session: Session) -> list[PaperOrder]:
    return (
        session.query(PaperOrder)
        .filter(PaperOrder.status.in_(ACTIVE_STATUSES))
        .all()
    )


def _closed_realized_pnl(session: Session) -> float:
    return sum(
        order.realized_pnl or 0.0
        for order in session.query(PaperOrder).filter(PaperOrder.status == CLOSED).all()
    )


def _daily_realized_pnl(orders: list[PaperOrder]) -> float:
    today_utc = datetime.now(timezone.utc).date()
    return sum(
        order.realized_pnl or 0.0
        for order in orders
        if order.status == CLOSED
        and order.closed_at is not None
        and order.closed_at.date() == today_utc
    )


def _ensure_daily_loss_not_reached(session: Session, settings: Settings) -> None:
    closed_orders = (
        session.query(PaperOrder).filter(PaperOrder.status == CLOSED).all()
    )
    daily_pnl = _daily_realized_pnl(closed_orders)
    if daily_pnl <= -settings.starting_capital * settings.daily_loss_limit:
        raise ValueError("The 2% daily realized-loss limit is reached; new paper entries are disabled.")


def _serialize_order(order: PaperOrder) -> dict[str, object]:
    return {
        "id": order.id,
        "symbol": order.symbol,
        "strategy": order.strategy,
        "signal_timestamp": order.signal_timestamp,
        "status": order.status,
        "quantity": order.quantity,
        "entry_price": order.entry_price,
        "stop_loss": order.stop_loss,
        "take_profit": order.take_profit,
        "entry_fee": order.entry_fee,
        "exit_price": order.exit_price,
        "exit_fee": order.exit_fee,
        "realized_pnl": order.realized_pnl,
        "created_at": order.created_at.isoformat(),
        "closed_at": order.closed_at.isoformat() if order.closed_at else None,
    }
