import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AdvanceResult, Bar } from '@/shared/api/client'
import { applyAdvance, barFeeds, type BarFeed } from './barFeed'

const bar = (open: number, status = 'COMPLETE'): Bar => ({
  open_utc_ms: open,
  close_utc_ms: open + 60,
  open: '1',
  high: '1',
  low: '1',
  close: '1',
  tick_count: 1,
  status,
})

function result(from: number, to: number, bars: AdvanceResult['bars']): AdvanceResult {
  return {
    session: {} as AdvanceResult['session'],
    from_cursor_utc_ms: from,
    to_cursor_utc_ms: to,
    bars,
    replayed: false,
    trading: {} as AdvanceResult['trading'],
    strategy: {} as AdvanceResult['strategy'],
    structure: {},
  }
}

function feed(overrides: Partial<BarFeed>): BarFeed {
  return { timeframe: '1H', syncedTo: 100, atEdge: true, push: vi.fn(), reload: vi.fn(), follow: vi.fn(), locate: vi.fn(), ...overrides }
}

afterEach(() => barFeeds.clear())

describe('applyAdvance', () => {
  it('pushes closed bars, then the forming bar, when the step continues from the chart', () => {
    const chart = feed({})
    barFeeds.set('anchor', chart)
    const partial = bar(300, 'PARTIAL')
    applyAdvance(result(100, 200, { '1H': { closed: [bar(100), bar(200)], partial } }))
    expect(vi.mocked(chart.push).mock.calls.map(([b]) => b.open_utc_ms)).toEqual([100, 200, 300])
    expect(chart.syncedTo).toBe(200)
    expect(chart.reload).not.toHaveBeenCalled()
  })

  it('reloads a chart that missed an earlier step instead of leaving a gap', () => {
    const chart = feed({ syncedTo: 50 })
    barFeeds.set('anchor', chart)
    applyAdvance(result(100, 200, { '1H': { closed: [bar(100)], partial: null } }))
    expect(chart.push).not.toHaveBeenCalled()
    expect(chart.reload).toHaveBeenCalledOnce()
    expect(chart.syncedTo).toBeNull()
  })

  it('reloads a chart whose timeframe was not part of the step', () => {
    const chart = feed({ timeframe: '4H' })
    barFeeds.set('confirm', chart)
    applyAdvance(result(100, 200, { '1H': { closed: [], partial: null } }))
    expect(chart.reload).toHaveBeenCalledOnce()
  })

  it('leaves alone a chart showing an old stretch: the new bars do not follow what it has', () => {
    const chart = feed({ atEdge: false, syncedTo: null })
    barFeeds.set('anchor', chart)
    applyAdvance(result(100, 200, { '1H': { closed: [bar(100)], partial: null } }))
    expect(chart.push).not.toHaveBeenCalled()
    expect(chart.reload).not.toHaveBeenCalled()
  })

  it('leaves alone a chart that is loading or already at the new position', () => {
    const loading = feed({ syncedTo: null })
    const ahead = feed({ syncedTo: 200 })
    barFeeds.set('anchor', loading)
    barFeeds.set('confirm', ahead)
    applyAdvance(result(100, 200, { '1H': { closed: [bar(100)], partial: null } }))
    for (const chart of [loading, ahead]) {
      expect(chart.push).not.toHaveBeenCalled()
      expect(chart.reload).not.toHaveBeenCalled()
    }
  })
})
