import { HttpErrorResponse } from '@angular/common/http';
import { CommonModule } from '@angular/common';
import { Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import {
  ApiConfig,
  BacktestHistoryRow,
  BacktestResult,
  HistoryPeriod,
  PaperAccount,
  PaperAction,
  PaperOrder,
  Signal,
  Strategy,
  StrategyComparison,
  YahooHistory,
  YahooSyncStatus,
  TradingApi,
} from './trading-api';

@Component({
  imports: [CommonModule, FormsModule],
  selector: 'app-root',
  styleUrl: './app.scss',
  templateUrl: './app.html',
})
export class App implements OnInit {
  private readonly api = inject(TradingApi);

  readonly strategies: Strategy[] = ['combined', 'ema_crossover', 'rsi', 'macd'];
  readonly periods: HistoryPeriod[] = ['6mo', '1y', '2y', '5y', '10y'];
  readonly currencies = ['USD', 'PHP', 'CAD', 'EUR', 'GBP', 'AUD', 'JPY', 'HKD'];

  market: 'yahoo' | 'pse' = 'yahoo';
  symbol = 'AAPL';
  period: HistoryPeriod = '2y';
  strategy: Strategy = 'combined';
  currency = 'USD';
  startingCapital = 10000;
  quantity = 1;
  selectedFile: File | null = null;

  apiOnline = false;
  isRefreshing = false;
  isAnalyzing = false;
  dashboardError = '';
  analysisError = '';
  actionError = '';
  notice = '';

  config: ApiConfig | null = null;
  yahooStatus: YahooSyncStatus | null = null;
  account: PaperAccount | null = null;
  orders: PaperOrder[] = [];
  savedBacktests: BacktestHistoryRow[] = [];
  signal: Signal | null = null;
  result: BacktestResult | null = null;
  comparison: StrategyComparison[] = [];
  yahooHistory: YahooHistory | null = null;
  closePrices: Record<number, number> = {};
  private hasLoadedConfig = false;

  ngOnInit(): void {
    void this.refreshDashboard();
  }

  async refreshDashboard(): Promise<void> {
    this.isRefreshing = true;
    this.dashboardError = '';
    try {
      const [health, config, status, account, orders, history] = await Promise.all([
        firstValueFrom(this.api.health()),
        firstValueFrom(this.api.config()),
        firstValueFrom(this.api.yahooStatus()),
        firstValueFrom(this.api.paperAccount()),
        firstValueFrom(this.api.paperOrders()),
        firstValueFrom(this.api.backtestHistory()),
      ]);
      this.apiOnline = health.status === 'ok';
      this.config = config;
      if (!this.hasLoadedConfig) {
        this.startingCapital = config.starting_capital;
        this.hasLoadedConfig = true;
      }
      this.yahooStatus = status;
      this.account = account;
      this.orders = orders;
      this.savedBacktests = history;
      for (const order of orders) {
        this.closePrices[order.id] ??= order.entry_price;
      }
    } catch (error: unknown) {
      this.apiOnline = false;
      this.dashboardError = this.describeError(error);
    } finally {
      this.isRefreshing = false;
    }
  }

  async analyze(): Promise<void> {
    this.analysisError = '';
    this.actionError = '';
    this.notice = '';
    this.signal = null;
    this.result = null;
    this.comparison = [];
    this.yahooHistory = null;

    if (!this.symbol.trim()) {
      this.analysisError = 'Enter a ticker symbol.';
      return;
    }
    if (!Number.isFinite(this.startingCapital) || this.startingCapital <= 0) {
      this.analysisError = 'Starting capital must be greater than zero.';
      return;
    }
    if (this.market === 'pse' && !this.selectedFile) {
      this.analysisError = 'Upload a daily OHLCV CSV for Philippine-stock research.';
      return;
    }

    this.isAnalyzing = true;
    try {
      const symbol = this.symbol.trim().toUpperCase();
      if (this.market === 'yahoo') {
        const [signal, result, comparison, history] = await Promise.all([
          firstValueFrom(this.api.signal(symbol, this.strategy, this.period)),
          firstValueFrom(
            this.api.yahooBacktest(
              symbol,
              this.strategy,
              this.period,
              this.currency,
              this.startingCapital,
            ),
          ),
          firstValueFrom(
            this.api.yahooComparison(symbol, this.period, this.currency, this.startingCapital),
          ),
          firstValueFrom(this.api.yahooHistory(symbol, this.period)),
        ]);
        this.signal = signal;
        this.result = result;
        this.comparison = comparison;
        this.yahooHistory = history;
      } else {
        const file = this.selectedFile;
        if (!file) {
          return;
        }
        const [signal, result, comparison] = await Promise.all([
          firstValueFrom(this.api.csvSignal(symbol, this.strategy, file)),
          firstValueFrom(this.api.csvBacktest(symbol, this.strategy, file, this.startingCapital)),
          firstValueFrom(this.api.csvComparison(symbol, file, this.startingCapital)),
        ]);
        this.signal = signal;
        this.result = result;
        this.comparison = comparison;
      }
      this.notice = `Analysis completed for ${symbol}. This is historical research, not a trade instruction.`;
      await this.refreshDashboard();
    } catch (error: unknown) {
      this.analysisError = this.describeError(error);
    } finally {
      this.isAnalyzing = false;
    }
  }

  onFileSelected(event: Event): void {
    const input = event.target;
    this.selectedFile = input instanceof HTMLInputElement ? (input.files?.item(0) ?? null) : null;
  }

  async proposePaperOrder(): Promise<void> {
    this.actionError = '';
    this.notice = '';
    if (this.market !== 'pse' || !this.selectedFile || !this.signal) {
      this.actionError = 'Paper order proposals require a PSE CSV analysis.';
      return;
    }
    if (this.signal.action !== 'BUY') {
      this.actionError = 'Only a confirmed BUY signal can be proposed.';
      return;
    }
    if (!Number.isFinite(this.quantity) || this.quantity <= 0) {
      this.actionError = 'Share quantity must be greater than zero.';
      return;
    }
    try {
      const proposal = await firstValueFrom(
        this.api.proposeCsvPaperOrder(
          this.symbol.trim().toUpperCase(),
          this.strategy,
          this.quantity,
          this.selectedFile,
        ),
      );
      this.notice = proposal.duplicate_signal
        ? `Existing paper proposal #${proposal.id} reused; it was not duplicated.`
        : `Paper proposal #${proposal.id} created and is awaiting your approval.`;
      await this.refreshDashboard();
    } catch (error: unknown) {
      this.actionError = this.describeError(error);
    }
  }

  async transitionOrder(order: PaperOrder, action: PaperAction): Promise<void> {
    this.actionError = '';
    try {
      await firstValueFrom(this.api.transitionPaperOrder(order.id, action));
      const completedAction: Record<PaperAction, string> = {
        approve: 'approved',
        reject: 'rejected',
        cancel: 'cancelled',
      };
      this.notice = `Paper order #${order.id} ${completedAction[action]}.`;
      await this.refreshDashboard();
    } catch (error: unknown) {
      this.actionError = this.describeError(error);
    }
  }

  async closeOrder(order: PaperOrder): Promise<void> {
    this.actionError = '';
    const exitPrice = this.closePrices[order.id];
    if (!Number.isFinite(exitPrice) || exitPrice <= 0) {
      this.actionError = 'Enter a positive, finite manual exit price.';
      return;
    }
    try {
      await firstValueFrom(this.api.closePaperOrder(order.id, exitPrice));
      this.notice = `Paper order #${order.id} closed at your manually entered price.`;
      await this.refreshDashboard();
    } catch (error: unknown) {
      this.actionError = this.describeError(error);
    }
  }

  get chartPoints(): string {
    const closes = (this.yahooHistory?.bars ?? []).slice(-90).map((bar) => bar.close);
    if (closes.length < 2) {
      return '';
    }
    const minimum = Math.min(...closes);
    const maximum = Math.max(...closes);
    const range = maximum - minimum || 1;
    return closes
      .map((close, index) => {
        const x = (index / (closes.length - 1)) * 100;
        const y = 52 - ((close - minimum) / range) * 44;
        return `${x},${y}`;
      })
      .join(' ');
  }

  get firstBarDate(): string {
    return this.yahooHistory?.bars[0]?.date ?? '—';
  }

  get lastBarDate(): string {
    const bars = this.yahooHistory?.bars;
    return bars?.[bars.length - 1]?.date ?? '—';
  }

  money(
    value: number | null | undefined,
    currency = this.account?.currency ?? this.currency,
  ): string {
    if (value === null || value === undefined || !Number.isFinite(value)) {
      return '—';
    }
    if (!this.currencies.includes(currency) && currency !== 'PHP') {
      return `${value.toFixed(2)} ${currency}`;
    }
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
      maximumFractionDigits: 2,
    }).format(value);
  }

  percent(value: number | null | undefined): string {
    return value === null || value === undefined || !Number.isFinite(value)
      ? '—'
      : `${value.toFixed(2)}%`;
  }

  readableStrategy(strategy: string): string {
    return strategy.replaceAll('_', ' ');
  }

  rewardRisk(value: number | null): string {
    return value === null ? '—' : `${value.toFixed(1)} : 1`;
  }

  readableDate(value: string | null): string {
    if (!value) {
      return '—';
    }
    const timestamp = new Date(value);
    return Number.isNaN(timestamp.getTime()) ? value : timestamp.toLocaleString();
  }

  private describeError(error: unknown): string {
    if (error instanceof HttpErrorResponse) {
      if (error.status === 0) {
        return 'Cannot reach the API. Start it with `uvicorn app.api:app --reload`, then try again.';
      }
      const payload = error.error as { detail?: unknown } | null;
      if (payload && typeof payload.detail === 'string') {
        return payload.detail;
      }
      return `The API request failed (${error.status} ${error.statusText}).`;
    }
    return error instanceof Error ? error.message : 'An unexpected error occurred.';
  }
}
