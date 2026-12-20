import { TIMEFRAMES, type Timeframe } from '@/features/chart/timeframes'

export const SPEEDS = [1, 2, 5, 10] as const
export type Speed = (typeof SPEEDS)[number]

/** Step sizes offered: one minute, one hour, and the session's confirmation and anchor timeframes. */
export function stepUnits(anchor: Timeframe, confirm: Timeframe): Timeframe[] {
  const wanted = new Set<Timeframe>(['1m', '1H', confirm, anchor])
  return TIMEFRAMES.filter((tf) => wanted.has(tf))
}

/** Share of the session's period that has been replayed, 0..1. */
export function progress(cursorUtcMs: number, startUtcMs: number, endExclusiveUtcMs: number): number {
  const span = endExclusiveUtcMs - startUtcMs
  if (span <= 0) return 1
  return Math.min(1, Math.max(0, (cursorUtcMs - startUtcMs) / span))
}

/** "每秒 5 根 1H K 線": what a speed means in market time, so it is never a bare multiplier. */
export function paceText(speed: Speed, unit: Timeframe): string {
  return `每秒 ${speed} 根 ${unit} K 線`
}
