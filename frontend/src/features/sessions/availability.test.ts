import { describe, expect, it } from 'vitest'
import type { Dataset } from '@/shared/api/client'
import { availabilityText, groupInstruments, holesOf, spansText } from '@/shared/lib/instruments'
import { axisFor, periodSegment, spanSegments, storedMonths, storedSegments, yearTicks } from './availability'

const SOL = [
  { first: '2021-10', last: '2024-07' },
  { first: '2025-10', last: '2026-11' },
]
const EUR = [{ first: '2015-09', last: '2026-11' }]
const axis = axisFor([...EUR, ...SOL])!

describe('availability bar', () => {
  it('uses one axis for every symbol, from January of the earliest year', () => {
    expect(axis).toEqual({ first: '2015-01', months: 143 })
    expect(axisFor([])).toBeNull()
  })

  it('places each span and leaves the hole between them empty', () => {
    const [first, second] = spanSegments(axis, SOL)
    expect(first!.left).toBeCloseTo(81 / 143)
    expect(first!.width).toBeCloseTo(34 / 143)
    expect(second!.left).toBeCloseTo(129 / 143)
    expect(second!.left + second!.width).toBeCloseTo(1)
    expect(holesOf(SOL)).toEqual([{ first: '2024-08', last: '2025-09' }])
  })

  it('joins downloaded months that follow each other', () => {
    const datasets = ['exness-solusd-202610', 'exness-solusd-202611', 'exness-solusd-202607', 'exness-eurusd-202611', 'exness-solusd@202610-202611'].map(
      (id) => ({ id }) as Dataset,
    )
    const months = storedMonths(datasets, 'SOLUSD')
    expect(months).toEqual(['2026-07', '2026-10', '2026-11'])
    expect(storedSegments(axis, months).map((s) => Math.round(s.width * 143))).toEqual([1, 2])
    expect(storedMonths(datasets, 'US500')).toEqual([])
  })

  it('places the chosen period by day and drops one that cannot be drawn', () => {
    const period = periodSegment(axis, '2026-11-16', '2026-11-30')!
    expect(period.left).toBeCloseTo((142 + 15 / 30) / 143)
    expect(period.left + period.width).toBeCloseTo(1)
    expect(periodSegment(axis, '2026-11-30', '2026-11-16')).toBeNull()
    expect(periodSegment(axis, '', '2026-11-16')).toBeNull()
    expect(periodSegment(axis, '2014-12-30', '2015-01-03')).toBeNull()
  })

  it('labels every second year on a long axis', () => {
    expect(yearTicks(axis).map((t) => t.year)).toEqual(['2015', '2017', '2019', '2021', '2023', '2025'])
  })
})

describe('instrument texts', () => {
  it('says when a symbol starts and what it lacks', () => {
    expect(availabilityText(EUR)).toBe('2015-09 起')
    expect(availabilityText(SOL)).toBe('2021-10 起，缺 2024-08 至 2025-09')
    expect(availabilityText([])).toBe('沒有可下載的資料')
    expect(spansText(SOL)).toBe('2021-10 至 2024-07、2025-10 至 2026-11')
  })

  it('groups by kind in a fixed order', () => {
    const list = [
      { symbol: 'USOIL', category: 'FUTURES' },
      { symbol: 'BTCUSD', category: 'CRYPTO' },
      { symbol: 'EURUSD', category: 'FOREX' },
      { symbol: 'ETHUSD', category: 'CRYPTO' },
    ] as Parameters<typeof groupInstruments>[0]
    expect(groupInstruments(list).map((g) => [g.label, g.instruments.map((i) => i.symbol)])).toEqual([
      ['外匯', ['EURUSD']],
      ['虛擬貨幣', ['BTCUSD', 'ETHUSD']],
      ['期貨', ['USOIL']],
    ])
  })
})
