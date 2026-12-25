import { describe, expect, it } from 'vitest'
import type { Timeframe } from '@/features/chart/timeframes'
import type { StrategyEvent, StrategyState } from '@/shared/api/client'
import { buildBreakRows } from './breakRows'
import type { MarkChoice } from './marks'
import { buildSetupRows, countSignals } from './setupRows'
import { buildStructureLayer, type StructureSource, type TimeRange } from './structureLayer'
import { isOnRequest, mergeStep } from './useStrategyState'

const H = 3_600_000

function event(partial: Partial<StrategyEvent> & Pick<StrategyEvent, 'id' | 'type'>): StrategyEvent {
  return {
    timeframe: '1H',
    event_time_utc_ms: 0,
    detected_at_utc_ms: 0,
    setup_id: null,
    direction: null,
    reason_code: '',
    swings: {},
    levels: {},
    details: {},
    ...partial,
  }
}

const swing = (kind: 'HIGH' | 'LOW', time: number, price: string) => ({ kind, time_utc_ms: time, price, confirmed_at_utc_ms: time + 3 * H })

function state(events: StrategyEvent[], extra: Partial<StrategyState> = {}): StrategyState {
  return {
    strategy_id: 'mtf_structure_choch',
    strategy_version: '0.1.0',
    strategy_status: 'PROVISIONAL',
    anchor_timeframe: '1H',
    confirm_timeframe: '30m',
    cursor_utc_ms: 100 * H,
    warming_up: false,
    waiting_setups: [],
    events,
    ...extra,
  }
}

const EVENTS: StrategyEvent[] = [
  event({ id: 'SW-1H-L-1', type: 'SWING_CONFIRMED', detected_at_utc_ms: 4 * H, swings: { swing: swing('LOW', H, '1.08000') } }),
  event({ id: 'SW-30m-H-2', type: 'SWING_CONFIRMED', timeframe: '30m', detected_at_utc_ms: 5 * H, swings: { swing: swing('HIGH', 2 * H, '1.09000') } }),
  event({
    id: 'A:ANCHOR_SETUP',
    type: 'ANCHOR_SETUP',
    setup_id: 'A',
    direction: 'LONG',
    detected_at_utc_ms: 10 * H,
    swings: { L1: swing('LOW', H, '1.08000'), L2: swing('LOW', 5 * H, '1.08200'), H: swing('HIGH', 7 * H, '1.09000') },
    levels: { level: '1.08200', other_level: '1.09000' },
  }),
  event({ id: 'A:ANCHOR_OTHER_LEVEL_BREAK', type: 'ANCHOR_OTHER_LEVEL_BREAK', setup_id: 'A', direction: 'LONG', detected_at_utc_ms: 12 * H }),
  event({
    id: 'A:CHOCH_CONFIRMED',
    type: 'CHOCH_CONFIRMED',
    timeframe: '30m',
    setup_id: 'A',
    direction: 'LONG',
    detected_at_utc_ms: 14 * H,
    swings: { choch_level: swing('HIGH', 11 * H, '1.08100') },
    levels: { level: '1.08100', sl_reference: '1.07900', close: '1.08150' },
  }),
  event({
    id: 'A:SIGNAL_READY',
    type: 'SIGNAL_READY',
    timeframe: '30m',
    setup_id: 'A',
    direction: 'LONG',
    detected_at_utc_ms: 14 * H,
    levels: { level: '1.08100', sl_reference: '1.07900', close: '1.08150' },
  }),
  event({
    id: 'B:ANCHOR_SETUP',
    type: 'ANCHOR_SETUP',
    setup_id: 'B',
    direction: 'SHORT',
    detected_at_utc_ms: 20 * H,
    swings: { H1: swing('HIGH', 15 * H, '1.09500'), H2: swing('HIGH', 17 * H, '1.09300'), L: swing('LOW', 18 * H, '1.08800') },
    levels: { level: '1.09300' },
  }),
  event({ id: 'B:SETUP_EXPIRED', type: 'SETUP_EXPIRED', setup_id: 'B', direction: 'SHORT', detected_at_utc_ms: 30 * H }),
  event({
    id: 'C:ANCHOR_SETUP',
    type: 'ANCHOR_SETUP',
    setup_id: 'C',
    direction: 'LONG',
    detected_at_utc_ms: 40 * H,
    swings: { L1: swing('LOW', 31 * H, '1.08000'), L2: swing('LOW', 35 * H, '1.08300'), H: swing('HIGH', 37 * H, '1.09000') },
    levels: { level: '1.08300' },
  }),
]

const EVERYTHING: TimeRange = { from: 0, to: null }
const drawn = (from: StructureSource | undefined, timeframe: Timeframe, range = EVERYTHING) => buildStructureLayer(from, timeframe, range)
const joined = (from: StructureSource | undefined, timeframe: Timeframe, range = EVERYTHING) => buildStructureLayer(from, timeframe, range, { joinSwings: true })
const broken = (from: StrategyState, timeframe = from.anchor_timeframe) => buildBreakRows(from.events, timeframe)

describe('events left out of a long backtest', () => {
  it('are asked for a stretch at a time, on every timeframe', () => {
    const smc = { anchor_timeframe: '1m', confirm_timeframe: '1m', timeframes: ['1m'], any_timeframe: true }
    expect(isOnRequest(state(EVENTS, smc), '1m')).toBe(false)
    expect(isOnRequest(state(EVENTS, smc), '1H')).toBe(true)
    const long = state([], { ...smc, events_left_out: true })
    expect(isOnRequest(long, '1m')).toBe(true)
    // A strategy that has only what it stored shows that.
    expect(isOnRequest(state(EVENTS, { timeframes: ['1H', '30m'] }), '5m')).toBe(false)
    // The steps that follow do not pass for the whole history.
    const next = mergeStep(long, state(EVENTS, { ...smc, cursor_utc_ms: 200 * H }))
    expect(next).toMatchObject({ events: [], events_left_out: true, cursor_utc_ms: 200 * H })
  })
})

describe('structure layer', () => {
  it('draws swings and levels only on the timeframe they belong to, signals everywhere', () => {
    const anchor = drawn(state(EVENTS), '1H')
    expect(anchor.swings.map((s) => s.id)).toEqual(['swing-SW-1H-L-1'])
    expect(anchor.levels.map((l) => [l.label, l.price, l.fromTimestamp, l.toTimestamp, l.faded])).toEqual([
      ['跌破前低 · 多方候選', 1.082, 5 * H, 10 * H, false],
      ['突破前高 · 空方候選', 1.093, 17 * H, 20 * H, true], // expired without a signal
      ['跌破前低 · 多方候選', 1.083, 35 * H, 40 * H, false],
    ])
    const confirm = drawn(state(EVENTS), '30m')
    expect(confirm.swings.map((s) => s.kind)).toEqual(['HIGH'])
    expect(confirm.levels.map((l) => [l.label, l.price, l.labelSide])).toEqual([['CHoCH', 1.081, 'above']])
    expect(anchor.levels.map((l) => l.labelSide)).toEqual(['below', 'above', 'below'])
    const other = drawn(state(EVENTS), '5m')
    expect(other.swings).toEqual([])
    expect(other.levels).toEqual([])
    for (const layer of [anchor, confirm, other]) {
      expect(layer.signals).toEqual([{ id: 'signal-A:SIGNAL_READY', direction: 'LONG', timestamp: 14 * H, price: 1.0815, text: '多訊號' }])
    }
  })

  it('is empty before the strategy state has loaded', () => {
    expect(drawn(undefined, '1H')).toEqual({ swings: [], legs: [], levels: [], zones: [], signals: [] })
  })

  it('draws no legs between swings that do not name the swing before them', () => {
    expect(joined(state(EVENTS), '1H').legs).toEqual([])
  })
})

describe('swing legs', () => {
  // Alternating swings, each naming the one it follows.
  const low = swing('LOW', 2 * H, '1.08000')
  const high = swing('HIGH', 6 * H, '1.09000')
  const lower = swing('LOW', 9 * H, '1.08400')
  const LEGS: StrategyEvent[] = [
    event({ id: 'SW-1H-L-2', type: 'SWING_CONFIRMED', detected_at_utc_ms: 4 * H, swings: { swing: low } }),
    event({ id: 'SW-1H-H-6', type: 'SWING_CONFIRMED', detected_at_utc_ms: 8 * H, swings: { swing: high, previous: low } }),
    event({ id: 'SW-1H-L-9', type: 'SWING_CONFIRMED', detected_at_utc_ms: 12 * H, swings: { swing: lower, previous: high } }),
  ]
  const pending = { timeframe: '1H', kind: 'HIGH' as const, time_utc_ms: 14 * H, price: '1.08900' }
  const single = { anchor_timeframe: '1H', confirm_timeframe: '1H' }

  it('are left out of the charts for now, the swings are not', () => {
    const layer = drawn(state(LEGS, { ...single, pending_swings: [pending] }), '1H')
    expect(layer.legs).toEqual([])
    expect(layer.swings).toHaveLength(3)
  })

  it('joins each swing to the one before it', () => {
    const layer = joined(state(LEGS, single), '1H')
    expect(layer.swings.map((s) => s.kind)).toEqual(['LOW', 'HIGH', 'LOW'])
    expect(layer.legs).toEqual([
      { id: 'leg-SW-1H-H-6', fromTimestamp: 2 * H, fromPrice: 1.08, toTimestamp: 6 * H, toPrice: 1.09, pending: false },
      { id: 'leg-SW-1H-L-9', fromTimestamp: 6 * H, fromPrice: 1.09, toTimestamp: 9 * H, toPrice: 1.084, pending: false },
    ])
  })

  it('adds the leg in progress, marked as not confirmed', () => {
    const layer = joined(state(LEGS, { ...single, pending_swings: [pending] }), '1H')
    expect(layer.legs.at(-1)).toEqual({
      id: 'leg-pending-1H',
      fromTimestamp: 9 * H,
      fromPrice: 1.084,
      toTimestamp: 14 * H,
      toPrice: 1.089,
      pending: true,
    })
    // The extreme being followed is not a swing: it gets no mark of its own.
    expect(layer.swings).toHaveLength(3)
  })

  it('draws nothing of it on another timeframe or before any swing is confirmed', () => {
    expect(joined(state(LEGS, { ...single, pending_swings: [pending] }), '15m').legs).toEqual([])
    expect(joined(state([], { ...single, pending_swings: [pending] }), '1H').legs).toEqual([])
  })

  it('a replay step replaces the leg in progress with the one known at the new position', () => {
    const known = state(LEGS.slice(0, 2), { ...single, cursor_utc_ms: 8 * H, pending_swings: [{ ...pending, kind: 'LOW', time_utc_ms: 7 * H }] })
    const step = state(LEGS.slice(2), { ...single, cursor_utc_ms: 15 * H, pending_swings: [pending] })
    const merged = mergeStep(known, step)
    expect(merged?.pending_swings).toEqual([pending])
    expect(joined(merged, '1H').legs.map((leg) => leg.id)).toEqual(['leg-SW-1H-H-6', 'leg-SW-1H-L-9', 'leg-pending-1H'])
  })
})

describe('setup rows', () => {
  it('gives one row per setup, newest first, with its outcome', () => {
    const waiting = [{ setup_id: 'C', direction: 'LONG' as const, created_at_utc_ms: 40 * H, level: '1.08300', anchor_bars_waited: 3, anchor_bars_left: 7 }]
    const rows = buildSetupRows(state(EVENTS, { waiting_setups: waiting }))
    expect(rows.map((r) => [r.setupId, r.outcome, r.resolvedAtUtcMs, r.anchorBarsLeft])).toEqual([
      ['C', 'WAITING', null, 7],
      ['B', 'EXPIRED', 30 * H, null],
      ['A', 'SIGNAL', 14 * H, null],
    ])
    const signal = rows[2]
    expect([signal?.chochLevel, signal?.signalClose, signal?.stopReference, signal?.otherLevelBroken]).toEqual(['1.08100', '1.08150', '1.07900', true])
    expect(countSignals(state(EVENTS))).toBe(1)
    expect(buildSetupRows(undefined)).toEqual([])
  })
})

describe('merging a replay step', () => {
  it('appends new events once and takes the status of the step', () => {
    const known = state(EVENTS.slice(0, 3), { cursor_utc_ms: 10 * H, warming_up: true })
    const step = state(EVENTS.slice(2, 6), { cursor_utc_ms: 14 * H })
    const merged = mergeStep(known, step)
    expect(merged?.events.map((e) => e.id)).toEqual(EVENTS.slice(0, 6).map((e) => e.id))
    expect([merged?.cursor_utc_ms, merged?.warming_up]).toEqual([14 * H, false])
  })

  it('ignores a step older than what is loaded, and waits for the first load', () => {
    const known = state(EVENTS, { cursor_utc_ms: 50 * H })
    expect(mergeStep(known, state([], { cursor_utc_ms: 20 * H }))).toBe(known)
    expect(mergeStep(undefined, state(EVENTS))).toBeUndefined()
  })
})

describe('swing labels and broken structure levels', () => {
  // A label on each compared swing, and a break that names its level.
  const firstLow = swing('LOW', 2 * H, '1.08000')
  const firstHigh = swing('HIGH', 6 * H, '1.09000')
  const higherLow = swing('LOW', 9 * H, '1.08400')
  const STRUCTURE: StrategyEvent[] = [
    event({ id: 'SW-1H-L-2', type: 'SWING_CONFIRMED', detected_at_utc_ms: 4 * H, swings: { swing: firstLow }, details: { label: null } }),
    event({ id: 'SW-1H-H-6', type: 'SWING_CONFIRMED', detected_at_utc_ms: 8 * H, swings: { swing: firstHigh, previous: firstLow }, details: { label: null } }),
    event({
      id: 'SW-1H-L-9',
      type: 'SWING_CONFIRMED',
      detected_at_utc_ms: 12 * H,
      swings: { swing: higherLow, previous: firstHigh, compared_to: firstLow },
      details: { label: 'HL' },
    }),
    event({
      id: 'CH-1H-L-9',
      type: 'STRUCTURE_BREAK',
      event_time_utc_ms: 19 * H,
      detected_at_utc_ms: 20 * H,
      direction: 'SHORT',
      swings: { level: higherLow },
      levels: { level: '1.08400', close: '1.08310' },
      details: { kind: 'CHOCH', label: 'HL' },
    }),
  ]
  const single = { anchor_timeframe: '1H', confirm_timeframe: '1H', gives_signals: false }

  it('writes the label on the swings that have one', () => {
    const layer = drawn(state(STRUCTURE, single), '1H')
    expect(layer.swings.map((s) => s.label)).toEqual([undefined, undefined, 'HL'])
    // A strategy that does not label its swings draws them as before.
    expect(drawn(state(EVENTS), '1H').swings.every((s) => s.label === undefined)).toBe(true)
  })

  it('draws a liquidity sweep where it happened, and names the swing it ended at', () => {
    const lowest = swing('LOW', 22 * H, '1.08200')
    const end = event({
      id: 'SW-1H-L-22',
      type: 'SWING_CONFIRMED',
      detected_at_utc_ms: 26 * H,
      swings: { swing: lowest, compared_to: higherLow },
      details: { label: 'LL' },
    })
    const goesOn = event({
      id: 'BS-1H-H-6',
      type: 'STRUCTURE_BREAK',
      detected_at_utc_ms: 30 * H,
      direction: 'LONG',
      swings: { level: firstHigh },
      levels: { level: '1.09000', close: '1.09100' },
      details: { kind: 'BOS' },
    })
    // Known at 30, with the break of structure; the level was gone through at 20.
    const sweep = event({
      id: 'LS-1H-L-9',
      type: 'STRUCTURE_BREAK',
      event_time_utc_ms: 19 * H,
      detected_at_utc_ms: 30 * H,
      direction: 'SHORT',
      swings: { level: higherLow, inducement: lowest },
      levels: { level: '1.08400', close: '1.08310' },
      details: { kind: 'LIQ_SWEEP', broke_at_utc_ms: 20 * H, inducement: 'IDM L' },
    })
    const before = drawn(state([...STRUCTURE.slice(0, 3), end], single), '1H')
    expect(before.levels).toEqual([])
    expect(before.swings.map((s) => s.label)).toEqual([undefined, undefined, 'HL', 'LL'])

    const after = state([...STRUCTURE.slice(0, 3), end, goesOn, sweep], single)
    const layer = drawn(after, '1H')
    expect(layer.levels.map((l) => [l.label, l.faded, l.fromTimestamp, l.toTimestamp])).toEqual([
      ['BOS', true, 6 * H, 30 * H],
      ['Liq Sweep', false, 9 * H, 20 * H],
    ])
    expect(layer.swings.map((s) => s.label)).toEqual([undefined, undefined, 'HL', 'IDM L'])
    // The same before the swing there is final: the sweep brings the point, once.
    const early = drawn(state([...STRUCTURE.slice(0, 3), goesOn, sweep], single), '1H')
    expect(early.swings.at(-1)).toEqual({ id: 'inducement-LS-1H-L-9', kind: 'LOW', timestamp: 22 * H, price: 1.082, label: 'IDM L' })
    expect(early.swings).toHaveLength(4)
    const later = drawn(state([...STRUCTURE.slice(0, 3), goesOn, sweep, end], single), '1H')
    expect(later.swings.map((s) => [s.id, s.label]).slice(2)).toEqual([['swing-SW-1H-L-9', 'HL'], ['swing-SW-1H-L-22', 'IDM L']])
    // It belongs to its own timeframe.
    expect(drawn(state([...STRUCTURE.slice(0, 3), goesOn, sweep], single), '15m').swings).toEqual([])
    // Switched off by the user: each kind by itself, and nothing else changes.
    const marked = (from: StrategyState, choice: Partial<MarkChoice>) => {
      const { swings, levels } = buildStructureLayer(from, '1H', EVERYTHING, { marks: { groupsOff: [], hidden: [], ...choice } })
      return [...swings.map((s) => s.label ?? '-'), ...levels.map((l) => l.label)].join(' ')
    }
    expect(marked(after, {})).toBe('- - HL IDM L BOS Liq Sweep')
    expect(marked(after, { hidden: ['HL'] })).toBe('- - IDM L BOS Liq Sweep')
    expect(marked(after, { hidden: ['BOS'] })).toBe('- - HL IDM L Liq Sweep')
    expect(marked(after, { hidden: ['LIQ_SWEEP'] })).toBe('- - HL IDM L BOS')
    // Without IDM the point is an ordinary swing again, and follows the switch of that name.
    expect(marked(after, { hidden: ['IDM'] })).toBe('- - HL LL BOS Liq Sweep')
    expect(marked(after, { hidden: ['IDM', 'LL'] })).toBe('- - HL BOS Liq Sweep')
    expect(marked(after, { hidden: ['LL'] })).toBe('- - HL IDM L BOS Liq Sweep')
    expect(marked(after, { groupsOff: ['swings'] })).toBe('IDM L BOS Liq Sweep')
    expect(marked(after, { hidden: ['HH', 'HL', 'LH', 'LL'] })).toBe('IDM L BOS Liq Sweep')
    expect(marked(after, { groupsOff: ['breaks'] })).toBe('- - HL LL')
    expect(marked(state([...STRUCTURE.slice(0, 3), goesOn, sweep], single), { hidden: ['IDM'] })).toBe('- - HL BOS Liq Sweep')
    expect(marked(state(STRUCTURE, single), { hidden: ['CHOCH'] })).toBe('- - HL')
    // In the list it stands at the time it happened.
    expect(broken(after).map((row) => [row.kind, row.atUtcMs])).toEqual([['Liq Sweep', 20 * H], ['BOS', 30 * H]])
  })

  it('draws an invalid break of structure as one that did not happen, up to the bar with the wick', () => {
    // Known at 24, when price had fallen back; the wick was at 21. Then a close above the level.
    const parts = { type: 'STRUCTURE_BREAK' as const, direction: 'LONG' as const, swings: { level: firstHigh } }
    const pierced = event({
      ...parts,
      id: 'IB-1H-H-6-20',
      detected_at_utc_ms: 24 * H,
      levels: { level: '1.09000', close: '1.08950', wick: '1.09050' },
      details: { kind: 'INVALID_BOS', broke_at_utc_ms: 21 * H },
    })
    const goesOn = event({ ...parts, id: 'BS-1H-H-6', detected_at_utc_ms: 27 * H, levels: { level: '1.09000', close: '1.09100' }, details: { kind: 'BOS' } })
    const both = state([...STRUCTURE.slice(0, 3), pierced, goesOn], single)
    // Same level, so the two names are on either side of the line.
    expect(drawn(both, '1H').levels.map((l) => [l.label, l.toTimestamp, l.labelSide, l.failed ?? false, l.faded])).toEqual([
      ['INVALID BOS', 21 * H, 'below', true, false],
      ['BOS', 27 * H, 'above', false, true],
    ])
    const only = buildStructureLayer(both, '1H', EVERYTHING, { marks: { groupsOff: [], hidden: ['INVALID_BOS'] } })
    expect(only.levels.map((l) => l.label)).toEqual(['BOS'])
    expect(broken(both).map((row) => [row.kind, row.atUtcMs, row.close])).toEqual([['INVALID BOS', 21 * H, '1.08950'], ['BOS', 27 * H, '1.09100']])
    const below = event({ ...parts, id: 'IB-1H-L-9-20', direction: 'SHORT', detected_at_utc_ms: 24 * H, swings: { level: higherLow }, details: { kind: 'INVALID_BOS', broke_at_utc_ms: 21 * H } })
    expect(drawn(state([below], single), '1H').levels.map((l) => l.labelSide)).toEqual(['above'])
  })

  it('names the point a new trend starts from, once', () => {
    const bounce = swing('HIGH', 15 * H, '1.08900')
    const start = event({
      id: 'NT-1H-H-15',
      type: 'SWING_CONFIRMED',
      detected_at_utc_ms: 20 * H,
      swings: { swing: bounce, previous: higherLow, compared_to: firstHigh },
      details: { label: 'LH', name: 'NEW TREND' },
    })
    const layerOf = (events: StrategyEvent[], hidden: MarkChoice['hidden'] = []) =>
      buildStructureLayer(state(events, single), '1H', EVERYTHING, { marks: { groupsOff: [], hidden } }).swings.slice(3)
    const turned = [...STRUCTURE, start]
    expect(layerOf(turned)).toEqual([
      { id: 'swing-NT-1H-H-15', kind: 'HIGH', timestamp: 15 * H, price: 1.089, label: 'NEW TREND', strong: true },
    ])
    // Switched off, it is an ordinary swing.
    expect(layerOf(turned, ['NEW_TREND']).map((s) => [s.label, s.strong])).toEqual([['LH', undefined]])
    expect(layerOf(turned, ['NEW_TREND', 'LH'])).toEqual([])
    expect(layerOf(turned, ['LH']).map((s) => s.label)).toEqual(['NEW TREND'])
    // The same point, reported as an ordinary swing before the trend turned.
    const known = event({ id: 'SW-1H-H-15', type: 'SWING_CONFIRMED', detected_at_utc_ms: 18 * H, swings: { swing: bounce }, details: { label: 'HH' } })
    const twice = [...STRUCTURE.slice(0, 3), known, ...turned.slice(3)]
    expect(layerOf(twice).map((s) => [s.id, s.label])).toEqual([['swing-NT-1H-H-15', 'NEW TREND']])
    expect(layerOf(twice, ['NEW_TREND']).map((s) => [s.id, s.label])).toEqual([['swing-SW-1H-H-15', 'HH']])
  })

  it('draws an order block from the wave it belongs to until it ends, and on to the right while it stands', () => {
    const block = {
      direction: 'SHORT' as const,
      swings: { start: swing('LOW', 9 * H, '1.08400'), inducement: swing('HIGH', 14 * H, '1.09000') },
      levels: { edge: '1.09000', middle: '1.08700' },
    }
    const begins = event({ id: 'OB-1H-H-20', type: 'ORDER_BLOCK', detected_at_utc_ms: 20 * H, ...block })
    const ends = event({ id: 'OE-1H-H-20', type: 'ORDER_BLOCK_ENDED', detected_at_utc_ms: 40 * H, details: { began_at_utc_ms: 20 * H }, ...block })
    const zones = (events: StrategyEvent[], range: TimeRange = EVERYTHING, marks?: MarkChoice, viewing: Timeframe = '1H') =>
      buildStructureLayer(state(events, single), viewing, range, { marks }).zones
    const standing = { id: 'zone-1H-HIGH-72000000', fromTimestamp: 9 * H, toTimestamp: null, top: 1.09, bottom: 1.087, label: 'OB', faded: false }
    expect(zones([...STRUCTURE, begins])).toEqual([standing])
    const over = { ...standing, toTimestamp: 40 * H, faded: true }
    expect(zones([...STRUCTURE, begins, ends])).toEqual([over])
    // The end alone is enough, when the beginning is in a stretch that is not loaded.
    expect(zones([ends])).toEqual([over])
    // The lower half of a wave down.
    const down = event({
      ...begins,
      direction: 'LONG',
      swings: { start: swing('HIGH', 9 * H, '1.09000'), inducement: swing('LOW', 14 * H, '1.08400') },
      levels: { edge: '1.08400', middle: '1.08700' },
    })
    expect(zones([down])[0]).toMatchObject({ top: 1.087, bottom: 1.084 })
    // While it stands it is in every later stretch; once ended, only where it was.
    expect(zones([begins], { from: 60 * H, to: 70 * H })).toHaveLength(1)
    expect(zones([begins, ends], { from: 60 * H, to: 70 * H })).toEqual([])
    expect(zones([begins, ends], { from: 30 * H, to: 31 * H })).toHaveLength(1)
    // It has a switch of its own, and belongs to its timeframe.
    expect(zones([begins], EVERYTHING, { groupsOff: ['blocks'], hidden: [] })).toEqual([])
    expect(zones([begins], EVERYTHING, { groupsOff: ['swings', 'breaks'], hidden: [] })).toHaveLength(1)
    expect(zones([begins], EVERYTHING, undefined, '15m')).toEqual([])
  })

  it('draws all of the structure that touches the stretch on screen, however old, and nothing else', () => {
    // 5,000 swings a bar apart, each joined to the one before and each breaking the one two before.
    const many = Array.from({ length: 5000 }, (_, at) => {
      const point = (n: number) => swing(n % 2 ? 'HIGH' : 'LOW', n * H, '1.1')
      return [
        event({ id: `SW-${at}`, type: 'SWING_CONFIRMED', detected_at_utc_ms: (at + 3) * H, swings: { swing: point(at), ...(at ? { previous: point(at - 1) } : {}) } }),
        event({ id: `BS-${at}`, type: 'STRUCTURE_BREAK', detected_at_utc_ms: (at + 10) * H, direction: 'LONG', swings: { level: point(at) }, details: { kind: 'BOS' } }),
      ]
    }).flat()
    const old = joined(state(many, single), '1H', { from: 100 * H, to: 104 * H })
    expect(old.swings.map((mark) => mark.timestamp / H)).toEqual([100, 101, 102, 103, 104])
    // A line is drawn as soon as any part of it is in the stretch.
    expect(old.legs.map((leg) => [leg.fromTimestamp / H, leg.toTimestamp / H])).toEqual([[99, 100], [100, 101], [101, 102], [102, 103], [103, 104], [104, 105]])
    expect(old.levels.map((line) => line.fromTimestamp / H)).toEqual(Array.from({ length: 15 }, (_, at) => 90 + at))
    // Up to the replay position nothing is left out at the end.
    const newest = drawn(state(many, single), '1H', { from: 4000 * H, to: null })
    expect(newest.swings).toHaveLength(1000)
    expect(newest.swings.at(-1)!.timestamp).toBe(4999 * H)
  })

  it('draws a broken level from its swing to the bar that closed through it', () => {
    const layer = drawn(state(STRUCTURE, single), '1H')
    expect(layer.levels).toEqual([
      { id: 'level-CH-1H-L-9', fromTimestamp: 9 * H, toTimestamp: 20 * H, price: 1.084, label: 'CHoCH', labelSide: 'below', direction: 'SHORT', faded: false },
    ])
    // Like swings, it belongs to its timeframe.
    expect(drawn(state(STRUCTURE, single), '15m').levels).toEqual([])
  })

  it('lists the breaks, and they are not setups or signals', () => {
    expect(broken(state(STRUCTURE, single))).toEqual([
      { id: 'CH-1H-L-9', kind: 'CHoCH', atUtcMs: 20 * H, direction: 'SHORT', levelLabel: 'HL', level: '1.08400', levelAtUtcMs: 9 * H, close: '1.08310' },
    ])
    // Only those of the timeframe asked for.
    const larger = { ...STRUCTURE[3]!, id: 'CH-4H-L-9', timeframe: '4H' }
    const both = state([...STRUCTURE, larger], single)
    expect(broken(both).map((row) => row.id)).toEqual(['CH-1H-L-9'])
    expect(broken(both, '4H').map((row) => row.id)).toEqual(['CH-4H-L-9'])
    expect(broken(both, '30m')).toEqual([])
    expect(buildSetupRows(state(STRUCTURE, single))).toEqual([])
    expect(countSignals(state(STRUCTURE, single))).toBe(0)
    expect(broken(state(EVENTS))).toEqual([])
  })
})
