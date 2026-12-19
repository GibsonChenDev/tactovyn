/** New-backtest form: defaults, validation and conversion to an API request. No UI here. */
import { TIMEFRAMES, TIMEFRAME_MS, type Timeframe } from '@/features/chart/timeframes'
import type { BacktestSession, Dataset, SessionMode, SessionRequest, StopLossMode, Strategy } from '@/shared/api/client'

import { DISPLAY_TIME_ZONE } from '@/shared/lib/time'

/** Taipei has no daylight saving, so local midnight is a fixed offset from UTC. */
const DISPLAY_UTC_OFFSET_MS = 8 * 3_600_000
/** Closed bars the strategy wants before the start date (spec 03 §3.1). */
export const WARMUP_TARGET_BARS = 100
export const DEFAULT_SL_PIPS: Record<string, string> = { EURUSD: '30', XAUUSD: '500' }
const DEFAULT_RANGE_DAYS = 14

/** `datasetId` value for Exness months fetched by date (the default where downloads work). */
export const MONTHLY = ''
/** Exness' archive starts here for the supported symbols. */
export const FIRST_MONTH = '2015-01'
const MAX_WARMUP_MONTHS = 6

export interface FormState {
  mode: SessionMode
  symbol: string
  /** An imported dataset, or MONTHLY. */
  datasetId: string
  startDate: string
  endDate: string
  strategyKey: string // `${id}@${version}`
  anchor: Timeframe
  confirm: Timeframe
  name: string
  initialBalance: string
  riskPct: string
  leverage: string
  slMode: StopLossMode
  slPips: string
  slBufferPips: string
  tpRr: string
}

export type FormErrors = Partial<Record<keyof FormState, string>>

const dayFormat = new Intl.DateTimeFormat('en-CA', { timeZone: DISPLAY_TIME_ZONE })

/** Calendar date (YYYY-MM-DD) of an instant in the display time zone. */
export function localDate(utcMs: number): string {
  return dayFormat.format(utcMs)
}

export function addDays(date: string, days: number): string {
  const value = new Date(`${date}T00:00:00Z`)
  value.setUTCDate(value.getUTCDate() + days)
  return value.toISOString().slice(0, 10)
}

export interface Coverage {
  first: string
  last: string
}

export function coverageOf(dataset: Dataset): Coverage {
  return { first: localDate(dataset.first_tick_utc_ms), last: localDate(dataset.last_tick_utc_ms) }
}

/** A single Exness month: a building block of the monthly source, not offered on its own. */
export function isMonthPart(dataset: Dataset): boolean {
  return /^exness-[a-z]+-\d{6}$/.test(dataset.id)
}

/** Imported datasets the form offers besides the monthly source. Real market data comes first;
 * synthetic sets are only offered when nothing else exists. */
export function datasetsFor(datasets: Dataset[], symbol: string): Dataset[] {
  const matching = datasets.filter((d) => d.symbol === symbol && !isMonthPart(d))
  const real = matching.filter((d) => !d.synthetic)
  return real.length ? real : matching
}

export function strategyKey(strategy: Pick<Strategy, 'id' | 'version'>): string {
  return `${strategy.id}@${strategy.version}`
}

/** Timeframes that may confirm `anchor`: strictly smaller ones. */
export function confirmOptions(anchor: Timeframe): Timeframe[] {
  return TIMEFRAMES.slice(0, TIMEFRAMES.indexOf(anchor))
}

/** Default period: the most recent two weeks of the dataset, clamped to its coverage. */
export function defaultRange(coverage: Coverage): { startDate: string; endDate: string } {
  const start = addDays(coverage.last, -(DEFAULT_RANGE_DAYS - 1))
  return { startDate: start < coverage.first ? coverage.first : start, endDate: coverage.last }
}

/** The months Exness can serve, as local dates: from the archive's start to the end of last month. */
export function monthlyCoverage(today: Date): Coverage {
  const firstOfMonth = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-01`
  return { first: `${FIRST_MONTH}-02`, last: addDays(firstOfMonth, -1) }
}

/** Where the form starts: Exness months by date when downloads work, otherwise imported data. */
function sourceFor(datasets: Dataset[], symbol: string, monthly: boolean, today: Date) {
  if (monthly) return { datasetId: MONTHLY, ...defaultRange(monthlyCoverage(today)) }
  const dataset = datasetsFor(datasets, symbol)[0]
  return {
    datasetId: dataset?.id ?? MONTHLY,
    ...(dataset ? defaultRange(coverageOf(dataset)) : { startDate: '', endDate: '' }),
  }
}

export function initialForm(
  datasets: Dataset[],
  strategies: Strategy[],
  symbol = 'EURUSD',
  monthly = false,
  today = new Date(),
): FormState {
  const strategy = strategies[0]
  return {
    mode: 'MANUAL',
    symbol,
    ...sourceFor(datasets, symbol, monthly, today),
    strategyKey: strategy ? strategyKey(strategy) : '',
    anchor: '1H',
    confirm: '30m',
    name: '',
    initialBalance: '10000',
    riskPct: '3',
    leverage: '100',
    slMode: 'FIXED_PIPS',
    slPips: DEFAULT_SL_PIPS[symbol] ?? '30',
    slBufferPips: '0',
    tpRr: '2',
  }
}

/** Pre-fill the form from an existing session ("copy settings"). */
export function formFromSession(session: BacktestSession): FormState {
  const config = session.config
  return {
    mode: config.mode,
    symbol: config.symbol,
    datasetId: config.dataset_id.includes('@') ? MONTHLY : config.dataset_id,
    startDate: config.start_date,
    endDate: config.end_date,
    strategyKey: `${config.strategy_id}@${config.strategy_version}`,
    anchor: config.anchor_timeframe as Timeframe,
    confirm: config.confirm_timeframe as Timeframe,
    name: '',
    initialBalance: config.account.initial_balance,
    riskPct: config.account.risk_pct,
    leverage: String(config.account.leverage),
    slMode: config.execution.sl_mode,
    slPips: config.execution.sl_pips ?? DEFAULT_SL_PIPS[config.symbol] ?? '30',
    slBufferPips: config.execution.sl_buffer_pips,
    tpRr: config.execution.tp_rr,
  }
}

/** Switching symbol keeps the monthly source and its dates, or moves to that symbol's dataset. */
export function withSymbol(form: FormState, datasets: Dataset[], symbol: string): FormState {
  const slPips = DEFAULT_SL_PIPS[symbol] ?? form.slPips
  if (form.datasetId === MONTHLY) return { ...form, symbol, slPips }
  const dataset = datasetsFor(datasets, symbol)[0]
  const range = dataset ? defaultRange(coverageOf(dataset)) : { startDate: '', endDate: '' }
  return { ...form, symbol, datasetId: dataset?.id ?? MONTHLY, ...range, slPips }
}

/** Choosing a source: an imported dataset moves the dates inside its coverage. */
export function withSource(form: FormState, datasets: Dataset[], datasetId: string, today = new Date()): FormState {
  if (datasetId === MONTHLY) {
    const coverage = monthlyCoverage(today)
    const inside = form.startDate >= coverage.first && form.endDate <= coverage.last && form.startDate <= form.endDate
    return { ...form, datasetId, ...(inside ? {} : defaultRange(coverage)) }
  }
  const dataset = datasets.find((d) => d.id === datasetId)
  return { ...form, datasetId, ...(dataset ? defaultRange(coverageOf(dataset)) : {}) }
}

/** Choosing an anchor that the current confirmation cannot follow moves the confirmation down. */
export function withAnchor(form: FormState, anchor: Timeframe): FormState {
  const options = confirmOptions(anchor)
  const confirm = options.includes(form.confirm) ? form.confirm : (options.at(-1) ?? form.confirm)
  return { ...form, anchor, confirm }
}

const DECIMAL = /^\d+(\.\d+)?$/

function positive(text: string): boolean {
  return DECIMAL.test(text.trim()) && Number(text) > 0
}

export function validate(form: FormState, dataset: Dataset | undefined, today = new Date()): FormErrors {
  const errors: FormErrors = {}
  if (!dataset && form.datasetId !== MONTHLY) {
    errors.datasetId = '找不到這份行情資料。'
  } else {
    const coverage = dataset ? coverageOf(dataset) : monthlyCoverage(today)
    if (!form.startDate) errors.startDate = '請選擇起日。'
    else if (form.startDate < coverage.first || form.startDate > coverage.last)
      errors.startDate = `起日需在 ${coverage.first} 至 ${coverage.last} 之間。`
    if (!form.endDate) errors.endDate = '請選擇迄日。'
    else if (form.endDate < coverage.first || form.endDate > coverage.last)
      errors.endDate = `迄日需在 ${coverage.first} 至 ${coverage.last} 之間。`
    else if (form.startDate && form.endDate < form.startDate) errors.endDate = '迄日不能早於起日。'
  }
  if (!form.strategyKey) errors.strategyKey = '請選擇策略。'
  if (!confirmOptions(form.anchor).includes(form.confirm)) errors.confirm = '次週期必須小於主週期。'
  if (!positive(form.initialBalance)) errors.initialBalance = '請輸入大於 0 的金額。'
  if (!positive(form.riskPct) || Number(form.riskPct) > 100) errors.riskPct = '請輸入 0 到 100 之間的百分比。'
  if (!/^\d+$/.test(form.leverage.trim()) || Number(form.leverage) < 1 || Number(form.leverage) > 2000)
    errors.leverage = '槓桿需為 1 到 2000 的整數。'
  if (form.slMode === 'FIXED_PIPS' && !positive(form.slPips)) errors.slPips = '請輸入大於 0 的 pips。'
  if (form.slMode === 'STRUCTURE' && !DECIMAL.test(form.slBufferPips.trim()))
    errors.slBufferPips = '請輸入 0 或以上的 pips。'
  if (!positive(form.tpRr) || Number(form.tpRr) > 100) errors.tpRr = '請輸入 0 到 100 之間的 RR。'
  if (form.name.length > 80) errors.name = '名稱最多 80 個字。'
  return errors
}

export function toRequest(form: FormState): SessionRequest {
  const [strategyId = '', strategyVersion = ''] = form.strategyKey.split('@')
  const name = form.name.trim()
  return {
    mode: form.mode,
    symbol: form.symbol,
    ...(form.datasetId === MONTHLY ? {} : { dataset_id: form.datasetId }),
    start_date: form.startDate,
    end_date: form.endDate,
    strategy_id: strategyId,
    strategy_version: strategyVersion,
    anchor_timeframe: form.anchor,
    confirm_timeframe: form.confirm,
    account: {
      initial_balance: form.initialBalance.trim(),
      risk_pct: form.riskPct.trim(),
      leverage: Number(form.leverage),
    },
    execution: {
      sl_mode: form.slMode,
      sl_pips: form.slMode === 'FIXED_PIPS' ? form.slPips.trim() : null,
      sl_buffer_pips: form.slMode === 'STRUCTURE' ? form.slBufferPips.trim() : '0',
      tp_rr: form.tpRr.trim(),
    },
    ...(name ? { name } : {}),
  }
}

/** The half-open UTC range covered by local dates `startDate`..`endDate` inclusive. */
export function rangeUtcMs(startDate: string, endDate: string): { start: number; endExclusive: number } {
  return {
    start: Date.parse(`${startDate}T00:00:00Z`) - DISPLAY_UTC_OFFSET_MS,
    endExclusive: Date.parse(`${addDays(endDate, 1)}T00:00:00Z`) - DISPLAY_UTC_OFFSET_MS,
  }
}

export interface RangeWarning {
  code: 'WARMUP_MAY_BE_SHORT' | 'UNEXPECTED_GAPS'
  message: string
}

/**
 * Things worth knowing before creating the session. They never block it. The warm-up check is
 * an estimate (markets are closed on weekends); the server reports the exact count afterwards.
 */
export function rangeWarnings(form: FormState, dataset: Dataset): RangeWarning[] {
  if (!form.startDate || !form.endDate || form.endDate < form.startDate) return []
  const warnings: RangeWarning[] = []
  const { start, endExclusive } = rangeUtcMs(form.startDate, form.endDate)
  const tradingShare = 5 / 7
  const historyMs = (start - dataset.first_tick_utc_ms) * tradingShare
  if (historyMs / TIMEFRAME_MS[form.anchor] < WARMUP_TARGET_BARS) {
    warnings.push({
      code: 'WARMUP_MAY_BE_SHORT',
      message: `起日之前的歷史可能不足 ${WARMUP_TARGET_BARS} 根 ${form.anchor} K 線，策略會較晚才開始判斷。把起日往後移可以避免。`,
    })
  }
  const gaps = dataset.gaps.filter(
    (gap) => gap.kind === 'unexpected' && gap.start_utc_ms < endExclusive && gap.end_utc_ms > start,
  )
  if (gaps.length) {
    warnings.push({
      code: 'UNEXPECTED_GAPS',
      message: `這段期間的資料有 ${gaps.length} 處非預期的報價中斷，中斷期間不會有 K 線與成交。`,
    })
  }
  return warnings
}

const utcMonth = (utcMs: number): string => new Date(utcMs).toISOString().slice(0, 7)

function shiftMonth(month: string, delta: number): string {
  const [year = 0, index = 1] = month.split('-').map(Number)
  return new Date(Date.UTC(year, index - 1 + delta, 1)).toISOString().slice(0, 7)
}

/**
 * The UTC months a backtest on Exness months reads: its warm-up, then its period. The same rule
 * as the server's `plan_months`; the server's answer is the one that counts.
 */
export function planMonths(form: FormState): string[] {
  if (!form.startDate || !form.endDate || form.endDate < form.startDate) return []
  const { start, endExclusive } = rangeUtcMs(form.startDate, form.endDate)
  const anchor = TIMEFRAME_MS[form.anchor]
  const span = (form.anchor === '1W' ? WARMUP_TARGET_BARS * anchor : (WARMUP_TARGET_BARS * anchor * 7) / 5) + 4 * 86_400_000
  const startMonth = utcMonth(start)
  const candidates = [utcMonth(start - span), shiftMonth(startMonth, -MAX_WARMUP_MONTHS), FIRST_MONTH].sort()
  let month = candidates[2]!
  if (month > startMonth) month = startMonth
  const last = utcMonth(endExclusive - 1)
  const months: string[] = []
  while (month <= last) {
    months.push(month)
    month = shiftMonth(month, 1)
  }
  return months
}

/** Which of the months are already on this computer. */
export function monthsPresent(months: string[], datasets: Dataset[], symbol: string): string[] {
  const ids = new Set(datasets.map((d) => d.id))
  return months.filter((m) => ids.has(`exness-${symbol.toLowerCase()}-${m.replace('-', '')}`))
}
