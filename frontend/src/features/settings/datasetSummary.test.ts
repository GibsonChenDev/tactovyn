import { describe, expect, it } from 'vitest'
import type { Dataset } from '@/shared/api/client'
import { summarizeDatasets } from './datasetSummary'

const DAY = 24 * 60 * 60 * 1000
const at = (day: number) => Date.UTC(2026, 0, 1) + day * DAY

function dataset(overrides: Partial<Dataset>): Dataset {
  return {
    id: 'x',
    label: 'x',
    symbol: 'EURUSD',
    provider: 'Exness',
    quote_group: 'g',
    synthetic: false,
    permission_status: 'ok',
    first_tick_utc_ms: at(0),
    last_tick_utc_ms: at(30),
    bar_calendar: 'c',
    tick_count: 100,
    unexpected_gap_count: 0,
    gaps: [],
    content_hash: 'h',
    notes: [],
    ...overrides,
  }
}

describe('summarizeDatasets', () => {
  it('shows consecutive months of one instrument as a single line and a single period', () => {
    const months = [
      dataset({ id: 'mar', first_tick_utc_ms: at(61), last_tick_utc_ms: at(89.9), tick_count: 30, unexpected_gap_count: 1 }),
      dataset({ id: 'jan', first_tick_utc_ms: at(1), last_tick_utc_ms: at(29.9), tick_count: 10 }),
      // The month boundary falls on a weekend: two days without quotes are not a hole.
      dataset({ id: 'feb', first_tick_utc_ms: at(32), last_tick_utc_ms: at(58.9), tick_count: 20, unexpected_gap_count: 2 }),
    ]
    expect(summarizeDatasets(months)).toEqual([
      {
        key: 'EURUSD|Exness',
        symbol: 'EURUSD',
        provider: 'Exness',
        synthetic: false,
        ranges: [{ firstUtcMs: at(1), lastUtcMs: at(89.9) }],
        parts: 3,
        tickCount: 60,
        unexpectedGaps: 3,
      },
    ])
  })

  it('keeps a missing month visible as two periods', () => {
    const [summary] = summarizeDatasets([
      dataset({ first_tick_utc_ms: at(1), last_tick_utc_ms: at(29.9) }),
      dataset({ first_tick_utc_ms: at(61), last_tick_utc_ms: at(89.9) }),
    ])
    expect(summary?.ranges).toEqual([
      { firstUtcMs: at(1), lastUtcMs: at(29.9) },
      { firstUtcMs: at(61), lastUtcMs: at(89.9) },
    ])
  })

  it('never mixes instruments, or generated data with real quotes', () => {
    const rows = summarizeDatasets([
      dataset({ symbol: 'XAUUSD' }),
      dataset({ synthetic: true, provider: 'SYNTHETIC' }),
      dataset({}),
    ])
    expect(rows.map((r) => [r.symbol, r.synthetic, r.parts])).toEqual([
      ['EURUSD', false, 1],
      ['EURUSD', true, 1],
      ['XAUUSD', false, 1],
    ])
  })

  it('counts an older multi-month download that overlaps a month only once in the period', () => {
    const [summary] = summarizeDatasets([
      dataset({ first_tick_utc_ms: at(1), last_tick_utc_ms: at(89.9) }),
      dataset({ first_tick_utc_ms: at(32), last_tick_utc_ms: at(58.9) }),
    ])
    expect(summary?.ranges).toEqual([{ firstUtcMs: at(1), lastUtcMs: at(89.9) }])
  })
})
