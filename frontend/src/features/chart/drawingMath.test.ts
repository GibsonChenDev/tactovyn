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
  constrainPositionPoints,
  defaultPosition,
  nearPolyline,
  positionStats,
  simplifyStroke,
  strokeNeighbours,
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

describe('position tool', () => {
  it('puts the stop one risk away and the target two, on the right sides', () => {
    expect(defaultPosition('long', 100, 2)).toEqual({ stop: 98, target: 104 })
    expect(defaultPosition('short', 100, 2)).toEqual({ stop: 102, target: 96 })
  })

  it('reports risk, reward, pips, percent and reward-to-risk', () => {
    const stats = positionStats(1.1, 1.098, 1.104, 0.0001)
    expect(stats.riskPips).toBeCloseTo(20)
    expect(stats.rewardPips).toBeCloseTo(40)
    expect(stats.ratio).toBeCloseTo(2)
    expect(stats.rewardPercent).toBeCloseTo(0.3636, 3)
    expect(positionStats(1.1, 1.1, 1.2, 0.0001).ratio).toBeNull()
  })

  it('keeps stop and target on the entry time and the right edge on the entry price', () => {
    const points = [
      { timestamp: 10, dataIndex: 1, value: 100 },
      { timestamp: 10, dataIndex: 1, value: 98 },
      { timestamp: 10, dataIndex: 1, value: 104 },
      { timestamp: 50, dataIndex: 5, value: 100 },
    ]
    // Stop dragged sideways and down: only its price changes.
    points[1] = { timestamp: 30, dataIndex: 3, value: 97 }
    constrainPositionPoints(points, 1)
    expect(points[1]).toEqual({ timestamp: 10, dataIndex: 1, value: 97 })
    // Entry moved: stop and target follow its time, the right edge its price.
    points[0] = { timestamp: 20, dataIndex: 2, value: 101 }
    constrainPositionPoints(points, 0)
    expect(points.map((p) => p.timestamp)).toEqual([20, 20, 20, 50])
    expect(points[3]?.value).toBe(101)
    // Right edge dragged up: it stays on the entry line.
    points[3] = { timestamp: 60, dataIndex: 6, value: 120 }
    constrainPositionPoints(points, 3)
    expect(points[3]).toEqual({ timestamp: 60, dataIndex: 6, value: 101 })
  })
})

describe('simplifyStroke', () => {
  it('keeps the ends and the corners of a stroke and drops the points between them', () => {
    const down = Array.from({ length: 50 }, (_, i) => ({ x: i, y: i }))
    const up = Array.from({ length: 50 }, (_, i) => ({ x: 50 + i, y: 50 - i }))
    expect(simplifyStroke([...down, ...up], 0.5, 100)).toEqual([0, 50, 99])
  })

  it('never moves the line by more than the tolerance', () => {
    const wave = Array.from({ length: 400 }, (_, i) => ({ x: i, y: 30 * Math.sin(i / 20) }))
    const kept = simplifyStroke(wave, 0.5, 1000).map((i) => wave[i]!)
    expect(kept.length).toBeLessThan(80)
    expect(wave.every((p) => nearPolyline(p, kept, 0.5))).toBe(true)
  })

  it('stays within the limit however wild the stroke, and handles tiny ones', () => {
    const wild = Array.from({ length: 5000 }, (_, i) => ({ x: i % 97, y: (i * 37) % 101 }))
    const kept = simplifyStroke(wild, 0.5, 1000)
    expect(kept.length).toBeLessThanOrEqual(1000)
    expect([kept[0], kept.at(-1)]).toEqual([0, 4999])
    expect(simplifyStroke([], 0.5, 10)).toEqual([])
    expect(simplifyStroke([{ x: 1, y: 1 }, { x: 1, y: 1 }], 0.5, 10)).toEqual([0, 1])
    // A closed loop starts and ends on the same spot.
    const loop = Array.from({ length: 41 }, (_, i) => ({ x: 20 * Math.cos((i / 20) * Math.PI), y: 20 * Math.sin((i / 20) * Math.PI) }))
    expect(simplifyStroke(loop, 0.5, 100).length).toBeGreaterThan(8)
  })
})

describe('strokeNeighbours', () => {
  it('evens out slow strokes only, the same number of points on either side', () => {
    const slow = [0, 1, 2, 3, 4, 5, 6].map((x) => ({ x, y: 0 }))
    expect(strokeNeighbours(slow, 2)).toEqual([0, 1, 2, 2, 2, 1, 0])
    const fast = [0, 15, 30, 45].map((x) => ({ x, y: 0 }))
    expect(strokeNeighbours(fast, 5)).toEqual([0, 0, 0, 0])
  })
})

describe('nearPolyline', () => {
  it('takes points beside any segment, including vertical ones, but not beyond the ends', () => {
    const line = [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 80 }]
    expect(nearPolyline({ x: 50, y: 3 }, line, 4)).toBe(true)
    expect(nearPolyline({ x: 103, y: 40 }, line, 4)).toBe(true)
    expect(nearPolyline({ x: 50, y: 40 }, line, 4)).toBe(false)
    expect(nearPolyline({ x: -6, y: 0 }, line, 4)).toBe(false)
  })
})
