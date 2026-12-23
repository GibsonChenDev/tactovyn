/** New-backtest form: defaults, validation and conversion to an API request. No UI here. */
import { TIMEFRAMES, TIMEFRAME_MS, type Timeframe } from '@/features/chart/timeframes'
import type {
  BacktestSession,
  Dataset,
  Instrument,
  MonthSpan,
  SessionMode,
  SessionRequest,
  StopLossMode,
  Strategy,
} from '@/shared/api/client'
import { shiftMonth } from '@/shared/lib/instruments'

import { DISPLAY_TIME_ZONE } from '@/shared/lib/time'

/** Taipei has no daylight saving, so local midnight is a fixed offset from UTC. */
const DISPLAY_UTC_OFFSET_MS = 8 * 3_600_000
/** Closed bars a strategy wants before the start date unless it says otherwise (spec 03 §3.1). */
export const WARMUP_TARGET_BARS = 100
/** Used only when the instrument list has no entry for a symbol. */
const FALLBACK_SL_PIPS = '30'
const DEFAULT_RANGE_DAYS = 14

/** `datasetId` value for Exness months fetched by date (the default where downloads work). */
export const MONTHLY = ''
const MAX_WARMUP_MONTHS = 6

export interface FormState {
  mode: SessionMode
  symbol: string
  /** An imported dataset, or MONTHLY. */
  datasetId: string
  startDate: string
  endDate: string
  strategyKey: string // `${id}@${version}`
  /** The chosen strategy's own options, by name. */
  strategyParams: Record<string, string>
  /** The strategy's timeframe; the only one for a one-timeframe strategy. */
  anchor: Timeframe
  /** Used by two-timeframe strategies only. */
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
  return /^exness-[a-z0-9]+-\d{6}$/.test(dataset.id)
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

export function strategyOf(strategies: Strategy[], key: string): Strategy | undefined {
  return strategies.find((strategy) => strategyKey(strategy) === key)
}

/** Whether the strategy reads one timeframe only (no confirmation timeframe to choose). */
export function singleTimeframe(strategy: Pick<Strategy, 'timeframe_count'> | undefined): boolean {
  return strategy?.timeframe_count === 1
}

/** Timeframes a strategy can run on. With a confirmation timeframe the smallest is left for it. */
export function anchorOptions(strategy: Pick<Strategy, 'timeframe_count'> | undefined): Timeframe[] {
  return singleTimeframe(strategy) ? [...TIMEFRAMES] : TIMEFRAMES.slice(1)
}

function defaultParams(strategy: Pick<Strategy, 'options'> | undefined): Record<string, string> {
  return Object.fromEntries((strategy?.options ?? []).map((option) => [option.name, option.default]))
}

/** Choosing a strategy: its options start at their defaults and the timeframes fit it. */
export function withStrategy(form: FormState, strategy: Strategy): FormState {
  const next = { ...form, strategyKey: strategyKey(strategy), strategyParams: defaultParams(strategy) }
  if (singleTimeframe(strategy)) return next
  return withAnchor(next, anchorOptions(strategy).includes(form.anchor) ? form.anchor : '1H')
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

/**
 * The months Exness has for a symbol, as local dates that can be chosen: one range per span.
 * A span starts on the 2nd because local midnight of the 1st still lies in the month before
 * (the display zone is ahead of UTC), and ends on the last day of its last month.
 */
export function monthlyRanges(spans: MonthSpan[]): Coverage[] {
  return spans.map((span) => ({
    first: `${span.first}-02`,
    last: addDays(`${shiftMonth(span.last, 1)}-01`, -1),
  }))
}

/** From the first date that can be chosen to the last, holes included; null without data. */
export function monthlyCoverage(spans: MonthSpan[]): Coverage | null {
  const ranges = monthlyRanges(spans)
  const first = ranges[0]
  const last = ranges.at(-1)
  return first && last ? { first: first.first, last: last.last } : null
}

function rangeOf(ranges: Coverage[], date: string): Coverage | undefined {
  return ranges.find((range) => range.first <= date && date <= range.last)
}

/** Whether a period lies inside one span, so every month it reads can be downloaded. */
export function insideOneSpan(spans: MonthSpan[], startDate: string, endDate: string): boolean {
  const range = rangeOf(monthlyRanges(spans), startDate)
  return Boolean(range && startDate <= endDate && endDate <= range.last)
}

/** The most recent two weeks Exness has for the symbol. */
function latestRange(spans: MonthSpan[]): { startDate: string; endDate: string } {
  const last = monthlyRanges(spans).at(-1)
  return last ? defaultRange(last) : { startDate: '', endDate: '' }
}

/** Where the form starts: Exness months by date when downloads work, otherwise imported data. */
function sourceFor(datasets: Dataset[], instrument: Instrument, monthly: boolean) {
  if (monthly) return { datasetId: MONTHLY, ...latestRange(instrument.data_spans) }
  const dataset = datasetsFor(datasets, instrument.symbol)[0]
  return {
    datasetId: dataset?.id ?? MONTHLY,
    ...(dataset ? defaultRange(coverageOf(dataset)) : { startDate: '', endDate: '' }),
  }
}

export function initialForm(
  datasets: Dataset[],
  strategies: Strategy[],
  instrument: Instrument,
  monthly = false,
): FormState {
  const strategy = strategies[0]
  return {
    mode: 'MANUAL',
    symbol: instrument.symbol,
    ...sourceFor(datasets, instrument, monthly),
    strategyKey: strategy ? strategyKey(strategy) : '',
    strategyParams: defaultParams(strategy),
    anchor: '1H',
    confirm: '30m',
    name: '',
    initialBalance: '10000',
    riskPct: '3',
    leverage: '100',
    slMode: 'FIXED_PIPS',
    slPips: instrument.default_sl_pips,
    slBufferPips: '0',
    tpRr: '2',
  }
}

/** Pre-fill the form from an existing session ("copy settings"). */
export function formFromSession(session: BacktestSession, instruments: Instrument[] = []): FormState {
  const config = session.config
  const instrument = instruments.find((i) => i.symbol === config.symbol)
  return {
    mode: config.mode,
    symbol: config.symbol,
    datasetId: config.dataset_id.includes('@') ? MONTHLY : config.dataset_id,
    startDate: config.start_date,
    endDate: config.end_date,
    strategyKey: `${config.strategy_id}@${config.strategy_version}`,
    strategyParams: { ...(config.strategy_params ?? {}) },
    anchor: config.anchor_timeframe as Timeframe,
    confirm: config.confirm_timeframe as Timeframe,
    name: '',
    initialBalance: config.account.initial_balance,
    riskPct: config.account.risk_pct,
    leverage: String(config.account.leverage),
    slMode: config.execution.sl_mode,
    slPips: config.execution.sl_pips ?? instrument?.default_sl_pips ?? FALLBACK_SL_PIPS,
    slBufferPips: config.execution.sl_buffer_pips,
    tpRr: config.execution.tp_rr,
  }
}

/**
 * Switching symbol takes that symbol's default stop. On the monthly source the dates stay when
 * the new symbol has data for them and move to its most recent two weeks when it does not;
 * otherwise the form moves to that symbol's imported dataset.
 */
export function withSymbol(form: FormState, datasets: Dataset[], instrument: Instrument): FormState {
  const next = { ...form, symbol: instrument.symbol, slPips: instrument.default_sl_pips }
  if (form.datasetId === MONTHLY) {
    const keep = insideOneSpan(instrument.data_spans, form.startDate, form.endDate)
    return keep ? next : { ...next, ...latestRange(instrument.data_spans) }
  }
  const dataset = datasetsFor(datasets, instrument.symbol)[0]
  const range = dataset ? defaultRange(coverageOf(dataset)) : { startDate: '', endDate: '' }
  return { ...next, datasetId: dataset?.id ?? MONTHLY, ...range }
}

/** Choosing a source: the dates move inside what that source has. */
export function withSource(form: FormState, datasets: Dataset[], datasetId: string, spans: MonthSpan[]): FormState {
  if (datasetId === MONTHLY) {
    const keep = insideOneSpan(spans, form.startDate, form.endDate)
    return { ...form, datasetId, ...(keep ? {} : latestRange(spans)) }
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

/** What is wrong with one date of a period on Exness months, in the user's words. */
function monthlyDateError(label: string, date: string, symbol: string, ranges: Coverage[]): string | undefined {
  const first = ranges[0]
  const last = ranges.at(-1)
  if (!first || !last) return `${symbol} 沒有可以下載的 Exness 資料。`
  if (date < first.first || date > last.last) return `${label}需在 ${first.first} 至 ${last.last} 之間。`
  if (rangeOf(ranges, date)) return undefined
  const after = ranges.findIndex((range) => range.first > date)
  const before = ranges[after - 1]!
  return `${symbol} 在 ${addDays(before.last, 1)} 至 ${addDays(ranges[after]!.first, -1)} 沒有資料，${label}請選在這段期間以外。`
}

export function validate(
  form: FormState,
  dataset: Dataset | undefined,
  spans: MonthSpan[] = [],
  strategy?: Strategy,
): FormErrors {
  const errors: FormErrors = {}
  if (!dataset && form.datasetId !== MONTHLY) {
    errors.datasetId = '找不到這份行情資料。'
  } else if (!dataset) {
    const ranges = monthlyRanges(spans)
    const startError = form.startDate ? monthlyDateError('起日', form.startDate, form.symbol, ranges) : '請選擇起日。'
    const endError = form.endDate ? monthlyDateError('迄日', form.endDate, form.symbol, ranges) : '請選擇迄日。'
    if (startError) errors.startDate = startError
    // One explanation is enough when both dates lie in the same hole.
    if (endError) errors.endDate = endError === startError?.replace('起日', '迄日') ? '迄日也在沒有資料的期間。' : endError
    else if (!startError && form.endDate < form.startDate) errors.endDate = '迄日不能早於起日。'
    else if (!startError && rangeOf(ranges, form.startDate) !== rangeOf(ranges, form.endDate)) {
      const hole = { first: addDays(rangeOf(ranges, form.startDate)!.last, 1), last: addDays(rangeOf(ranges, form.endDate)!.first, -1) }
      errors.endDate = `這段期間跨過 ${hole.first} 至 ${hole.last} 沒有資料的日子，請把起迄日選在同一側。`
    }
  } else {
    const coverage = coverageOf(dataset)
    if (!form.startDate) errors.startDate = '請選擇起日。'
    else if (form.startDate < coverage.first || form.startDate > coverage.last)
      errors.startDate = `起日需在 ${coverage.first} 至 ${coverage.last} 之間。`
    if (!form.endDate) errors.endDate = '請選擇迄日。'
    else if (form.endDate < coverage.first || form.endDate > coverage.last)
      errors.endDate = `迄日需在 ${coverage.first} 至 ${coverage.last} 之間。`
    else if (form.startDate && form.endDate < form.startDate) errors.endDate = '迄日不能早於起日。'
  }
  if (!form.strategyKey) errors.strategyKey = '請選擇策略。'
  if (!singleTimeframe(strategy) && !confirmOptions(form.anchor).includes(form.confirm))
    errors.confirm = '次週期必須小於主週期。'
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

export function toRequest(form: FormState, strategy?: Strategy): SessionRequest {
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
    confirm_timeframe: singleTimeframe(strategy) ? form.anchor : form.confirm,
    ...(Object.keys(form.strategyParams).length ? { strategy_params: form.strategyParams } : {}),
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
export function rangeWarnings(form: FormState, dataset: Dataset, warmupBars = WARMUP_TARGET_BARS): RangeWarning[] {
  if (!form.startDate || !form.endDate || form.endDate < form.startDate) return []
  const warnings: RangeWarning[] = []
  const { start, endExclusive } = rangeUtcMs(form.startDate, form.endDate)
  const tradingShare = 5 / 7
  const historyMs = (start - dataset.first_tick_utc_ms) * tradingShare
  if (historyMs / TIMEFRAME_MS[form.anchor] < warmupBars) {
    warnings.push({
      code: 'WARMUP_MAY_BE_SHORT',
      message: `起日之前的歷史可能不足 ${warmupBars} 根 ${form.anchor} K 線，策略會較晚才開始判斷。把起日往後移可以避免。`,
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

/**
 * The UTC months a backtest on Exness months reads: its warm-up, then its period. The same rule
 * as the server's `plan_months`; the server's answer is the one that counts. `spans` are the
 * months Exness has for the symbol; `warmupBars` is what the chosen strategy reads before the start,
 * and `hoursAtLeast` the least history it asks for on any timeframe.
 */
export function planMonths(form: FormState, spans: MonthSpan[], warmupBars = WARMUP_TARGET_BARS, hoursAtLeast = 0): string[] {
  if (!form.startDate || !form.endDate || form.endDate < form.startDate) return []
  const { start, endExclusive } = rangeUtcMs(form.startDate, form.endDate)
  const anchor = TIMEFRAME_MS[form.anchor]
  const own = form.anchor === '1W' ? warmupBars * anchor : (warmupBars * anchor * 7) / 5
  const span = Math.max(own, (hoursAtLeast * 3_600_000 * 7) / 5) + 4 * 86_400_000
  const startMonth = utcMonth(start)
  // The warm-up stops where the span that holds the start begins: nothing lies before it.
  const firstAvailable = spans.find((s) => s.first <= startMonth && startMonth <= s.last)?.first
  if (!firstAvailable) return []
  const candidates = [utcMonth(start - span), shiftMonth(startMonth, -MAX_WARMUP_MONTHS), firstAvailable].sort()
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

