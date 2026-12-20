import { describe, expect, it } from 'vitest'
import {
  FIB_EXTENSION_LEVELS,
  FIB_RETRACEMENT_LEVELS,
  fibExtension,
  fibSpan,
  normalizeFibLevels,
  fibRetracement,
  formatDuration,
  formatSigned,
  measure,
} from './drawingMath'

const prices = (levels: { price: number }[]) => levels.map((l) => Number(l.price.toFixed(5)))

describe('fibRetracement', () => {
  it('retraces an up-move from the high back towards the low', () => {
    // Move 1.0000 → 1.1000: level 0 at the high, 1 at the low, 0.5 in the middle.
    expect(prices(fibRetracement(1.0, 1.1, FIB_RETRACEMENT_LEVELS))).toEqual([
      1.1, 1.0764, 1.0618, 1.05, 1.0382, 1.0214, 1.0,
    ])
  })

  it('mirrors for a down-move', () => {
    expect(prices(fibRetracement(1.1, 1.0, [0, 0.618, 1]))).toEqual([1.0, 1.0618, 1.1])
  })
})

describe('fibExtension', () => {
  it('projects C + (B − A) × level', () => {
    // A=2000, B=2100 (move +100), C=2050.
    expect(prices(fibExtension(2000, 2100, 2050, FIB_EXTENSION_LEVELS))).toEqual([
      2150, 2177.2, 2211.8, 2250, 2311.8,
    ])
  })

  it('projects downwards when the A → B move is down', () => {
    expect(prices(fibExtension(2100, 2000, 2050, [1, 1.618]))).toEqual([1950, 1888.2])
  })
})

describe('measure', () => {
  it('reports price, pips, percent, bars and time', () => {
    const result = measure(
      { price: 1.1, timestamp: 0, index: 10 },
      { price: 1.097, timestamp: 5_400_000, index: 13 },
      0.0001,
    )
    expect(result.priceDelta).toBeCloseTo(-0.003, 10)
    expect(result.pips).toBeCloseTo(-30, 6)
    expect(result.percent).toBeCloseTo(-0.2727, 4)
    expect(result.bars).toBe(3)
    expect(formatDuration(result.durationMs)).toBe('1h 30m')
  })

  it('uses 0.01 pips for gold', () => {
    const result = measure(
      { price: 4000, timestamp: 0, index: 0 },
      { price: 3995, timestamp: 0, index: 0 },
      0.01,
    )
    expect(result.pips).toBeCloseTo(-500, 6)
  })
})

describe('formatting', () => {
  it('formats durations', () => {
    expect(formatDuration(0)).toBe('0m')
    expect(formatDuration(86_400_000 + 3_600_000 * 2 + 60_000 * 5)).toBe('1d 2h 5m')
    expect(formatDuration(-3_600_000)).toBe('1h')
  })

  it('formats signed numbers without a negative zero', () => {
    expect(formatSigned(12.345, 1)).toBe('+12.3')
    expect(formatSigned(-12.345, 1)).toBe('−12.3')
    expect(formatSigned(-0.0001, 1)).toBe('0.0')
  })
})

describe('normalizeFibLevels', () => {
  it('keeps offered ratios once, ascending', () => {
    expect(normalizeFibLevels([1.618, 0.5, 0, 0.5, -0.272])).toEqual([-0.272, 0, 0.5, 1.618])
  })
  it('drops anything not offered and falls back to the defaults when nothing is left', () => {
    expect(normalizeFibLevels([0.3, 'x', null])).toEqual([...FIB_RETRACEMENT_LEVELS])
    expect(normalizeFibLevels([0.3, 0.618])).toEqual([0.618])
  })
})

describe('fibSpan', () => {
  it('stops at the swing ends by default, whichever way it was drawn', () => {
    expect(fibSpan(300, 120, 1000, false)).toEqual({ from: 120, to: 300 })
  })
  it('runs to the right edge when extended', () => {
    expect(fibSpan(300, 120, 1000, true)).toEqual({ from: 120, to: 1000 })
  })
  it('keeps a minimum width for a near-vertical swing', () => {
    expect(fibSpan(200, 203, 1000, false, 24)).toEqual({ from: 200, to: 224 })
  })
})
