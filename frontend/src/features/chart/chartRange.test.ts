import { describe, expect, it } from 'vitest'
import { chartRange } from './chartRange'

const M = 60_000
const bars = (count: number, first = 0) => Array.from({ length: count }, (_, at) => ({ timestamp: (first + at) * M }))

describe('the stretch a chart needs structure for', () => {
  it('is what is on screen and one screen to each side', () => {
    expect(chartRange(bars(1000), { from: 400, to: 600 }, true, '1m', null)).toEqual({ timeframe: '1m', from: 200 * M, to: 799 * M })
  })

  it('has no end at the replay position, so new bars are inside it', () => {
    const range = chartRange(bars(1000), { from: 800, to: 1000 }, true, '1m', null)
    expect(range).toEqual({ timeframe: '1m', from: 600 * M, to: null })
    // A chart showing an old stretch has an end: what comes after is not loaded yet.
    expect(chartRange(bars(1000), { from: 800, to: 1000 }, false, '1m', range)?.to).toBe(1199 * M)
  })

  it('reaches before the first bar loaded, where older ones are about to be', () => {
    expect(chartRange(bars(800, 5000), { from: 0, to: 150 }, true, '1m', null)?.from).toBe(4850 * M)
  })

  it('stays the same while the view is inside it, and moves when the view leaves it', () => {
    const range = chartRange(bars(1000), { from: 400, to: 600 }, true, '1m', null)
    expect(chartRange(bars(1000), { from: 210, to: 410 }, true, '1m', range)).toBe(range)
    // The same moments after older bars arrived: the indices are others.
    expect(chartRange(bars(1800, -800), { from: 1010, to: 1210 }, true, '1m', range)).toBe(range)
    const left = chartRange(bars(1000), { from: 150, to: 350 }, true, '1m', range)
    expect(left).toEqual({ timeframe: '1m', from: -50 * M, to: 549 * M })
  })

  it('is cut back when the user zooms in or the replay has gone on for long', () => {
    const wide = chartRange(bars(9000), { from: 3000, to: 6000 }, true, '1m', null)
    expect(wide).toEqual({ timeframe: '1m', from: 0, to: null })
    expect(chartRange(bars(9000), { from: 4000, to: 4200 }, true, '1m', wide)).toEqual({ timeframe: '1m', from: 3800 * M, to: 4399 * M })
  })

  it('counts bars, not time: a weekend inside it does not make it too long', () => {
    const friday = bars(500)
    const monday = bars(500, 500 + 2 * 1440)
    const range = chartRange([...friday, ...monday], { from: 420, to: 580 }, true, '1m', null)
    expect(chartRange([...friday, ...monday], { from: 421, to: 581 }, true, '1m', range)).toBe(range)
  })

  it('starts again on another timeframe, and is nothing without bars', () => {
    const range = chartRange(bars(1000), { from: 400, to: 600 }, true, '1m', null)
    expect(chartRange(bars(1000), { from: 400, to: 600 }, true, '5m', range)).not.toBe(range)
    expect(chartRange([], { from: 0, to: 0 }, true, '1m', range)).toBeNull()
  })
})
