# Angular paper-trading dashboard

This Angular application is a local-only UI for the FastAPI paper-trading research
service. It analyzes historical data and simulates paper orders; it has no live broker
connection or payment functions.

## Run locally

1. In a separate terminal, from the repository root, start the API:

   ```powershell
   uvicorn app.api:app --reload
   ```

2. From this directory, install dependencies and start Angular:

   ```powershell
   npm install
   npm start
   ```

3. Open `http://localhost:4200`. The development server proxies API requests to
   `http://127.0.0.1:8000`.

The Yahoo symbol watchlist and background schedule are configured through the root `.env`.
The Yahoo data source is daily historical data from `yfinance`, not an official Yahoo API.

## Validate

```powershell
npm run build
npm test
```
