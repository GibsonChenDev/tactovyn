import { describe, expect, it } from 'vitest'
import type { ReportTrade } from '@/shared/api/client'
import {
  DEFAULT_RR,
  drawdownSeries,
  filterTrades,
  formatDuration,
  nextSort,
  NO_TRADE_FILTERS,
  orNA,
  pageCount,
  pageOf,
  profitFactorText,
  rLabel,
  rrParamsError,
  sortRows,
} from './reportView'

const trade = (over: Partial<ReportTrade>): ReportTrade =>
  ({ id: 1, side: 'BUY', state: 'CLOSED', exit_reason: 'TP', pnl: '10.00', r_multiple: '1.00', exit_ts_ms: 1, ...over }) as ReportTrade

describe('formatDuration', () => {
  it('uses the largest two useful units', () => {
    expect(formatDuration(42_000)).toBe('42 秒')
    expect(formatDuration(90_000)).toBe('2 分')
    expect(formatDuration(5_400_000)).toBe('1 小時 30 分')
    expect(formatDuration(7_200_000)).toBe('2 小時')
    expect(formatDuration(129_648_516)).toBe('1 天 12 小時')
    expect(formatDuration(null)).toBe('—')
  })
})

describe('missing figures', () => {
  it('are N/A, never zero', () => {
    expect(orNA(null, '%')).toBe('N/A')
    expect(orNA('28.6', '%')).toBe('28.6%')
    expect(profitFactorText({ profit_factor: null, profit_factor_na: 'NO_LOSSES' })).toBe('N/A（沒有虧損交易）')
    expect(profitFactorText({ profit_factor: null, profit_factor_na: 'NO_TRADES' })).toBe('N/A')
    expect(profitFactorText({ profit_factor: '0.73', profit_factor_na: null })).toBe('0.73')
    expect(rLabel('0.50')).toBe('0.5R')
    expect(rLabel(null)).toBe('—')
  })
})

describe('drawdownSeries', () => {
  it('measures each point from the running peak', () => {
    const curve = [100, 110, 99, 105, 120, 90].map((equity, t) => ({ t, balance: '100', equity: String(equity) }))
    const pct = drawdownSeries(curve).map((p) => Number(p.pct.toFixed(2)))
    expect(pct).toEqual([0, 0, -10, -4.55, 0, -25])
  })
})

describe('filterTrades', () => {
  const trades = [
    trade({ id: 1 }),
    trade({ id: 2, side: 'SELL', exit_reason: 'SL', pnl: '-5.00' }),
    trade({ id: 3, exit_reason: 'MANUAL', pnl: '0.00' }),
    trade({ id: 4, state: 'OPEN_AT_BACKTEST_END', exit_reason: null, pnl: null }),
  ]
  const ids = (filters: Partial<typeof NO_TRADE_FILTERS>) => filterTrades(trades, { ...NO_TRADE_FILTERS, ...filters }).map((t) => t.id)
  it('filters by side, exit and result', () => {
    expect(ids({})).toEqual([1, 2, 3, 4])
    expect(ids({ side: 'SELL' })).toEqual([2])
    expect(ids({ exit: 'SL' })).toEqual([2])
    expect(ids({ exit: 'OPEN' })).toEqual([4])
    expect(ids({ result: 'WIN' })).toEqual([1])
    expect(ids({ result: 'LOSS' })).toEqual([2]) // a flat trade is neither
  })
})

describe('sorting and paging', () => {
  const rows = [trade({ id: 1, pnl: '10.00' }), trade({ id: 2, pnl: null }), trade({ id: 3, pnl: '-5.00' }), trade({ id: 4, pnl: '100.00' })]
  it('sorts numerically and keeps rows without a value last', () => {
    expect(sortRows(rows, { key: 'pnl', descending: true }).map((t) => t.id)).toEqual([4, 1, 3, 2])
    expect(sortRows(rows, { key: 'pnl', descending: false }).map((t) => t.id)).toEqual([3, 1, 4, 2])
  })
  it('toggles direction on the same column and starts descending on a new one', () => {
    expect(nextSort({ key: 'pnl', descending: true }, 'pnl')).toEqual({ key: 'pnl', descending: false })
    expect(nextSort({ key: 'pnl', descending: false }, 'id')).toEqual({ key: 'id', descending: true })
  })
  it('pages', () => {
    expect(pageOf([1, 2, 3, 4, 5], 1, 2)).toEqual([3, 4])
    expect(pageCount(5, 2)).toBe(3)
    expect(pageCount(0, 25)).toBe(1)
  })
})

describe('rrParamsError', () => {
  it('accepts the defaults and explains what is wrong otherwise', () => {
    expect(rrParamsError(DEFAULT_RR)).toBeNull()
    expect(rrParamsError({ ...DEFAULT_RR, low: '0' })).toContain('大於 0')
    expect(rrParamsError({ ...DEFAULT_RR, low: 'abc' })).toContain('大於 0')
    expect(rrParamsError({ ...DEFAULT_RR, low: '3', high: '2' })).toContain('上界')
    expect(rrParamsError({ ...DEFAULT_RR, step: '0.01' })).toContain('最多 100 個級距')
    expect(rrParamsError({ low: '0.1', high: '10', step: '0.1', threshold: '50' })).toBeNull() // exactly 100
    expect(rrParamsError({ ...DEFAULT_RR, threshold: '0' })).toContain('目標觸及率')
    expect(rrParamsError({ ...DEFAULT_RR, threshold: '101' })).toContain('目標觸及率')
  })
})
