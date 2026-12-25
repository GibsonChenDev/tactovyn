import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import type { StrategyEvent, Structure } from '@/shared/api/client'
import { applyStructureStep, mergeStructureStep, pageOf, pagesFor, pageStart } from './structurePages'

const PAGE = 4000 * 60_000 // of 1m

const known = (at: number): StrategyEvent => ({
  id: `E${at}`,
  type: 'SWING_CONFIRMED',
  timeframe: '1m',
  event_time_utc_ms: at - 1,
  detected_at_utc_ms: at,
  setup_id: null,
  direction: null,
  reason_code: '',
  swings: {},
  levels: {},
  details: {},
})

const pending = (at: number) => [{ timeframe: '1m', kind: 'HIGH' as const, time_utc_ms: at, price: '1' }]

const part = (from: number, until: number, at: number[]): Structure => ({
  timeframe: '1m',
  from_utc_ms: from,
  known_until_utc_ms: until,
  events: at.map(known),
  pending_swings: pending(until),
  has_older: true,
})

const ids = (structure: Structure | undefined) => structure?.events.map((event) => event.id)

describe('pages of structure', () => {
  it('a page holds what became known after its start and by its end', () => {
    expect([1, PAGE - 1, PAGE, PAGE + 1, 2 * PAGE].map((at) => pageOf('1m', at))).toEqual([0, 0, 0, 1, 1])
    expect(pageStart('1m', 3)).toBe(3 * PAGE)
    expect(pageStart('1H', 1)).toBe(60 * PAGE)
  })

  it('a chart asks for the stretch it shows and what became known about it soon after', () => {
    const cursor = 10 * PAGE - 5
    const inside = 3 * PAGE + 600 * 60_000
    expect(pagesFor('1m', { from: inside, to: inside + 9 }, cursor)).toEqual([3, 3])
    expect(pagesFor('1m', { from: inside, to: 4 * PAGE - 5 }, cursor)).toEqual([3, 4])
    // An order block from shortly before the page can still stand there.
    expect(pagesFor('1m', { from: 3 * PAGE + 5, to: 3 * PAGE + 9 }, cursor)).toEqual([2, 3])
    expect(pagesFor('1m', { from: 5, to: 9 }, cursor)).toEqual([0, 0])
    // Never past the replay position.
    expect(pagesFor('1m', { from: 9 * PAGE - 5, to: null }, cursor)).toEqual([8, 9])
    expect(pagesFor('1m', { from: 9 * PAGE + 600 * 60_000, to: 10 * PAGE - 5 }, cursor)).toEqual([9, 9])
  })

  it('a replay step is added to a page that is complete up to where the step began', () => {
    const page = part(0, 100, [40, 90])
    const merged = mergeStructureStep(page, part(100, 160, [120, 160]), PAGE)
    expect(ids(merged)).toEqual(['E40', 'E90', 'E120', 'E160'])
    expect(merged.known_until_utc_ms).toBe(160)
    expect(merged.pending_swings).toEqual(pending(160))
    // Sent again, or overtaken by a newer answer: nothing twice.
    expect(mergeStructureStep(merged, part(100, 160, [120, 160]), PAGE)).toBe(merged)
    expect(ids(mergeStructureStep(part(0, 130, [40, 120]), part(100, 160, [120, 160]), PAGE))).toEqual(['E40', 'E120', 'E160'])
  })

  it('a page that missed a step is left as it is, to be read again', () => {
    const page = part(0, 100, [40])
    expect(mergeStructureStep(page, part(150, 160, [155]), PAGE)).toBe(page)
  })

  it('a step over the end of a page completes it, and a complete page does not change', () => {
    const page = mergeStructureStep(part(0, PAGE - 10, [40]), part(PAGE - 10, PAGE + 20, [PAGE, PAGE + 5]), PAGE)
    expect(ids(page)).toEqual(['E40', `E${PAGE}`])
    expect(page.known_until_utc_ms).toBe(PAGE)
    expect(mergeStructureStep(page, part(PAGE, PAGE + 40, [PAGE + 30]), PAGE)).toBe(page)
  })

  it('reaches the pages of its session and timeframe only', () => {
    const client = new QueryClient()
    client.setQueryData(['structure', 's', '1m', 0], part(0, 100, [40]))
    client.setQueryData(['structure', 's', '5m', 0], part(0, 100, [40]))
    client.setQueryData(['structure', 'other', '1m', 0], part(0, 100, [40]))
    applyStructureStep(client, 's', { '1m': part(100, 160, [120]) })
    const at = (...key: unknown[]) => ids(client.getQueryData<Structure>(['structure', ...key]))
    expect(at('s', '1m', 0)).toEqual(['E40', 'E120'])
    expect(at('s', '5m', 0)).toEqual(['E40'])
    expect(at('other', '1m', 0)).toEqual(['E40'])
  })
})
