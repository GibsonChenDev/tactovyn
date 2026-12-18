/** Pure view logic of the report: wording, sorting, filtering and the drawdown series. */
import type { CurvePoint, Performance, ReportTrade, RrParams } from '@/shared/api/client'

/** `5400000` → `1 小時 30 分`; under a minute is shown in seconds. */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—'
  const seconds = Math.round(ms / 1000)
  if (seconds < 60) return `${seconds} 秒`
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes} 分`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return minutes % 60 ? `${hours} 小時 ${minutes % 60} 分` : `${hours} 小時`
  const days = Math.floor(hours / 24)
  return hours % 24 ? `${days} 天 ${hours % 24} 小時` : `${days} 天`
}

/** A figure with no sample is N/A, never zero. */
export function orNA(value: string | null | undefined, suffix = ''): string {
  return value === null || value === undefined ? 'N/A' : `${value}${suffix}`
}

export function profitFactorText(p: Pick<Performance, 'profit_factor' | 'profit_factor_na'>): string {
  if (p.profit_factor !== null) return p.profit_factor
  return p.profit_factor_na === 'NO_LOSSES' ? 'N/A（沒有虧損交易）' : 'N/A'
}

export interface DrawdownPoint {
  t: number
  /** Drop of equity from its running peak, as a negative percentage of that peak. */
  pct: number
}

/** Underwater curve of the drawn equity series. The formal maximum comes from the engine,
 *  which sees every tick; this series only shows where the drops were. */
export function drawdownSeries(curve: CurvePoint[]): DrawdownPoint[] {
  let peak = -Infinity
  return curve.map((point) => {
    const equity = Number(point.equity)
    peak = Math.max(peak, equity)
    return { t: point.t, pct: peak > 0 ? -((peak - equity) / peak) * 100 : 0 }
  })
}

export interface TradeFilters {
  side: '' | 'BUY' | 'SELL'
  /** An exit reason, or OPEN for trades that have not completed. */
  exit: '' | 'SL' | 'TP' | 'MANUAL' | 'OPEN'
  result: '' | 'WIN' | 'LOSS'
}

export const NO_TRADE_FILTERS: TradeFilters = { side: '', exit: '', result: '' }

export function filterTrades(trades: ReportTrade[], filters: TradeFilters): ReportTrade[] {
  return trades.filter((trade) => {
    if (filters.side && trade.side !== filters.side) return false
    if (filters.exit === 'OPEN' ? trade.state === 'CLOSED' : filters.exit && trade.exit_reason !== filters.exit) return false
    const pnl = trade.pnl === null ? null : Number(trade.pnl)
    if (filters.result === 'WIN' && !(pnl !== null && pnl > 0)) return false
    if (filters.result === 'LOSS' && !(pnl !== null && pnl < 0)) return false
    return true
  })
}

export type TradeSortKey = 'id' | 'entry_ts_ms' | 'exit_ts_ms' | 'pnl' | 'r_multiple' | 'pips' | 'holding_ms'

export interface Sort<K extends string> {
  key: K
  descending: boolean
}

/** Rows without a value (a trade not yet closed) always go last, whatever the direction. */
export function sortRows<T, K extends keyof T & string>(rows: T[], sort: Sort<K>): T[] {
  const value = (row: T): number | null => {
    const raw = row[sort.key]
    if (raw === null || raw === undefined) return null
    const number = Number(raw)
    return Number.isFinite(number) ? number : null
  }
  return [...rows].sort((a, b) => {
    const x = value(a)
    const y = value(b)
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1
    return sort.descending ? y - x : x - y
  })
}

export function nextSort<K extends string>(current: Sort<K>, key: K): Sort<K> {
  return current.key === key ? { key, descending: !current.descending } : { key, descending: true }
}

export function pageOf<T>(rows: T[], page: number, size: number): T[] {
  return rows.slice(page * size, (page + 1) * size)
}

export function pageCount(total: number, size: number): number {
  return Math.max(1, Math.ceil(total / size))
}

export const DEFAULT_RR: Omit<RrParams, 'cohort'> = { low: '0.5', high: '10', step: '0.5', threshold: '50' }
export const MAX_RR_TARGETS = 100

/** Why the grid cannot be used, in the user's words; null when it is fine. */
export function rrParamsError(params: Omit<RrParams, 'cohort'>): string | null {
  const number = (text: string, decimals: number) =>
    new RegExp(`^\\d+(\\.\\d{1,${decimals}})?$`).test(text.trim()) ? Number(text) : NaN
  const low = number(params.low, 2)
  const high = number(params.high, 2)
  const step = number(params.step, 2)
  const threshold = number(params.threshold, 1)
  if ([low, high, step].some((v) => !Number.isFinite(v) || v <= 0)) return '下界、上界與間距都要是大於 0 的數字，最多兩位小數。'
  if (high < low) return '上界不能小於下界。'
  if (high > 1000) return '上界最多 1000R。'
  if (Math.floor((high - low) / step + 1e-9) + 1 > MAX_RR_TARGETS) return `最多 ${MAX_RR_TARGETS} 個級距，請加大間距或縮小範圍。`
  if (!Number.isFinite(threshold) || threshold <= 0 || threshold > 100) return '目標觸及率要大於 0%、不超過 100%，最多一位小數。'
  return null
}

/** `2.00` → `2R`, `0.50` → `0.5R` */
export function rLabel(value: string | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${Number(value)}R`
}
