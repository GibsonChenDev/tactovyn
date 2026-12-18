/** Pure calculations behind the drawing tools, kept apart from canvas code so they are testable. */

export const FIB_RETRACEMENT_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1] as const
export const FIB_EXTENSION_LEVELS = [1, 1.272, 1.618, 2, 2.618] as const

export interface FibLevel {
  level: number
  price: number
}

/**
 * Retracement of the move A → B. Level 0 is at B (the end of the move) and level 1 at A,
 * so 0.618 is a 61.8% pull-back from B towards A.
 */
export function fibRetracement(a: number, b: number, levels: readonly number[]): FibLevel[] {
  return levels.map((level) => ({ level, price: b + (a - b) * level }))
}

/** Extension from C by the move A → B: `C + (B − A) × level` (spec 05 §6). */
export function fibExtension(
  a: number,
  b: number,
  c: number,
  levels: readonly number[],
): FibLevel[] {
  return levels.map((level) => ({ level, price: c + (b - a) * level }))
}

export interface Measurement {
  priceDelta: number
  pips: number
  percent: number
  bars: number
  durationMs: number
}

export function measure(
  from: { price: number; timestamp: number; index: number },
  to: { price: number; timestamp: number; index: number },
  pipSize: number,
): Measurement {
  const priceDelta = to.price - from.price
  return {
    priceDelta,
    pips: priceDelta / pipSize,
    percent: (priceDelta / from.price) * 100,
    bars: to.index - from.index,
    durationMs: to.timestamp - from.timestamp,
  }
}

export function formatDuration(ms: number): string {
  const totalMinutes = Math.round(Math.abs(ms) / 60_000)
  const days = Math.floor(totalMinutes / 1440)
  const hours = Math.floor((totalMinutes % 1440) / 60)
  const minutes = totalMinutes % 60
  const parts: string[] = []
  if (days) parts.push(`${days}d`)
  if (hours) parts.push(`${hours}h`)
  if (minutes || parts.length === 0) parts.push(`${minutes}m`)
  return parts.join(' ')
}

export function formatSigned(value: number, digits: number): string {
  const text = Math.abs(value).toFixed(digits)
  if (Number(text) === 0) return text
  return `${value > 0 ? '+' : '−'}${text}`
}
