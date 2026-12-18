import type { Period } from 'klinecharts'

export const TIMEFRAMES = ['1m', '5m', '15m', '30m', '1H', '4H', '1D', '1W'] as const
export type Timeframe = (typeof TIMEFRAMES)[number]

export const TIMEFRAME_MS: Record<Timeframe, number> = {
  '1m': 60_000,
  '5m': 300_000,
  '15m': 900_000,
  '30m': 1_800_000,
  '1H': 3_600_000,
  '4H': 14_400_000,
  '1D': 86_400_000,
  '1W': 604_800_000,
}

export const TIMEFRAME_PERIOD: Record<Timeframe, Period> = {
  '1m': { type: 'minute', span: 1 },
  '5m': { type: 'minute', span: 5 },
  '15m': { type: 'minute', span: 15 },
  '30m': { type: 'minute', span: 30 },
  '1H': { type: 'hour', span: 1 },
  '4H': { type: 'hour', span: 4 },
  '1D': { type: 'day', span: 1 },
  '1W': { type: 'week', span: 1 },
}

const MONDAY_OFFSET_MS = 4 * 86_400_000 // 1970-01-05 was a Monday

/** Open time of the bar containing `utcMs` (the server's `utc-midnight-monday` calendar). */
export function bucketOpenMs(utcMs: number, timeframe: Timeframe): number {
  const duration = TIMEFRAME_MS[timeframe]
  if (timeframe === '1W') return Math.floor((utcMs - MONDAY_OFFSET_MS) / duration) * duration + MONDAY_OFFSET_MS
  return Math.floor(utcMs / duration) * duration
}
