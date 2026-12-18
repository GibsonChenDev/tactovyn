/** What the charts draw for the strategy: confirmed swings, broken levels and signals. */
import type { StrategyEvent, StrategyState } from '@/shared/api/client'
import type { Timeframe } from '@/features/chart/timeframes'

export interface SwingMark {
  id: string
  kind: 'HIGH' | 'LOW'
  timestamp: number
  price: number
}

export interface LevelLine {
  id: string
  /** From the swing that made the level to the bar whose close crossed it. */
  fromTimestamp: number
  toTimestamp: number
  price: number
  label: string
  /** Where the label has free room: under a broken low, over a broken high. */
  labelSide: 'above' | 'below'
  direction: 'LONG' | 'SHORT'
  /** The setup this level belongs to is no longer waiting and gave no signal. */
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
  levels: LevelLine[]
  signals: SignalMark[]
}

export const EMPTY_STRUCTURE: StructureLayer = { swings: [], levels: [], signals: [] }

/** Only the most recent structure is drawn; the Signals table lists everything. */
const MAX_SWINGS = 600
const MAX_SETUPS = 300

export const DIRECTION_LABEL = { LONG: '多', SHORT: '空' } as const

const SETUP_LABEL = { LONG: '跌破前低 · 多方候選', SHORT: '突破前高 · 空方候選' } as const

/**
 * Structure belongs to the timeframe it was found on, so swings and levels are drawn only
 * on a chart showing that timeframe. Signals are moments and are drawn on every timeframe.
 */
export function buildStructureLayer(state: StrategyState | undefined, viewing: Timeframe): StructureLayer {
  if (!state) return EMPTY_STRUCTURE
  const swings: SwingMark[] = []
  const levels: LevelLine[] = []
  const signals: SignalMark[] = []
  const signalled = new Set<string>()
  const ended = new Set<string>()
  for (const event of state.events) {
    if (!event.setup_id) continue
    if (event.type === 'SIGNAL_READY') signalled.add(event.setup_id)
    if (event.type === 'SETUP_EXPIRED' || event.type === 'SETUP_SUPERSEDED') ended.add(event.setup_id)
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
      if (swing) swings.push({ id: `swing-${event.id}`, kind: swing.kind, timestamp: swing.time_utc_ms, price: Number(swing.price) })
    } else if (event.type === 'ANCHOR_SETUP' && event.direction) {
      const line = level(event, event.direction === 'LONG' ? 'L2' : 'H2', SETUP_LABEL[event.direction])
      if (line) levels.push(line)
    } else if (event.type === 'CHOCH_CONFIRMED') {
      const line = level(event, 'choch_level', 'CHoCH')
      if (line) levels.push(line)
    }
  }
  return { swings: swings.slice(-MAX_SWINGS), levels: levels.slice(-MAX_SETUPS), signals: signals.slice(-MAX_SETUPS) }
}
