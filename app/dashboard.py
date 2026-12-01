from __future__ import annotations

import json
from dataclasses import replace
from hashlib import sha256

import streamlit as st

from app.backtesting import backtest, compare_strategies
from app.config import get_settings
from app.database import create_tables, recent_backtests, recent_paper_orders, save_backtest
from app.market_data import MarketDataError, parse_daily_bars_csv
from app.paper_execution import (
    paper_account_summary,
    propose_paper_order,
    serialize_paper_order,
    transition_paper_order,
)
from app.strategies import STRATEGIES, latest_signal
from app.yahoo_sync import load_yahoo_daily_bars

st.set_page_config(page_title="Paper Trading Lab", layout="wide")
st.title("Paper Trading Lab")
st.warning(
    "PAPER ONLY — this app analyzes historical daily bars and records simulated orders. "
    "It cannot place live orders or move money. Market data may be delayed or incomplete."
)
create_tables()

settings = get_settings()
with st.sidebar:
    st.header("Simulation settings")
    market_options = ["PH_STOCKS", "OTHER"]
    market = st.selectbox(
        "Market",
        market_options,
        index=market_options.index(settings.market),
        format_func=lambda value: (
            "Philippine stocks (CSV, manual data)" if value == "PH_STOCKS" else "Other markets (Yahoo history)"
        ),
    )
    currency = "PHP"
    if market == "OTHER":
        currency = st.selectbox(
            "Yahoo ticker quote currency",
            ["USD", "PHP", "CAD", "EUR", "GBP", "AUD", "JPY", "HKD"],
            help="Choose the currency reported by Yahoo for the ticker. No currency conversion is applied.",
        )
    symbol = st.text_input("Ticker symbol", value="", placeholder="e.g. BDO").strip().upper()
    csv_file = None
    if market == "PH_STOCKS":
        csv_file = st.file_uploader(
            "Daily OHLCV CSV",
            type=["csv"],
            help="Expected columns: date, open, high, low, close, volume. One daily bar per date.",
        )
        st.download_button(
            "Download CSV header template",
            "date,open,high,low,close,volume\n",
            file_name="pse_daily_ohlcv_template.csv",
            mime="text/csv",
        )
    period = st.selectbox("History", ["1y", "2y", "5y", "10y"], index=1)
    strategy = st.selectbox("Strategy", STRATEGIES, index=3)
    capital = st.number_input(
        f"Starting capital ({currency})",
        min_value=100.0,
        value=float(settings.starting_capital),
        step=100.0,
    )
    run_clicked = st.button("Analyze and backtest", type="primary")

csv_digest = sha256(csv_file.getvalue()).hexdigest() if csv_file is not None else ""
input_signature = (market, currency, symbol, period, strategy, float(capital), csv_digest)
if st.session_state.get("input_signature") != input_signature:
    st.session_state["input_signature"] = input_signature
    for key in ("bars", "result", "comparison", "signal", "run_id"):
        st.session_state.pop(key, None)

if market == "PH_STOCKS":
    st.caption(
        "Fees use the published COL Financial schedule; slippage remains illustrative. "
        "Verify current charges before relying on any simulation."
    )
else:
    st.caption(
        "Yahoo daily bars are stored in SQLite and loaded from the persistent cache. The FastAPI "
        "service syncs YAHOO_SYMBOLS incrementally at 06:00 Asia/Manila Monday-Saturday and runs "
        f"a weekly full refresh Saturday at 06:30; tracked symbols: {', '.join(settings.yahoo_symbols) or 'none'}. "
        f"The in-memory DataFrame cache target is {settings.yahoo_cache_limit_mb} MB (soft limit). "
        "Yahoo is accessed through yfinance, an unofficial wrapper, and data may be delayed or incomplete. "
        "Other-market fees use the generic PAPER_FEE_RATE assumption."
    )
st.caption(
    f"Risk limits: {settings.risk_per_trade:.1%} per trade; "
    f"{settings.daily_loss_limit:.1%} daily loss stop; "
    f"maximum {settings.max_open_positions} open positions."
)
if market == "PH_STOCKS":
    st.warning(
        "PSE mode uses a CSV you provide and estimates fees using COL Financial's "
        "published schedule. COL account activation currently requires PHP 25,000, "
        "which exceeds the stated PHP 1,000–5,000 live-capital limit. This app remains "
        "paper-only; simulated prices, slippage, and fill behavior are not execution quotes."
    )

if run_clicked:
    if not symbol:
        st.error("Enter a ticker symbol.")
        st.stop()
    if market == "PH_STOCKS" and csv_file is None:
        st.error("Upload a permitted PSE or broker-provided daily OHLCV CSV.")
        st.stop()
    try:
        bars = (
            parse_daily_bars_csv(csv_file.getvalue())
            if market == "PH_STOCKS"
            else load_yahoo_daily_bars(symbol, period, settings)
        )
        simulation_settings = replace(
            settings,
            market=market,
            currency=currency,
            fee_schedule="COL_FINANCIAL" if market == "PH_STOCKS" else "GENERIC",
            starting_capital=float(capital),
        )
        chosen = backtest(bars, symbol, strategy, simulation_settings)
        comparison = compare_strategies(bars, symbol, simulation_settings)
        latest = latest_signal(bars, symbol, strategy)
    except MarketDataError as error:
        st.error(str(error))
        st.stop()
    except ValueError as error:
        st.error(str(error))
        st.stop()

    run_id = save_backtest(chosen.to_dict())
    st.session_state["bars"] = bars
    st.session_state["result"] = chosen.to_dict()
    st.session_state["comparison"] = comparison
    st.session_state["signal"] = latest
    st.session_state["run_id"] = run_id

if "result" in st.session_state:
    result = st.session_state["result"]
    signal = st.session_state["signal"]
    summary = st.columns(5)
    summary[0].metric("Latest signal", signal.action)
    summary[1].metric("Last close", f"{signal.price:,.2f}")
    summary[2].metric("Simulated return", f"{result['total_return_pct']:.2f}%")
    summary[3].metric("Maximum drawdown", f"{result['max_drawdown_pct']:.2f}%")
    summary[4].metric("Simulated fees", f"{result['total_fees']:,.2f}")
    st.caption(
        f"Fee schedule: {result['fee_schedule']} | Currency: {result['currency']}"
    )

    if signal.action == "BUY":
        st.info(
            f"Research levels only — stop: {signal.stop_loss:,.2f}, "
            f"take-profit: {signal.take_profit:,.2f}, "
            f"risk/reward: {signal.risk_reward:.1f}:1."
        )
        if market == "PH_STOCKS":
            quantity = st.number_input(
                "Paper share quantity",
                min_value=1.0,
                value=1.0,
                step=1.0,
                key="paper_order_quantity",
            )
            st.caption("PSE board-lot rules vary by security; quantity is not checked against lot sizes.")
            if st.button("Propose paper order for approval", key="propose_paper_order"):
                try:
                    order, duplicate = propose_paper_order(signal, quantity, settings)
                except ValueError as error:
                    st.error(str(error))
                else:
                    status = "Existing order reused" if duplicate else "Paper order awaits approval"
                    st.success(f"{status}: #{order.id} — {order.symbol}, {order.quantity:g} shares.")
        else:
            st.info(
                "Yahoo Finance runs are for analysis and backtesting only. "
                "The simulated order ledger is configured for PSE/PHP and is disabled here."
            )
    else:
        st.info("No current entry level is proposed. A signal is not an instruction to trade.")

    st.subheader("Strategy comparison")
    st.dataframe(st.session_state["comparison"], use_container_width=True, hide_index=True)
    st.subheader("Historical close")
    st.line_chart(st.session_state["bars"]["close"])
    st.subheader("Simulated completed trades")
    trades = result["trades_log"]
    if trades:
        st.dataframe(trades, use_container_width=True, hide_index=True)
    else:
        st.write("No completed trades for this strategy and history.")

st.subheader("Saved paper backtests")
history = recent_backtests(10)
if history:
    st.dataframe(
        [
            {
                "Run": run.id,
                "Symbol": run.symbol,
                "Strategy": run.strategy,
                "Fee schedule": json.loads(run.result_json).get("fee_schedule", "legacy"),
                "Currency": json.loads(run.result_json).get("currency", "legacy"),
                "Return %": round(run.total_return_pct, 2),
                "Max drawdown %": round(run.max_drawdown_pct, 2),
                "Fees": round(run.total_fees, 2),
                "Created (UTC)": run.created_at.isoformat(),
            }
            for run in history
        ],
        use_container_width=True,
        hide_index=True,
    )
else:
    st.write("No backtests saved yet.")

st.subheader("Paper execution")
if market == "OTHER":
    st.info(
        "The account and order history below are the separate PSE/PHP paper ledger. "
        "Yahoo Finance runs cannot create orders in it."
    )
st.caption(
    "Approvals only create simulated positions. Prices are not live; stops and targets "
    "do not execute automatically. Close a paper position manually using a price you provide."
)
account = paper_account_summary(settings)
account_columns = st.columns(4)
account_columns[0].metric("Starting paper cash", f"{account['starting_capital']:,.2f} {account['currency']}")
account_columns[1].metric("Available paper cash", f"{account['available_cash']:,.2f} {account['currency']}")
account_columns[2].metric("Realized paper P/L", f"{account['realized_pnl']:,.2f} {account['currency']}")
account_columns[3].metric("Open positions", len(account["open_positions"]))
if account["daily_loss_limit_reached"]:
    st.error("The 2% daily realized-loss limit is reached; new paper entries are disabled.")

paper_orders = recent_paper_orders(20)
if paper_orders:
    st.dataframe(
        [serialize_paper_order(order) for order in paper_orders],
        use_container_width=True,
        hide_index=True,
    )
    for order in paper_orders:
        if order.status == "PENDING_APPROVAL":
            approve_col, reject_col, detail_col = st.columns([1, 1, 5])
            if approve_col.button("Approve paper", key=f"approve_paper_{order.id}"):
                try:
                    transition_paper_order(order.id, "approve", settings)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()
            if reject_col.button("Reject", key=f"reject_paper_{order.id}"):
                try:
                    transition_paper_order(order.id, "reject", settings)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()
            detail_col.caption(
                f"#{order.id} {order.symbol}: {order.quantity:g} shares at "
                f"{order.entry_price:,.2f}; stop {order.stop_loss:,.2f}, "
                f"target {order.take_profit:,.2f}."
            )
        elif order.status == "PAPER_OPEN":
            close_col, detail_col = st.columns([1, 5])
            exit_price = close_col.number_input(
                "Manual paper exit price",
                min_value=0.01,
                value=float(order.entry_price),
                key=f"paper_exit_price_{order.id}",
            )
            if close_col.button("Close paper position", key=f"close_paper_{order.id}"):
                try:
                    transition_paper_order(
                        order.id, "close", settings, exit_price=exit_price
                    )
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()
            detail_col.caption(
                f"#{order.id} {order.symbol}: {order.quantity:g} shares; "
                f"stop {order.stop_loss:,.2f}, target {order.take_profit:,.2f}."
            )
else:
    st.write("No paper orders yet.")
