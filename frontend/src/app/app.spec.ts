import 'zone.js';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { App } from './app';
import { TradingApi } from './trading-api';

describe('App', () => {
  const apiStub = {
    health: () => of({ status: 'ok', paper_trading_only: true, live_orders_enabled: false }),
    config: () =>
      of({
        mode: 'paper',
        live_orders_enabled: false,
        starting_capital: 10000,
        risk_per_trade: 0.01,
        daily_loss_limit: 0.02,
        max_open_positions: 2,
        fee_schedule: 'COL_FINANCIAL',
        generic_fee_rate_assumption: null,
        slippage_rate_assumption: 0.0005,
        yahoo_symbols: ['AAPL'],
        yahoo_full_refresh_period: '2y',
        yahoo_dataframe_cache_limit_mb: 8,
      }),
    yahooStatus: () =>
      of({
        symbols: ['AAPL'],
        incremental_schedule: 'Daily, Monday-Saturday at 06:00 Asia/Manila',
        full_refresh_schedule: 'Weekly, Saturday at 06:30 Asia/Manila',
        full_refresh_period: '2y',
        dataframe_cache_limit_mb: 8,
        dataframe_cache_limit_is_soft: true,
        data: [],
      }),
    paperAccount: () =>
      of({
        mode: 'paper',
        currency: 'PHP',
        starting_capital: 10000,
        available_cash: 10000,
        portfolio_value_at_entry_prices: 10000,
        unallocated_profit_cash: 0,
        realized_pnl: 0,
        daily_realized_pnl_utc: 0,
        daily_loss_limit_reached: false,
        pending_approvals: 0,
        open_positions: [],
      }),
    paperOrders: () => of([]),
    backtestHistory: () => of([]),
  };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [{ provide: TradingApi, useValue: apiStub }],
    }).compileComponents();
  });

  it('creates the dashboard with live trading disabled', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();

    expect(fixture.componentInstance).toBeTruthy();
    expect(fixture.nativeElement.textContent).toContain('Paper only');
  });

  it('renders the research workspace heading', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('h1')?.textContent).toContain(
      'Make decisions with a process',
    );
  });
});
