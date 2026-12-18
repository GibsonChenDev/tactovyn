/** One row per setup the strategy started: what happened to it, for the Signals table. */
import type { StrategyState } from '@/shared/api/client'

export type SetupOutcome = 'WAITING' | 'SIGNAL' | 'EXPIRED' | 'SUPERSEDED'

export interface SetupRow {
  setupId: string
  direction: 'LONG' | 'SHORT'
  /** When the anchor timeframe started the setup. */
  setupAtUtcMs: number
  /** The anchor level whose break started it. */
  setupLevel: string
  outcome: SetupOutcome
  /** When the outcome became known; null while waiting. */
  resolvedAtUtcMs: number | null
  /** Anchor closes left before it expires; only while waiting. */
  anchorBarsLeft: number | null
  /** Signals only: the level the confirmation close crossed, that close, and the swing
   * offered as a structural stop reference. */
  chochLevel: string | null
  signalClose: string | null
  stopReference: string | null
  /** The saved opposite anchor level was also broken while waiting (context only). */
  otherLevelBroken: boolean
}

/** Newest first. */
export function buildSetupRows(state: StrategyState | undefined): SetupRow[] {
  if (!state) return []
  const rows = new Map<string, SetupRow>()
  for (const event of state.events) {
    if (!event.setup_id || !event.direction) continue
    if (event.type === 'ANCHOR_SETUP') {
      rows.set(event.setup_id, {
        setupId: event.setup_id,
        direction: event.direction,
        setupAtUtcMs: event.detected_at_utc_ms,
        setupLevel: event.levels.level ?? '',
        outcome: 'WAITING',
        resolvedAtUtcMs: null,
        anchorBarsLeft: null,
        chochLevel: null,
        signalClose: null,
        stopReference: null,
        otherLevelBroken: false,
      })
      continue
    }
    const row = rows.get(event.setup_id)
    if (!row) continue
    if (event.type === 'ANCHOR_OTHER_LEVEL_BREAK') row.otherLevelBroken = true
    else if (event.type === 'SIGNAL_READY') {
      row.outcome = 'SIGNAL'
      row.resolvedAtUtcMs = event.detected_at_utc_ms
      row.chochLevel = event.levels.level ?? null
      row.signalClose = event.levels.close ?? null
      row.stopReference = event.levels.sl_reference ?? null
    } else if (event.type === 'SETUP_EXPIRED' || event.type === 'SETUP_SUPERSEDED') {
      row.outcome = event.type === 'SETUP_EXPIRED' ? 'EXPIRED' : 'SUPERSEDED'
      row.resolvedAtUtcMs = event.detected_at_utc_ms
    }
  }
  for (const waiting of state.waiting_setups) {
    const row = rows.get(waiting.setup_id)
    if (row) row.anchorBarsLeft = waiting.anchor_bars_left
  }
  return [...rows.values()].reverse()
}

export function countSignals(state: StrategyState | undefined): number {
  return state ? state.events.filter((event) => event.type === 'SIGNAL_READY').length : 0
}
