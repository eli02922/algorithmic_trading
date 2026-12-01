from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

import streamlit as st

from app.backtesting import backtest, compare_strategies
from app.config import get_settings
from app.database import create_tables, recent_backtests, save_backtest
from app.market_data import MarketDataError, fetch_daily_bars, parse_daily_bars_csv
from app.strategies import STRATEGIES, latest_signal

st.set_page_config(page_title="Paper Trading Lab", layout="wide")
st.title("Paper Trading Lab")
st.warning(
    "PAPER ONLY — this app analyzes historical daily bars. It cannot place live orders "
    "or move money. Market data may be delayed or incomplete."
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
        "Starting capital (same currency as the ticker)",
        min_value=100.0,
        value=float(settings.starting_capital),
        step=100.0,
    )
    run_clicked = st.button("Analyze and backtest", type="primary")

csv_digest = sha256(csv_file.getvalue()).hexdigest() if csv_file is not None else ""
input_signature = (market, symbol, period, strategy, float(capital), csv_digest)
if st.session_state.get("input_signature") != input_signature:
    st.session_state["input_signature"] = input_signature
    for key in ("bars", "result", "comparison", "signal", "run_id"):
        st.session_state.pop(key, None)

st.caption(
    "Default simulated transaction costs are assumptions, not a broker quote. "
    "Replace them with the selected venue's current fees and realistic slippage before interpreting results."
)
st.caption(
    f"Risk limits: {settings.risk_per_trade:.1%} per trade; "
    f"{settings.daily_loss_limit:.1%} daily loss stop; "
    f"maximum {settings.max_open_positions} open positions."
)
if market == "PH_STOCKS":
    st.warning(
        "PSE mode uses a CSV you provide. Broker commission, exchange/clearing fees, "
        "taxes, and slippage are not verified; displayed backtest costs are generic "
        "placeholders, not a PSE cost estimate."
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
            else fetch_daily_bars(symbol, period)
        )
        simulation_settings = replace(
            settings,
            market=market,
            currency="PHP" if market == "PH_STOCKS" else settings.currency,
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

    if signal.action == "BUY":
        st.info(
            f"Research levels only — stop: {signal.stop_loss:,.2f}, "
            f"take-profit: {signal.take_profit:,.2f}, "
            f"risk/reward: {signal.risk_reward:.1f}:1."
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
