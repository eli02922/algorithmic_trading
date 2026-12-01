import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export type MarketMode = 'yahoo' | 'pse';
export type Strategy = 'ema_crossover' | 'rsi' | 'macd' | 'combined';
export type HistoryPeriod = '6mo' | '1y' | '2y' | '5y' | '10y';
export type PaperAction = 'approve' | 'reject' | 'cancel';

export interface ApiHealth {
  status: string;
  paper_trading_only: boolean;
  live_orders_enabled: boolean;
}

export interface ApiConfig {
  mode: string;
  live_orders_enabled: boolean;
  starting_capital: number;
  risk_per_trade: number;
  daily_loss_limit: number;
  max_open_positions: number;
  fee_schedule: string;
  generic_fee_rate_assumption: number | null;
  slippage_rate_assumption: number;
  yahoo_symbols: string[];
  yahoo_full_refresh_period: string;
  yahoo_dataframe_cache_limit_mb: number;
}

export interface Signal {
  symbol: string;
  strategy: Strategy;
  action: 'BUY' | 'SELL' | 'HOLD';
  timestamp: string;
  price: number;
  stop_loss: number | null;
  take_profit: number | null;
  risk_reward: number | null;
  reasons: string[];
}

export interface Trade {
  entry_time: string;
  exit_time: string;
  entry_price: number;
  exit_price: number;
  quantity: number;
  net_pnl: number;
  exit_reason: string;
  fees: number;
}

export interface BacktestResult {
  symbol: string;
  strategy: Strategy;
  fee_schedule: string;
  currency: string;
  starting_capital: number;
  ending_equity: number;
  total_return_pct: number;
  max_drawdown_pct: number;
  trades: number;
  win_rate_pct: number;
  total_fees: number;
  trades_log: Trade[];
  run_id?: number;
}

export interface StrategyComparison {
  symbol: string;
  strategy: Strategy;
  fee_schedule: string;
  currency: string;
  starting_capital: number;
  ending_equity: number;
  total_return_pct: number;
  max_drawdown_pct: number;
  trades: number;
  win_rate_pct: number;
  total_fees: number;
}

export interface DailyBar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface YahooHistory {
  symbol: string;
  period: HistoryPeriod;
  bars: DailyBar[];
}

export interface PaperOrder {
  id: number;
  symbol: string;
  strategy: Strategy;
  signal_timestamp: string;
  status: string;
  quantity: number;
  entry_price: number;
  stop_loss: number;
  take_profit: number;
  entry_fee: number;
  exit_price: number | null;
  exit_fee: number | null;
  realized_pnl: number | null;
  created_at: string;
  closed_at: string | null;
}

export interface PaperAccount {
  mode: string;
  currency: string;
  starting_capital: number;
  available_cash: number;
  portfolio_value_at_entry_prices: number;
  unallocated_profit_cash: number;
  realized_pnl: number;
  daily_realized_pnl_utc: number;
  daily_loss_limit_reached: boolean;
  pending_approvals: number;
  open_positions: PaperOrder[];
}

export interface BacktestHistoryRow {
  id: number;
  symbol: string;
  strategy: Strategy;
  fee_schedule: string | null;
  currency: string | null;
  starting_capital: number;
  ending_equity: number;
  total_return_pct: number;
  max_drawdown_pct: number;
  total_fees: number;
  created_at: string;
}

export interface YahooSymbolStatus {
  symbol: string;
  bar_count: number;
  latest_bar_date: string | null;
  last_fetched_at: string | null;
}

export interface YahooSyncStatus {
  symbols: string[];
  incremental_schedule: string;
  full_refresh_schedule: string;
  full_refresh_period: string;
  dataframe_cache_limit_mb: number;
  dataframe_cache_limit_is_soft: boolean;
  data: YahooSymbolStatus[];
}

export interface PaperOrderProposal extends PaperOrder {
  duplicate_signal: boolean;
}

@Injectable({ providedIn: 'root' })
export class TradingApi {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = '';

  health(): Observable<ApiHealth> {
    return this.http.get<ApiHealth>(`${this.baseUrl}/health`);
  }

  config(): Observable<ApiConfig> {
    return this.http.get<ApiConfig>(`${this.baseUrl}/config`);
  }

  yahooStatus(): Observable<YahooSyncStatus> {
    return this.http.get<YahooSyncStatus>(`${this.baseUrl}/market-data/yahoo/status`);
  }

  yahooHistory(symbol: string, period: HistoryPeriod): Observable<YahooHistory> {
    return this.http.get<YahooHistory>(
      `${this.baseUrl}/market-data/yahoo/${encodeURIComponent(symbol)}`,
      { params: { period } },
    );
  }

  signal(symbol: string, strategy: Strategy, period: HistoryPeriod): Observable<Signal> {
    return this.http.get<Signal>(`${this.baseUrl}/signal/${encodeURIComponent(symbol)}`, {
      params: { strategy, period },
    });
  }

  yahooBacktest(
    symbol: string,
    strategy: Strategy,
    period: HistoryPeriod,
    currency: string,
    startingCapital: number,
  ): Observable<BacktestResult> {
    return this.http.post<BacktestResult>(
      `${this.baseUrl}/backtests/${encodeURIComponent(symbol)}/${strategy}`,
      null,
      {
        params: {
          period,
          currency,
          starting_capital: String(startingCapital),
        },
      },
    );
  }

  yahooComparison(
    symbol: string,
    period: HistoryPeriod,
    currency: string,
    startingCapital: number,
  ): Observable<StrategyComparison[]> {
    return this.http.get<StrategyComparison[]>(
      `${this.baseUrl}/backtests/${encodeURIComponent(symbol)}/comparison`,
      {
        params: {
          period,
          currency,
          starting_capital: String(startingCapital),
        },
      },
    );
  }

  csvSignal(symbol: string, strategy: Strategy, file: File): Observable<Signal> {
    const form = this.csvForm(file);
    return this.http.post<Signal>(
      `${this.baseUrl}/csv/${encodeURIComponent(symbol)}/signal`,
      form,
      { params: { strategy } },
    );
  }

  csvBacktest(
    symbol: string,
    strategy: Strategy,
    file: File,
    startingCapital: number,
  ): Observable<BacktestResult> {
    const form = this.csvForm(file);
    return this.http.post<BacktestResult>(
      `${this.baseUrl}/csv/${encodeURIComponent(symbol)}/backtests/${strategy}`,
      form,
      { params: { starting_capital: String(startingCapital) } },
    );
  }

  csvComparison(
    symbol: string,
    file: File,
    startingCapital: number,
  ): Observable<StrategyComparison[]> {
    const form = this.csvForm(file);
    return this.http.post<StrategyComparison[]>(
      `${this.baseUrl}/csv/${encodeURIComponent(symbol)}/comparison`,
      form,
      { params: { starting_capital: String(startingCapital) } },
    );
  }

  proposeCsvPaperOrder(
    symbol: string,
    strategy: Strategy,
    quantity: number,
    file: File,
  ): Observable<PaperOrderProposal> {
    const form = this.csvForm(file);
    const params = new HttpParams().set('quantity', String(quantity)).set('strategy', strategy);
    return this.http.post<PaperOrderProposal>(
      `${this.baseUrl}/csv/${encodeURIComponent(symbol)}/paper-orders/${strategy}`,
      form,
      { params },
    );
  }

  paperAccount(): Observable<PaperAccount> {
    return this.http.get<PaperAccount>(`${this.baseUrl}/paper/account`);
  }

  paperOrders(): Observable<PaperOrder[]> {
    return this.http.get<PaperOrder[]>(`${this.baseUrl}/paper/orders`);
  }

  transitionPaperOrder(id: number, action: PaperAction): Observable<PaperOrder> {
    return this.http.post<PaperOrder>(`${this.baseUrl}/paper/orders/${id}/${action}`, null);
  }

  closePaperOrder(id: number, exitPrice: number): Observable<PaperOrder> {
    return this.http.post<PaperOrder>(`${this.baseUrl}/paper/orders/${id}/close`, {
      exit_price: exitPrice,
    });
  }

  backtestHistory(): Observable<BacktestHistoryRow[]> {
    return this.http.get<BacktestHistoryRow[]>(`${this.baseUrl}/backtests`);
  }

  private csvForm(file: File): FormData {
    const form = new FormData();
    form.append('file', file, file.name);
    return form;
  }
}
