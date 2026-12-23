/** One row per structure level the strategy saw broken on one timeframe, in the order they were broken. */
import type { StrategyEvent, StrategyState } from '@/shared/api/client'
import { breakLabel, brokeAt } from './structureLayer'

export interface BreakRow {
  id: string
  /** CHoCH, BOS, … */
  kind: string
  /** When the bar that closed through the level closed. */
  atUtcMs: number
  direction: 'LONG' | 'SHORT'
  /** What the broken swing was. */
  levelLabel: string
  level: string
  /** Open time of the bar that made the broken swing. */
  levelAtUtcMs: number
  close: string
}

export function buildBreakRows(state: StrategyState | undefined, timeframe: string | undefined = state?.anchor_timeframe): BreakRow[] {
  if (!state) return []
  const rows: BreakRow[] = []
  for (const event of state.events) {
    if (event.timeframe !== timeframe) continue
    const row = breakRow(event)
    if (row) rows.push(row)
  }
  // A liquidity sweep is known only after later bars, and takes its place among the others then.
  return rows.sort((a, b) => a.atUtcMs - b.atUtcMs)
}

function breakRow(event: StrategyEvent): BreakRow | null {
  const swing = event.swings.level
  if (event.type !== 'STRUCTURE_BREAK' || !swing || !event.direction) return null
  const label = event.details.label
  return {
    id: event.id,
    kind: breakLabel(event),
    atUtcMs: brokeAt(event),
    direction: event.direction,
    levelLabel: typeof label === 'string' ? label : swing.kind === 'LOW' ? '低點' : '高點',
    level: swing.price,
    levelAtUtcMs: swing.time_utc_ms,
    close: event.levels.close ?? '—',
  }
}
