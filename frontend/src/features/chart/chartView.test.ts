import { describe, expect, it } from 'vitest'
import { barAt, viewOnScreen } from './chartView'
import { TIMEFRAME_MS } from './timeframes'

const HOUR = TIMEFRAME_MS['1H']
/** Hourly bars, with a gap of two days after the 50th. */
const bars = Array.from({ length: 200 }, (_, i) => ({ timestamp: (i < 50 ? i : i + 48) * HOUR }))
/** What the chart says when `right` is the last whole bar on a screen of 40. */
const screen = (right: number) => ({ realFrom: right - 39, realTo: right + 2, to: Math.min(right + 2, bars.length) })

describe('barAt', () => {
  it('finds the bar with the moment in it', () => {
    expect(barAt(bars, 10 * HOUR)).toBe(10)
    expect(barAt(bars, 10 * HOUR + 1)).toBe(10)
    expect(barAt(bars, 11 * HOUR - 1)).toBe(10)
  })
  it('gives the last bar before a gap, and the ends beyond the data', () => {
    expect(barAt(bars, 60 * HOUR)).toBe(49)
    expect(barAt(bars, -5 * HOUR)).toBe(0)
    expect(barAt(bars, 900 * HOUR)).toBe(199)
  })
})

describe('viewOnScreen', () => {
  it('keeps the middle of the screen when it shows the past', () => {
    expect(viewOnScreen(bars, screen(45), true, '1H', null)).toEqual({ utcMs: 25 * HOUR + HOUR / 2, barsAfter: null })
  })
  it('stays with the newest bar while that is on screen', () => {
    expect(viewOnScreen(bars, screen(199), true, '1H', null)).toBeNull()
    expect(viewOnScreen(bars, screen(210), true, '1H', null)).toBeNull()
    // The last bar of an old stretch is not the newest one.
    expect(viewOnScreen(bars, screen(199), false, '1H', null)).not.toBeNull()
    expect(viewOnScreen([], { realFrom: 0, realTo: 0, to: 0 }, true, '1H', null)).toBeNull()
  })
  it('keeps the view it was brought to until the user moves the chart', () => {
    const held = { utcMs: 190 * HOUR, barsAfter: 14, shownAfter: 14 }
    const index = barAt(bars, held.utcMs)
    expect(viewOnScreen(bars, screen(index + 14), true, '1H', held)).toEqual({ utcMs: held.utcMs, barsAfter: 14 })
    // Also with the newest bar on screen.
    const near = { utcMs: bars[195]!.timestamp, barsAfter: null, shownAfter: 10 }
    expect(viewOnScreen(bars, screen(205), true, '1H', near)).toEqual({ utcMs: near.utcMs, barsAfter: null })
    // Moved: the middle of the screen again.
    expect(viewOnScreen(bars, screen(index + 4), true, '1H', held)).toEqual({
      utcMs: bars[index + 4 - 20]!.timestamp + HOUR / 2,
      barsAfter: null,
    })
  })
})
