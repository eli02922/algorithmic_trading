# Paper Trading Research Agent

This project provides historical market analysis, strategy comparison, paper backtesting,
and a simulated order-approval workflow. It does **not** connect to a broker, place live
orders, automate Maya, or move money. There is no live-trading switch.
The API has no authentication and is intended for local development only; do not expose it
to the public internet.

The market-data adapter uses Yahoo Finance daily history through `yfinance`, an unofficial
wrapper rather than an official Yahoo developer API. This data can be delayed, incomplete,
adjusted, or unavailable for a symbol. It is for research—not execution-grade pricing.
For Yahoo symbols, select the ticker's quote currency in the dashboard; currency conversion
is not modeled.

The default target is Philippine stocks (`PAPER_MARKET=PH_STOCKS`, `PAPER_CURRENCY=PHP`)
using COL Financial's published fee schedule for paper simulations. PSE analysis uses a
daily OHLCV CSV that you provide; Yahoo Finance returned no data for the PSE symbol tested
(`ALI.PS`), so the application does not assume Yahoo covers PSE. The
[PSE data-products page](https://www.pse.com.ph/data-products/) lists real-time,
end-of-day, and historical data products. PSE also documents exchange market-data/FIX
infrastructure on its [trading-engine page](https://www.pse.com.ph/pse-new-trading-engine/);
I did not verify a public self-service retail API for an individual investor.

## Requirements

- Python 3.12+
- Node.js 24+ and npm for the Angular dashboard
- A network connection for Yahoo Finance history when using `PAPER_MARKET=OTHER`
- PowerShell on Windows (commands below use PowerShell syntax)

## Install

```powershell
py -3 -c "import sys; assert sys.version_info >= (3, 12), 'Install Python 3.12 or newer first'"
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` to set simulated starting capital in the same currency as the selected ticker.
Never put broker credentials in this file: no broker integration is implemented.
`PAPER_FEE_SCHEDULE=COL_FINANCIAL` applies COL Financial's published PSE transaction-fee
schedule. Slippage remains illustrative and is not an execution quote. For other markets,
set `PAPER_FEE_SCHEDULE=GENERIC`; `PAPER_FEE_RATE` is then an illustrative placeholder.
Set `YAHOO_SYMBOLS` to a comma-separated watchlist (default `AAPL`) for scheduled Yahoo
updates. `YAHOO_FULL_REFRESH_PERIOD` sets the weekly history window, and
`YAHOO_CACHE_LIMIT_MB` sets the in-memory DataFrame cache target (default 8 MB).

Run the test suite with:

```powershell
python -m pytest
```

## Run the Angular dashboard

```powershell
cd frontend
npm install
npm start
```

Open `http://localhost:4200`. Start the FastAPI service in a separate terminal as described
below; the Angular development server proxies API requests to `http://127.0.0.1:8000`.
Choose Yahoo daily history or upload a PSE OHLCV CSV, set a ticker, strategy, period, and
starting capital, then select **Run analysis**. The dashboard shows signal levels, strategy
comparisons, backtest results, saved runs, and the paper-order ledger. Yahoo-mode runs are
analysis/backtests only because the paper-order ledger is reserved for PSE/PHP. No broker
account or API key is needed.

Validate the Angular app with `npm run build` and `npm test` from the `frontend` folder.

The prior Streamlit interface remains available as an alternate Python-only UI:

```powershell
streamlit run app/dashboard.py
```

The Yahoo updater runs in the FastAPI process, so keep `uvicorn app.api:app` running for
scheduled updates. It fetches incremental daily bars Monday-Saturday at 06:00 Asia/Manila,
overlapping the latest stored date by three days to repair recent gaps or adjustments. A
full history refresh runs Saturdays at 06:30 Asia/Manila and loads the configured period
(default two years). Both paths upsert into SQLite. The dashboard can still perform the
initial fetch if no bars are stored, but a dashboard-only process does not run the scheduler.
The 8 MB setting limits only cached DataFrames, per process; it is a soft cache budget, not
a cap on total Python or system RAM. The SQLite database is persistent and not limited by
this setting. Yahoo data access through `yfinance` is unofficial, can be rate-limited, and
may be delayed or incomplete. Run one API worker: each API process would otherwise start
its own scheduler.

In PSE mode, enter a PSE symbol and upload a daily CSV with columns
`date,open,high,low,close,volume` (one row per trading date). Use data exported or
licensed for your use; the app does not scrape broker pages or PSE. The sidebar can
download a header-only template. For Yahoo Finance history, choose **Other markets**.
Choose a strategy and select **Analyze and backtest** to compare EMA crossover, RSI, MACD,
and combined strategies. Completed runs are saved in local SQLite.

PSE backtests use the fee schedule published in COL Financial's
[official trading-fees FAQ](https://www.colfinancial.com/ape/final2/b_home_new/FAQS.asp#trading_and_handling_fees):
0.25% commission, 12% VAT on commission, 0.005% PSE transaction fee, and 0.01% SCCP fee
on both sides; a 0.1% sales tax is added on sells (effective July 1, 2025). The FAQ says
each computed charge is rounded to two decimal places using symmetric arithmetic rounding.
Its current schedule does not list a minimum commission. Confirm the latest schedule and
any order-specific charges with COL before relying on estimates. Slippage remains a
placeholder. This app is a manual research tool; it does not place broker orders or approve
real trades.

## COL Financial and Maya research

The official [COL account minimum FAQ](https://www.colfinancial.com/ape/final2/b_home_new/FAQS.asp)
states that, starting August 2025, PHP 25,000 is required to activate an account. This is
above the previously stated PHP 1,000-5,000 maximum for initial live capital. Do not raise
that limit or fund an account without separate, explicit authorization; keep this project
paper-only.

COL's official [funding FAQ](https://www.colfinancial.com/ape/final2/b_home_new/FAQS.asp)
lists Maya under **online banking via Bills Payment** and links a COL Maya guide. This is a
manual payment initiated and confirmed by the account holder, not an API or permission for
this app to move money. Any payment or bank charges should be checked in Maya before
confirmation. COL's withdrawal FAQ describes settlement to a bank account enrolled with
COL or a check pickup in Pasig; Maya-wallet withdrawals are not documented there, and
eligibility of a Maya Bank account as the enrolled withdrawal bank was not verified. Never
automate the Maya consumer app or share/store its PIN or OTP.

I did not find an official public COL retail trading API or Python SDK. COL's web/mobile
trading UI is not evidence of API access; this project has no COL adapter and cannot send
orders. The PSE participant listing identifies COL Financial as an active participant:
[PSE participant record](https://www.pse.com.ph/trading-participant-information-col-financial-group-inc/).
This status does not establish API availability.

## Paper order approval

When the latest signal is `BUY`, the dashboard can create a **pending paper order** for a
share quantity you choose. It checks the configured 1% risk-per-trade limit, available
paper cash, a 2:1 planned reward/risk minimum, the two-position limit, and the 2% daily
realized-loss stop. The order is deduplicated by symbol, strategy, and signal timestamp.
You must explicitly approve it in the dashboard before it becomes an open simulated
position. Approval does not contact a broker. Profits are tracked separately and are not
automatically added to the paper trading budget.

Paper positions are closed manually with a price you enter. This phase has no real-time PSE
feed and does not automatically monitor or execute stop-loss/take-profit levels; the daily
loss stop uses realized paper losses in UTC, not intraday unrealized loss. PSE board-lot
rules are not validated. COL fee components are estimates from its published schedule;
slippage and fills remain illustrative, so simulated balances are educational only.

## Run the API

In another PowerShell window, activate the virtual environment and run:

```powershell
uvicorn app.api:app --reload
```

Open `http://127.0.0.1:8000/docs` for the API documentation.

- `GET /health` reports that live orders are disabled.
- `GET /config` returns the paper risk settings.
- `GET /market-data/yahoo/status` reports the configured watchlist, schedules, cache limit,
  and latest stored bar for each scheduled symbol.
- `GET /market-data/yahoo/{symbol}?period=2y` returns cached Yahoo daily OHLCV history.
- `GET /signal/{symbol}` computes the latest signal from cached daily bars (fetching the
  initial history when needed).
- `GET /backtests/{symbol}/comparison` compares the four strategies using cached Yahoo bars.
- `POST /backtests/{symbol}/{strategy}?currency=USD&starting_capital=10000` uses cached
  Yahoo daily history and saves a historical simulation.
- `POST /csv/{symbol}/comparison` compares strategies using an uploaded CSV.
- `POST /csv/{symbol}/signal` computes a signal from a multipart CSV upload.
- `POST /csv/{symbol}/backtests/{strategy}` runs a paper backtest from a CSV upload.
- `POST /csv/{symbol}/paper-orders/{strategy}?quantity=...` proposes a deduplicated
  paper order from a CSV signal.
- `GET /paper/account` and `GET /paper/orders` show simulated account and order state.
- `POST /paper/orders/{id}/approve`, `/reject`, `/cancel`, and `/close` transition a
  simulated order. Closing requires a JSON body such as `{"exit_price": 123.45}`.
- `GET /backtests` lists saved simulations.

## Run the API container

The Docker image runs the API only; run the Angular dashboard locally using the command
above (or use Streamlit as an alternate). A named volume preserves the SQLite database across container restarts:

```powershell
docker build -t paper-trading-agent .
docker volume create paper-trading-data
docker run --rm -p 127.0.0.1:8000:8000 -v paper-trading-data:/data `
  -e DATABASE_URL=sqlite:////data/trading_agent.db paper-trading-agent
```

## Risk and simulation assumptions

- Maximum planned risk per entry, including estimated entry and stop-exit fees, is 1% of
  simulated equity.
- Backtests stop new entries after a 2% daily equity loss for the remainder of that date.
- The paper approval workflow's 2% daily stop uses realized paper losses in UTC only;
  it cannot measure intraday unrealized losses without live prices.
- Backtests size positions by the risk budget and available cash. Paper orders validate
  the quantity you enter against those limits; borrowing and leverage are not modeled.
- A long stop is placed 1.5 ATR below the simulated entry; the target is 3 ATR above it,
  for a planned reward-to-risk ratio of 2:1 before fees and slippage.
- If a bar touches both stop and target, the backtest assumes the stop was hit first.
- Historical tests do not guarantee future results and can be distorted by survivorship
  bias, corporate actions, data quality, market gaps, and unrealistic fills.
- This version does not implement a continuously running bot, live market monitoring,
  automated position exits, or a broker adapter/order state machine. Paper order records
  do not represent real holdings. The account API's portfolio valuation uses entry prices,
  not current market marks.

## Next phases

1. Keep the system paper-only: COL's PHP 25,000 activation minimum exceeds the stated
   PHP 1,000-5,000 live-capital cap, and no public retail trading API was verified.
2. Verify COL's current fees and Maya funding/withdrawal details directly before manually
   opening or funding any account; use market data licensed for the intended purpose.
3. Exercise the paper workflow with permitted PSE daily bars and compare its
   simulated closes against manually checked data.
4. Only after written API access is confirmed and the user explicitly revises the capital
   limit, consider a separate broker-adapter phase that remains disabled by default.

Never automate Maya's consumer application. Maya business payment APIs are not a personal
brokerage funding integration. All funding and withdrawals must be initiated manually and
confirmed by the account holder.
