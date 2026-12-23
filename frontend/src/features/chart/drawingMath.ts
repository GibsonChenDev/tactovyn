/** Pure calculations behind the drawing tools, kept apart from canvas code so they are testable. */

export const FIB_RETRACEMENT_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1] as const
/**
 * Ratios offered in the retracement settings. Above 1 lies beyond the swing's start (A);
 * below 0 beyond its end (B), where they serve as targets.
 */
export const FIB_RETRACEMENT_CHOICES = [
  -0.618, -0.272, 0, 0.236, 0.382, 0.5, 0.618, 0.65, 0.705, 0.786, 0.886, 1, 1.272, 1.414, 1.618, 2, 2.618,
] as const
/** Drawn a little stronger than the rest. */
export const FIB_MAJOR_LEVELS: ReadonlySet<number> = new Set([0, 0.5, 0.618, 1])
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

/** Offered ratios only, each once, in ascending order. An empty choice keeps the defaults. */
export function normalizeFibLevels(levels: readonly unknown[]): number[] {
  const allowed = new Set<number>(FIB_RETRACEMENT_CHOICES)
  const picked = [...new Set(levels)].filter((v): v is number => typeof v === 'number' && allowed.has(v))
  return picked.length ? picked.sort((x, y) => x - y) : [...FIB_RETRACEMENT_LEVELS]
}

/**
 * Horizontal extent of the level lines: between the two anchor points, or from the left one to
 * the chart's right edge when extended. Never shorter than `minWidth`, so a near-vertical swing
 * still shows its levels.
 */
export function fibSpan(
  xa: number,
  xb: number,
  chartWidth: number,
  extendRight: boolean,
  minWidth = 0,
): { from: number; to: number } {
  const from = Math.min(xa, xb)
  const to = extendRight ? Math.max(chartWidth, from + minWidth) : Math.max(Math.max(xa, xb), from + minWidth)
  return { from, to }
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

export type PositionSide = 'long' | 'short'

/**
 * A Long/Short Position drawing keeps four points: entry, stop and target on the left edge, and
 * the right edge on the entry line. Dragging one handle must keep that shape.
 */
export const POSITION_ENTRY = 0
export const POSITION_STOP = 1
export const POSITION_TARGET = 2
export const POSITION_END = 3

interface MovablePoint {
  timestamp?: number
  dataIndex?: number
  value?: number
}

/** After handle `index` moved: the left-edge handles share a time, the right edge sits on the entry. */
export function constrainPositionPoints(points: MovablePoint[], index: number): void {
  const entry = points[POSITION_ENTRY]
  const end = points[POSITION_END]
  if (!entry || !end) return
  // Stop and target move only up and down; moving the entry carries them to its time.
  const sideways = index === POSITION_STOP || index === POSITION_TARGET ? [index] : [POSITION_STOP, POSITION_TARGET]
  for (const i of sideways) {
    const p = points[i]
    if (p) {
      p.timestamp = entry.timestamp
      p.dataIndex = entry.dataIndex
    }
  }
  // The right edge moves only sideways and stays on the entry line.
  end.value = entry.value
}

/** The default stop and target for a new position: a risk, and twice that as reward. */
export function defaultPosition(
  side: PositionSide,
  entry: number,
  risk: number,
): { stop: number; target: number } {
  const sign = side === 'long' ? 1 : -1
  return { stop: entry - sign * risk, target: entry + sign * risk * 2 }
}

export interface PositionStats {
  /** Distance to the stop and to the target, as positive prices. */
  risk: number
  reward: number
  riskPips: number
  rewardPips: number
  riskPercent: number
  rewardPercent: number
  /** Reward over risk; null when the stop sits on the entry. */
  ratio: number | null
}

export function positionStats(entry: number, stop: number, target: number, pipSize: number): PositionStats {
  const risk = Math.abs(entry - stop)
  const reward = Math.abs(target - entry)
  return {
    risk,
    reward,
    riskPips: risk / pipSize,
    rewardPips: reward / pipSize,
    riskPercent: entry ? (risk / entry) * 100 : 0,
    rewardPercent: entry ? (reward / entry) * 100 : 0,
    ratio: risk > 0 ? reward / risk : null,
  }
}

interface PixelPoint {
  x: number
  y: number
}

/** Distance from `p` to the segment `a`–`b`. */
function distanceToSegment(p: PixelPoint, a: PixelPoint, b: PixelPoint): number {
  const dx = b.x - a.x
  const dy = b.y - a.y
  const lengthSquared = dx * dx + dy * dy
  const t = lengthSquared === 0 ? 0 : Math.min(1, Math.max(0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / lengthSquared))
  return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy)
}

/** Whether `p` lies within `tolerance` of a line through `points`. */
export function nearPolyline(p: PixelPoint, points: readonly PixelPoint[], tolerance: number): boolean {
  return points.some((b, i) => i > 0 && distanceToSegment(p, points[i - 1]!, b) <= tolerance)
}

/**
 * For each point of a freehand stroke, how many neighbours on either side lie within `radius` of
 * it. Averaging a point with that many evens out the whole-pixel steps of a slow mouse. A fast
 * stroke has no neighbours that near, so its corners stay where they were drawn.
 */
export function strokeNeighbours(points: readonly PixelPoint[], radius: number): number[] {
  return points.map((p, i) => {
    let reach = 0
    const near = (q: PixelPoint | undefined) => q !== undefined && Math.hypot(q.x - p.x, q.y - p.y) <= radius
    while (near(points[i - reach - 1]) && near(points[i + reach + 1])) reach++
    return reach
  })
}

/**
 * Which points of a freehand stroke to keep so that no dropped point is more than `tolerance` away
 * from the line through the kept ones (Ramer–Douglas–Peucker). A mouse reports hundreds of points
 * for one stroke; a few dozen draw the same line. When more than `limit` would remain, the
 * tolerance grows until they fit.
 */
export function simplifyStroke(points: readonly PixelPoint[], tolerance: number, limit: number): number[] {
  if (points.length <= 2) return points.map((_, i) => i)
  const last = points.length - 1
  const kept = new Set([0, last])
  const spans: [number, number][] = [[0, last]]
  while (spans.length) {
    const [from, to] = spans.pop()!
    let farthest = -1
    let distance = tolerance
    for (let i = from + 1; i < to; i++) {
      const d = distanceToSegment(points[i]!, points[from]!, points[to]!)
      if (d > distance) {
        farthest = i
        distance = d
      }
    }
    if (farthest < 0) continue
    kept.add(farthest)
    spans.push([from, farthest], [farthest, to])
  }
  if (kept.size > limit) return simplifyStroke(points, tolerance * 2, limit)
  return [...kept].sort((a, b) => a - b)
}
