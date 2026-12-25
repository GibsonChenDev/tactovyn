/** What the charts draw for the strategy: confirmed swings, the legs between them, broken levels, order blocks and signals. */
import type { PendingSwing, StrategyEvent } from '@/shared/api/client'
import type { Timeframe } from '@/features/chart/timeframes'
import { ALL_MARKS, isGroupShown, isMarkShown, MARK_GROUPS, type MarkChoice } from './marks'

export interface SwingMark {
  id: string
  kind: 'HIGH' | 'LOW'
  timestamp: number
  price: number
  /**
   * How the swing stands against the one before it (HH, LH, HL, LL), IDM H / IDM L once the
   * strategy says a liquidity sweep ended there, or NEW TREND where a new trend starts from.
   */
  label?: string
  /** The new trend's own level stands out from the swings around it. */
  strong?: boolean
}

/** The move from one swing to the next one of the other kind. */
export interface SwingLeg {
  id: string
  fromTimestamp: number
  fromPrice: number
  toTimestamp: number
  toPrice: number
  /**
   * True for the leg in progress: it ends at the extreme the strategy is following, which can
   * still move and may never be confirmed. Shown for orientation only.
   */
  pending: boolean
}

export interface LevelLine {
  id: string
  /** From the swing that made the level to the bar whose close crossed it. */
  fromTimestamp: number
  toTimestamp: number
  price: number
  label: string
  /**
   * Where the label has free room: under a broken low, over a broken high. An invalid break's is
   * on the other side: the level is still there, and the next break of it ends close by.
   */
  labelSide: 'above' | 'below'
  direction: 'LONG' | 'SHORT'
  /** The setup this level belongs to is no longer waiting and gave no signal. */
  faded: boolean
  /** Price went beyond the level and did not hold: drawn as something that did not happen. */
  failed?: boolean
}

/** A stretch of prices the strategy marks, e.g. an order block. */
export interface ZoneBox {
  id: string
  /** Where the wave it belongs to began. */
  fromTimestamp: number
  /** Close time of the bar that ended it; null while it stands. */
  toTimestamp: number | null
  top: number
  bottom: number
  label: string
  /** Ended: kept for looking back. */
  faded: boolean
}

export interface SignalMark {
  id: string
  direction: 'LONG' | 'SHORT'
  /** Close time of the bar that completed the signal. */
  timestamp: number
  price: number
  text: string
}

export interface StructureLayer {
  swings: SwingMark[]
  legs: SwingLeg[]
  levels: LevelLine[]
  zones: ZoneBox[]
  signals: SignalMark[]
}

export const EMPTY_STRUCTURE: StructureLayer = { swings: [], legs: [], levels: [], zones: [], signals: [] }

/** What there is to draw: a whole backtest, or the part of it that has been asked for. */
export interface StructureSource {
  events: StrategyEvent[]
  /** Unconfirmed extremes at the replay position. */
  pending_swings?: PendingSwing[]
}

/** Open times, UTC ms; `to` null means up to the replay position. */
export interface TimeRange {
  from: number
  to: number | null
}

/**
 * Whether charts join the swings with lines (the ZigZag). Off for now: the swings keep their
 * rings and labels. Turning this on brings the lines back (X163 in docs/DECISIONS.md).
 */
const JOIN_SWINGS = false

export const DIRECTION_LABEL = { LONG: '多', SHORT: '空' } as const

const SETUP_LABEL = { LONG: '跌破前低 · 多方候選', SHORT: '突破前高 · 空方候選' } as const

/** The name the strategy gives the point a new trend starts from: the end of the bounce before a CHoCH. */
export const NEW_TREND_LABEL = 'NEW TREND'

/** Text on the line of a broken structure level, by the kind of break the strategy reports. */
export const BREAK_LABEL: Record<string, string> = { CHOCH: 'CHoCH', BOS: 'BOS', INVALID_BOS: 'INVALID BOS', LIQ_SWEEP: 'Liq Sweep' }

/** The kind of a STRUCTURE_BREAK event as shown to the user. */
export function breakLabel(event: StrategyEvent): string {
  const kind = event.details.kind
  return (typeof kind === 'string' && BREAK_LABEL[kind]) || '突破'
}

/**
 * When the bar that went through a level closed. Mostly the moment the break was known. A
 * liquidity sweep is known only later, when the trend went on, and so is what a wick beyond a
 * level was, a BOS or an invalid one: these say when it happened.
 */
export function brokeAt(event: StrategyEvent): number {
  const at = event.details.broke_at_utc_ms
  return typeof at === 'number' ? at : event.detected_at_utc_ms
}

function orderBlock(event: StrategyEvent): ZoneBox | null {
  const { start, inducement } = event.swings
  const { edge, middle } = event.levels
  const ended = event.type === 'ORDER_BLOCK_ENDED'
  const known = ended ? event.details.began_at_utc_ms : event.detected_at_utc_ms
  if (!start || !inducement || edge === undefined || middle === undefined) return null
  return {
    id: `zone-${event.timeframe}-${inducement.kind}-${String(known)}`,
    fromTimestamp: start.time_utc_ms,
    toTimestamp: ended ? event.detected_at_utc_ms : null,
    top: Math.max(Number(edge), Number(middle)),
    bottom: Math.min(Number(edge), Number(middle)),
    label: 'OB',
    faded: ended,
  }
}

/**
 * Structure belongs to the timeframe it was found on, so swings and levels are drawn only
 * on a chart showing that timeframe. Signals are moments and are drawn on every timeframe.
 *
 * Only what touches `range` is returned, so a chart draws all of the structure in the stretch
 * it shows, old or new, and none of the thousands of marks a long backtest has elsewhere.
 *
 * `marks` says which kinds the user wants to see. With IDM or NEW TREND hidden, the swing
 * there goes by its ordinary name, as any other swing.
 */
export function buildStructureLayer(
  state: StructureSource | undefined,
  viewing: Timeframe,
  range: TimeRange,
  { joinSwings = JOIN_SWINGS, marks = ALL_MARKS }: { joinSwings?: boolean; marks?: MarkChoice } = {},
): StructureLayer {
  if (!state) return EMPTY_STRUCTURE
  const showInducements = isMarkShown(marks, 'IDM')
  // The first swing of each kind has no name: it is there as long as any named one may be.
  const showUnnamed = MARK_GROUPS.some((group) => group.id === 'swings' && isGroupShown(marks, group))
  const showSwing = (label: unknown) => (typeof label === 'string' ? isMarkShown(marks, label) : showUnnamed)
  const swings: SwingMark[] = []
  const legs: SwingLeg[] = []
  const levels: LevelLine[] = []
  const zones = new Map<string, ZoneBox>()
  const signals: SignalMark[] = []
  // The point a liquidity sweep ended at goes by the name the sweep gives it. It can be known
  // before the swing there is final, and then has a mark of its own until the swing arrives.
  const inducements = new Map<string, SwingMark>()
  const pointKey = (kind: string, timestamp: number) => `${kind}-${timestamp}`
  // The point a new trend starts from is a swing of its own. Now and then the same point was
  // reported as an ordinary one before: of the two, only the one with the name to be seen is drawn.
  const showNewTrends = isMarkShown(marks, 'NEW_TREND')
  const isNewTrend = (event: StrategyEvent) => event.details.name === NEW_TREND_LABEL
  const preferred = new Set<string>()
  for (const event of state.events) {
    const swing = event.type === 'SWING_CONFIRMED' && event.timeframe === viewing ? event.swings.swing : undefined
    if (swing && isNewTrend(event) === showNewTrends) preferred.add(pointKey(swing.kind, swing.time_utc_ms))
  }
  const signalled = new Set<string>()
  const ended = new Set<string>()
  for (const event of state.events) {
    if (!event.setup_id) continue
    if (event.type === 'SIGNAL_READY') signalled.add(event.setup_id)
    if (event.type === 'SETUP_EXPIRED' || event.type === 'SETUP_SUPERSEDED') ended.add(event.setup_id)
  }
  for (const event of state.events) {
    const point = event.timeframe === viewing ? event.swings.inducement : undefined
    const label = event.details.inducement
    if (!showInducements || !point || typeof label !== 'string') continue
    inducements.set(pointKey(point.kind, point.time_utc_ms), {
      id: `inducement-${event.id}`,
      kind: point.kind,
      timestamp: point.time_utc_ms,
      price: Number(point.price),
      label,
    })
  }
  const level = (event: StrategyEvent, swingName: string, label: string): LevelLine | null => {
    const swingKind = event.swings[swingName]?.kind
    const swing = event.swings[swingName]
    if (!swing || !event.direction || !event.setup_id) return null
    return {
      id: `level-${event.id}`,
      fromTimestamp: swing.time_utc_ms,
      toTimestamp: event.detected_at_utc_ms,
      price: Number(swing.price),
      label,
      labelSide: swingKind === 'LOW' ? 'below' : 'above',
      direction: event.direction,
      faded: ended.has(event.setup_id) && !signalled.has(event.setup_id),
    }
  }

  for (const event of state.events) {
    if (event.type === 'SIGNAL_READY' && event.direction && event.levels.close) {
      signals.push({
        id: `signal-${event.id}`,
        direction: event.direction,
        timestamp: event.detected_at_utc_ms,
        price: Number(event.levels.close),
        text: `${DIRECTION_LABEL[event.direction]}訊號`,
      })
      continue
    }
    if (event.timeframe !== viewing) continue
    if (event.type === 'SWING_CONFIRMED') {
      const swing = event.swings.swing
      const key = swing && pointKey(swing.kind, swing.time_utc_ms)
      if (swing && key && (isNewTrend(event) === showNewTrends || !preferred.has(key))) {
        const strong = isNewTrend(event) && showNewTrends
        const special = strong ? NEW_TREND_LABEL : inducements.get(key)?.label
        const label = special ?? event.details.label
        inducements.delete(key)
        if (special !== undefined || showSwing(label)) {
          swings.push({
            id: `swing-${event.id}`,
            kind: swing.kind,
            timestamp: swing.time_utc_ms,
            price: Number(swing.price),
            ...(typeof label === 'string' ? { label } : {}),
            ...(strong ? { strong } : {}),
          })
        }
      }
      // A strategy whose swings alternate names the swing each one follows: together a leg.
      const previous = event.swings.previous
      if (joinSwings && swing && previous) {
        legs.push({
          id: `leg-${event.id}`,
          fromTimestamp: previous.time_utc_ms,
          fromPrice: Number(previous.price),
          toTimestamp: swing.time_utc_ms,
          toPrice: Number(swing.price),
          pending: false,
        })
      }
    } else if (event.type === 'ANCHOR_SETUP' && event.direction) {
      const line = level(event, event.direction === 'LONG' ? 'L2' : 'H2', SETUP_LABEL[event.direction])
      if (line) levels.push(line)
    } else if (event.type === 'CHOCH_CONFIRMED') {
      const line = level(event, 'choch_level', 'CHoCH')
      if (line) levels.push(line)
    } else if (event.type === 'ORDER_BLOCK' || event.type === 'ORDER_BLOCK_ENDED') {
      // The end names the block in full: what is loaded can reach back to it and not to the beginning.
      const zone = isMarkShown(marks, 'OB') ? orderBlock(event) : null
      if (zone && !(zones.has(zone.id) && zone.toTimestamp === null)) zones.set(zone.id, zone)
    } else if (event.type === 'STRUCTURE_BREAK') {
      // A level of the structure itself: from the swing that made it to the bar that closed through it.
      const broken = event.swings.level
      const failed = event.details.kind === 'INVALID_BOS'
      if (broken && event.direction && isMarkShown(marks, event.details.kind)) {
        levels.push({
          id: `level-${event.id}`,
          fromTimestamp: broken.time_utc_ms,
          toTimestamp: brokeAt(event),
          price: Number(broken.price),
          label: breakLabel(event),
          labelSide: (broken.kind === 'LOW') === failed ? 'above' : 'below',
          direction: event.direction,
          // A break with the trend is context; the change of character is what stands out.
          faded: event.details.kind === 'BOS',
          ...(failed ? { failed } : {}),
        })
      }
    }
  }
  // The leg in progress: from the last confirmed swing to the extreme being followed now.
  const last = swings.at(-1)
  for (const pending of state.pending_swings ?? []) {
    if (!joinSwings || pending.timeframe !== viewing || !last || last.kind === pending.kind) continue
    legs.push({
      id: `leg-pending-${viewing}`,
      fromTimestamp: last.timestamp,
      fromPrice: last.price,
      toTimestamp: pending.time_utc_ms,
      toPrice: Number(pending.price),
      pending: true,
    })
  }
  swings.push(...inducements.values())
  const touches = (from: number, to: number) => to >= range.from && (range.to === null || from <= range.to)
  const at = (mark: { timestamp: number }) => touches(mark.timestamp, mark.timestamp)
  const along = (line: { fromTimestamp: number; toTimestamp: number }) => touches(line.fromTimestamp, line.toTimestamp)
  const across = (zone: ZoneBox) => touches(zone.fromTimestamp, zone.toTimestamp ?? Infinity)
  return {
    swings: swings.filter(at),
    legs: legs.filter(along),
    levels: levels.filter(along),
    zones: [...zones.values()].filter(across),
    signals: signals.filter(at),
  }
}
