import { describe, expect, it } from 'vitest'
import type { Dataset, Instrument, MonthSpan, Strategy } from '@/shared/api/client'
import {
  addDays,
  anchorOptions,
  confirmOptions,
  coverageOf,
  datasetsFor,
  defaultRange,
  initialForm,
  insideOneSpan,
  localDate,
  MONTHLY,
  monthlyRanges,
  monthsPresent,
  planMonths,
  rangeUtcMs,
  rangeWarnings,
  toRequest,
  validate,
  withAnchor,
  withSource,
  withStrategy,
  withSymbol,
} from './formModel'

const dataset = (overrides: Partial<Dataset>): Dataset => ({
  id: 'd',
  label: 'd',
  symbol: 'EURUSD',
  provider: 'Exness',
  quote_group: '',
  synthetic: false,
  permission_status: 'UNVERIFIED',
  // 2026-09-01 00:00 UTC → 08:00 Taipei; 2026-11-30 23:59 UTC → 2026-12-01 07:59 Taipei.
  first_tick_utc_ms: Date.UTC(2026, 8, 1, 0, 0),
  last_tick_utc_ms: Date.UTC(2026, 10, 30, 23, 59),
  bar_calendar: 'c',
  tick_count: 1,
  unexpected_gap_count: 0,
  gaps: [],
  content_hash: 'h',
  notes: [],
  ...overrides,
})

const instrument = (symbol: string, defaultSlPips: string, spans: MonthSpan[], category: Instrument['category'] = 'FOREX'): Instrument => ({
  symbol,
  spec_version: 'public-v1',
  verified: false,
  contract_size: '1',
  pip_size: '0.1',
  tick_size: '0.01',
  price_digits: 2,
  volume_min: '0.01',
  volume_step: '0.01',
  volume_max: '200',
  quote_currency: 'USD',
  category,
  name: symbol,
  default_sl_pips: defaultSlPips,
  data_spans: spans,
})
const EURUSD = instrument('EURUSD', '30', [{ first: '2015-09', last: '2026-11' }])
const XAUUSD = instrument('XAUUSD', '500', [{ first: '2015-09', last: '2026-11' }], 'METAL')
const SOL_SPANS = [
  { first: '2021-10', last: '2024-07' },
  { first: '2025-10', last: '2026-11' },
]
const SOLUSD = instrument('SOLUSD', '2000', SOL_SPANS, 'CRYPTO')
const ETHUSD = instrument('ETHUSD', '200', [{ first: '2019-08', last: '2026-11' }], 'CRYPTO')

const eur = dataset({ id: 'eur' })
const gold = dataset({ id: 'gold', symbol: 'XAUUSD' })
const fake = dataset({ id: 'fake', synthetic: true })
const strategies: Strategy[] = [
  {
    id: 's',
    version: '0.1.0',
    display_name: 'S',
    status: 'PROVISIONAL',
    summary: '',
    rules_ref: '',
    original_text: [],
    rules: [],
    parameters: [],
    engine_ready: true,
    timeframe_count: 2,
    options: [],
    warmup_bars: 100,
    gives_signals: true,
  },
]
/** A strategy on one timeframe with one option. */
const single: Strategy = {
  ...strategies[0]!,
  id: 'one',
  display_name: 'One',
  timeframe_count: 1,
  options: [
    {
      name: 'size',
      label: '波段大小',
      choices: [
        { value: '1', label: '小' },
        { value: '2', label: '中' },
      ],
      default: '2',
      note: '',
    },
  ],
  warmup_bars: 500,
  gives_signals: false,
}

describe('dates', () => {
  it('converts instants to Taipei calendar dates', () => {
    expect(localDate(Date.UTC(2026, 10, 30, 15, 59))).toBe('2026-11-30')
    expect(localDate(Date.UTC(2026, 10, 30, 16, 0))).toBe('2026-12-01')
    expect(coverageOf(eur)).toEqual({ first: '2026-09-01', last: '2026-12-01' })
  })

  it('adds days across month and year ends', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28')
  })

  it('defaults to the latest two weeks, clamped to coverage', () => {
    expect(defaultRange({ first: '2026-09-01', last: '2026-12-01' })).toEqual({
      startDate: '2026-11-18',
      endDate: '2026-12-01',
    })
    expect(defaultRange({ first: '2026-11-28', last: '2026-12-01' })).toEqual({
      startDate: '2026-11-28',
      endDate: '2026-12-01',
    })
  })
})

describe('dataset choice', () => {
  it('prefers real data and falls back to synthetic only when nothing else exists', () => {
    expect(datasetsFor([fake, eur, gold], 'EURUSD').map((d) => d.id)).toEqual(['eur'])
    expect(datasetsFor([fake, gold], 'EURUSD').map((d) => d.id)).toEqual(['fake'])
    expect(datasetsFor([gold], 'EURUSD')).toEqual([])
  })
})

describe('form', () => {
  const form = initialForm([eur, gold], strategies, EURUSD)

  it('starts with the documented defaults', () => {
    expect(form).toMatchObject({
      mode: 'MANUAL',
      symbol: 'EURUSD',
      datasetId: 'eur',
      anchor: '1H',
      confirm: '30m',
      initialBalance: '10000',
      riskPct: '3',
      leverage: '100',
      slMode: 'FIXED_PIPS',
      slPips: '30',
      tpRr: '2',
      strategyKey: 's@0.1.0',
    })
    expect(validate(form, eur)).toEqual({})
  })

  it('switching symbol switches dataset and default stop distance', () => {
    expect(withSymbol(form, [eur, gold], XAUUSD)).toMatchObject({ datasetId: 'gold', slPips: '500' })
  })

  it('keeps the confirmation timeframe below the anchor', () => {
    expect(confirmOptions('1H')).toEqual(['1m', '5m', '15m', '30m'])
    expect(confirmOptions('1m')).toEqual([])
    expect(withAnchor(form, '4H').confirm).toBe('30m') // still valid, unchanged
    expect(withAnchor(form, '15m').confirm).toBe('5m') // moved to the largest valid one
    expect(validate({ ...form, anchor: '15m' }, eur).confirm).toBeDefined()
  })

  it('reports each invalid field', () => {
    const errors = validate(
      {
        ...form,
        startDate: '2026-08-31',
        endDate: '2026-12-02',
        initialBalance: '0',
        riskPct: '101',
        leverage: '1.5',
        slPips: '-1',
        tpRr: 'abc',
      },
      eur,
    )
    expect(Object.keys(errors).sort()).toEqual(
      ['endDate', 'initialBalance', 'leverage', 'riskPct', 'slPips', 'startDate', 'tpRr'].sort(),
    )
    expect(validate({ ...form, startDate: '2026-11-20', endDate: '2026-11-19' }, eur).endDate).toBe(
      '迄日不能早於起日。',
    )
    expect(validate(form, undefined).datasetId).toBeDefined()
  })

  it('builds the API request, sending only the stop setting that applies', () => {
    expect(toRequest({ ...form, name: '  試跑  ' })).toEqual({
      mode: 'MANUAL',
      symbol: 'EURUSD',
      dataset_id: 'eur',
      start_date: form.startDate,
      end_date: form.endDate,
      strategy_id: 's',
      strategy_version: '0.1.0',
      anchor_timeframe: '1H',
      confirm_timeframe: '30m',
      account: { initial_balance: '10000', risk_pct: '3', leverage: 100 },
      execution: { sl_mode: 'FIXED_PIPS', sl_pips: '30', sl_buffer_pips: '0', tp_rr: '2' },
      name: '試跑',
    })
    const structure = toRequest({ ...form, slMode: 'STRUCTURE', slBufferPips: '2' })
    expect(structure.execution).toEqual({ sl_mode: 'STRUCTURE', sl_pips: null, sl_buffer_pips: '2', tp_rr: '2' })
    expect(structure).not.toHaveProperty('name')
  })
})

describe('range', () => {
  const form = initialForm([eur, gold], strategies, EURUSD)

  it('maps Taipei dates to a half-open UTC range', () => {
    expect(rangeUtcMs('2026-11-18', '2026-11-18')).toEqual({
      start: Date.UTC(2026, 10, 17, 16),
      endExclusive: Date.UTC(2026, 10, 18, 16),
    })
  })

  it('warns when history before the start is probably too short for warm-up', () => {
    // Default: 1H anchor, ~11 weeks of history before the start.
    expect(rangeWarnings(form, eur)).toEqual([])
    const early = { ...form, startDate: '2026-09-02', endDate: '2026-09-10' }
    expect(rangeWarnings(early, eur).map((w) => w.code)).toEqual(['WARMUP_MAY_BE_SHORT'])
    // A weekly anchor needs about two years of history; three months is not enough.
    expect(rangeWarnings({ ...form, anchor: '1W' }, eur).map((w) => w.code)).toEqual(['WARMUP_MAY_BE_SHORT'])
  })

  it('warns about unexpected gaps inside the period only', () => {
    const gap = (day: number, kind: 'unexpected' | 'weekend') => ({
      start_utc_ms: Date.UTC(2026, 10, day, 3),
      end_utc_ms: Date.UTC(2026, 10, day, 5),
      minutes: 120,
      kind,
    })
    const gappy = { ...eur, gaps: [gap(20, 'unexpected'), gap(21, 'weekend'), gap(2, 'unexpected')] }
    const warnings = rangeWarnings(form, gappy)
    expect(warnings.map((w) => w.code)).toEqual(['UNEXPECTED_GAPS'])
    expect(warnings[0]?.message).toContain('1 處')
  })
})

describe('Exness months by date', () => {
  const strategies = [{ id: 'mtf_structure_choch', version: '0.1.0' }] as Strategy[]
  const month = (id: string) => dataset({ id, label: id })
  const spans = EURUSD.data_spans

  it('starts on the last two weeks of last month and sends no dataset id', () => {
    const form = initialForm([], strategies, EURUSD, true)
    expect([form.datasetId, form.startDate, form.endDate]).toEqual([MONTHLY, '2026-11-17', '2026-11-30'])
    expect(validate(form, undefined, spans)).toEqual({})
    expect('dataset_id' in toRequest(form)).toBe(false)
  })

  it('refuses the current month and dates before the archive', () => {
    const form = initialForm([], strategies, EURUSD, true)
    expect(validate({ ...form, endDate: '2026-12-01' }, undefined, spans).endDate).toContain('2026-11-30')
    expect(validate({ ...form, startDate: '2015-08-30' }, undefined, spans).startDate).toContain('2015-09-02')
    expect(validate(form, undefined, []).startDate).toContain('沒有可以下載')
  })

  it('plans the warm-up months like the server', () => {
    const form = initialForm([], strategies, EURUSD, true)
    // 1H: about ten days of warm-up before 2026-11-17 stay in November.
    expect(planMonths(form, spans)).toEqual(['2026-11'])
    expect(planMonths({ ...form, startDate: '2026-11-03' }, spans)).toEqual(['2026-10', '2026-11'])
    // 1D wants about five months; 1W is held to six.
    expect(planMonths({ ...form, anchor: '1D', confirm: '4H' }, spans)).toEqual(['2026-06', '2026-07', '2026-08', '2026-09', '2026-10', '2026-11'])
    expect(planMonths({ ...form, anchor: '1W', confirm: '1D' }, spans)[0]).toBe('2026-05')
    // A day ending at Taipei midnight on the 1st ends in the previous UTC month.
    expect(planMonths({ ...form, startDate: '2026-10-25', endDate: '2026-10-31' }, spans)).toEqual(['2026-10'])
  })

  it('offers imported datasets but not the single months behind the monthly source', () => {
    const all = [month('exness-eurusd-202611'), month('exness-eurusd-202609-202611'), month('exness-us500-202611')]
    expect(datasetsFor(all, 'EURUSD').map((d) => d.id)).toEqual(['exness-eurusd-202609-202611'])
    expect(monthsPresent(['2026-10', '2026-11'], all, 'EURUSD')).toEqual(['2026-11'])
    // A symbol with digits in its name is a month part too.
    expect(datasetsFor(all.map((d) => ({ ...d, symbol: 'US500' })), 'US500').map((d) => d.id)).toEqual([
      'exness-eurusd-202609-202611',
    ])
  })
})

describe('a symbol whose data has a hole', () => {
  const strategies = [{ id: 'mtf_structure_choch', version: '0.1.0' }] as Strategy[]
  const form = initialForm([], strategies, SOLUSD, true)

  it('offers each span as its own range of dates', () => {
    expect(monthlyRanges(SOL_SPANS)).toEqual([
      { first: '2021-10-02', last: '2024-07-31' },
      { first: '2025-10-02', last: '2026-11-30' },
    ])
    expect([form.startDate, form.endDate, form.slPips]).toEqual(['2026-11-17', '2026-11-30', '2000'])
    expect(validate(form, undefined, SOL_SPANS)).toEqual({})
  })

  it('refuses a date in the hole and names the days without data', () => {
    const inHole = validate({ ...form, startDate: '2025-01-10', endDate: '2025-01-20' }, undefined, SOL_SPANS)
    expect(inHole.startDate).toBe('SOLUSD 在 2024-08-01 至 2025-10-01 沒有資料，起日請選在這段期間以外。')
    expect(inHole.endDate).toBe('迄日也在沒有資料的期間。')
    const endOnly = validate({ ...form, startDate: '2024-07-20', endDate: '2025-01-20' }, undefined, SOL_SPANS)
    expect(endOnly.endDate).toContain('迄日請選在這段期間以外')
  })

  it('refuses a period that runs across the hole', () => {
    const across = validate({ ...form, startDate: '2024-07-01', endDate: '2025-10-20' }, undefined, SOL_SPANS)
    expect(across.startDate).toBeUndefined()
    expect(across.endDate).toBe('這段期間跨過 2024-08-01 至 2025-10-01 沒有資料的日子，請把起迄日選在同一側。')
    expect(insideOneSpan(SOL_SPANS, '2024-07-01', '2025-10-20')).toBe(false)
    expect(insideOneSpan(SOL_SPANS, '2024-07-01', '2024-07-31')).toBe(true)
  })

  it('stops the warm-up at the start of the span that holds the period', () => {
    const late = { ...form, startDate: '2025-10-06', endDate: '2025-10-10' }
    expect(planMonths(late, SOL_SPANS)).toEqual(['2025-10'])
    expect(planMonths({ ...late, anchor: '1D', confirm: '4H' }, SOL_SPANS)).toEqual(['2025-10'])
    // A period Exness does not have reads no months at all.
    expect(planMonths({ ...form, startDate: '2025-01-10', endDate: '2025-01-20' }, SOL_SPANS)).toEqual([])
  })

  it('moves the dates when the symbol switched to has no data for them', () => {
    const old = { ...initialForm([], strategies, EURUSD, true), startDate: '2018-03-05', endDate: '2018-03-16' }
    // ETHUSD starts in 2019-08: the dates move to its most recent two weeks.
    expect(withSymbol(old, [], ETHUSD)).toMatchObject({ symbol: 'ETHUSD', startDate: '2026-11-17', endDate: '2026-11-30', slPips: '200' })
    // XAUUSD has that period: the dates stay.
    expect(withSymbol(old, [], XAUUSD)).toMatchObject({ symbol: 'XAUUSD', startDate: '2018-03-05', endDate: '2018-03-16', slPips: '500' })
    const inHole = { ...old, startDate: '2025-02-03', endDate: '2025-02-14' }
    expect(withSymbol(inHole, [], SOLUSD)).toMatchObject({ startDate: '2026-11-17', endDate: '2026-11-30' })
    expect(withSource({ ...inHole, symbol: 'SOLUSD', datasetId: 'x' }, [], MONTHLY, SOL_SPANS)).toMatchObject({ startDate: '2026-11-17' })
  })
})

describe('a strategy on one timeframe', () => {
  const base = initialForm([eur, gold], strategies, EURUSD)
  const form = withStrategy(base, single)

  it('starts its options at their defaults and offers every timeframe', () => {
    expect(form.strategyKey).toBe('one@0.1.0')
    expect(form.strategyParams).toEqual({ size: '2' })
    expect(anchorOptions(single)).toContain('1m')
    expect(anchorOptions(strategies[0])).not.toContain('1m')
  })

  it('needs no second timeframe and sends the one it has for both', () => {
    const oneMinute = { ...form, anchor: '1m' as const }
    expect(validate(oneMinute, eur, [], single)).toEqual({})
    // The same form is refused for a strategy that confirms on a smaller timeframe.
    expect(validate(oneMinute, eur, [], strategies[0]).confirm).toBeDefined()
    expect(toRequest(oneMinute, single)).toMatchObject({
      strategy_id: 'one',
      anchor_timeframe: '1m',
      confirm_timeframe: '1m',
      strategy_params: { size: '2' },
    })
    expect(toRequest({ ...oneMinute, strategyParams: { size: '1' } }, single).strategy_params).toEqual({ size: '1' })
  })

  it('going back to a two-timeframe strategy drops the options and repairs the timeframes', () => {
    const back = withStrategy({ ...form, anchor: '1m' }, strategies[0]!)
    expect(back.strategyParams).toEqual({})
    expect([back.anchor, back.confirm]).toEqual(['1H', '30m'])
    expect(validate(back, eur, [], strategies[0])).toEqual({})
    expect('strategy_params' in toRequest(back, strategies[0])).toBe(false)
  })

  it('plans the months and the warm-up warning with the strategy\'s own warm-up length', () => {
    const monthly = withStrategy(initialForm([], strategies, EURUSD, true), single)
    const spans: MonthSpan[] = [{ first: '2015-09', last: '2026-11' }]
    const later = { ...monthly, startDate: '2026-11-20', endDate: '2026-11-30' }
    // 100 one-hour bars fit in the start month; 500 reach back into the month before.
    expect(planMonths(later, spans)).toEqual(['2026-11'])
    expect(planMonths(later, spans, single.warmup_bars)).toEqual(['2026-10', '2026-11'])
    // A small timeframe still reads the least history the strategy asks for.
    const small = { ...later, anchor: '5m' as const }
    expect(planMonths(small, spans, 500)).toEqual(['2026-11'])
    expect(planMonths(small, spans, 500, 400)).toEqual(['2026-10', '2026-11'])
    expect(rangeWarnings(form, eur, 100)).toEqual([])
    expect(rangeWarnings(form, eur, 100_000).map((w) => w.message)[0]).toContain('100000 根')
  })
})
