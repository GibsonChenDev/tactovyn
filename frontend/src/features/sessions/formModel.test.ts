import { describe, expect, it } from 'vitest'
import type { Dataset, Strategy } from '@/shared/api/client'
import {
  addDays,
  confirmOptions,
  coverageOf,
  datasetsFor,
  defaultRange,
  initialForm,
  localDate,
  MONTHLY,
  monthsPresent,
  planMonths,
  rangeUtcMs,
  rangeWarnings,
  toRequest,
  validate,
  withAnchor,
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
  },
]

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
  const form = initialForm([eur, gold], strategies)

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
    expect(withSymbol(form, [eur, gold], 'XAUUSD')).toMatchObject({ datasetId: 'gold', slPips: '500' })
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
  const form = initialForm([eur, gold], strategies)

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
  const TODAY = new Date(2026, 11, 19)
  const strategies = [{ id: 'mtf_structure_choch', version: '0.1.0' }] as Strategy[]
  const month = (id: string) => dataset({ id, label: id })

  it('starts on the last two weeks of last month and sends no dataset id', () => {
    const form = initialForm([], strategies, 'EURUSD', true, TODAY)
    expect([form.datasetId, form.startDate, form.endDate]).toEqual([MONTHLY, '2026-11-17', '2026-11-30'])
    expect(validate(form, undefined, TODAY)).toEqual({})
    expect('dataset_id' in toRequest(form)).toBe(false)
  })

  it('refuses the current month and dates before the archive', () => {
    const form = initialForm([], strategies, 'EURUSD', true, TODAY)
    expect(validate({ ...form, endDate: '2026-12-01' }, undefined, TODAY).endDate).toContain('2026-11-30')
    expect(validate({ ...form, startDate: '2014-12-30' }, undefined, TODAY).startDate).toContain('2015-01-02')
  })

  it('plans the warm-up months like the server', () => {
    const form = initialForm([], strategies, 'EURUSD', true, TODAY)
    // 1H: about ten days of warm-up before 2026-11-17 stay in November.
    expect(planMonths(form)).toEqual(['2026-11'])
    expect(planMonths({ ...form, startDate: '2026-11-03' })).toEqual(['2026-10', '2026-11'])
    // 1D wants about five months; 1W is held to six.
    expect(planMonths({ ...form, anchor: '1D', confirm: '4H' })).toEqual(['2026-06', '2026-07', '2026-08', '2026-09', '2026-10', '2026-11'])
    expect(planMonths({ ...form, anchor: '1W', confirm: '1D' })[0]).toBe('2026-05')
    // A day ending at Taipei midnight on the 1st ends in the previous UTC month.
    expect(planMonths({ ...form, startDate: '2026-10-25', endDate: '2026-10-31' })).toEqual(['2026-10'])
  })

  it('offers imported datasets but not the single months behind the monthly source', () => {
    const all = [month('exness-eurusd-202611'), month('exness-eurusd-202609-202611')]
    expect(datasetsFor(all, 'EURUSD').map((d) => d.id)).toEqual(['exness-eurusd-202609-202611'])
    expect(monthsPresent(['2026-10', '2026-11'], all, 'EURUSD')).toEqual(['2026-11'])
  })
})
