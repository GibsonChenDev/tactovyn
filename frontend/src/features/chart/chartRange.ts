/**
 * The stretch of time a chart needs structure for: what is on screen and one screen to each
 * side. It moves only when the view leaves it, so scrolling does not redraw at every bar,
 * and it stays in proportion to the screen however much history has been loaded.
 */
import type { ChartId } from './drawings'
import { TIMEFRAME_MS, type Timeframe } from './timeframes'

export interface ChartRange {
  timeframe: Timeframe
  /** Open times, UTC ms. */
  from: number
  /** Null: up to the replay position, wherever it goes. */
  to: number | null
}

export type ChartRanges = Record<ChartId, ChartRange | null>

/** A view of fewer bars than this is treated as this many. */
const SCREEN_AT_LEAST = 100
/** Beyond this many screens the stretch is cut back to what the view needs. */
const SCREENS_AT_MOST = 8

/** Index of the first bar opening at `utcMs` or later. */
function indexAt(bars: readonly { timestamp: number }[], utcMs: number): number {
  let [low, high] = [0, bars.length]
  while (low < high) {
    const middle = (low + high) >> 1
    if (bars[middle]!.timestamp < utcMs) low = middle + 1
    else high = middle
  }
  return low
}

/**
 * @param bars the bars the chart has, oldest first
 * @param visible indices of the bars on screen, `to` exclusive
 * @param atEdge the last bar is the one at the replay position
 * @param current the stretch in use, returned as it is while it still fits
 */
export function chartRange(
  bars: readonly { timestamp: number }[],
  visible: { from: number; to: number },
  atEdge: boolean,
  timeframe: Timeframe,
  current: ChartRange | null,
): ChartRange | null {
  const first = Math.max(0, Math.min(visible.from, bars.length - 1))
  const last = Math.max(first, Math.min(visible.to, bars.length) - 1)
  if (!bars[first] || !bars[last]) return null
  const barMs = TIMEFRAME_MS[timeframe]
  const screen = Math.max(SCREEN_AT_LEAST, last - first + 1)

  if (current?.timeframe === timeframe && (current.to !== null || atEdge)) {
    const reaches = current.from <= bars[first].timestamp && (current.to === null || current.to >= bars[last].timestamp)
    const end = current.to === null ? bars.length : indexAt(bars, current.to)
    if (reaches && end - indexAt(bars, current.from) <= SCREENS_AT_MOST * screen) return current
  }

  /** The bar at an index, or where it would be when the chart does not have it (yet). */
  const timeAt = (index: number) => {
    if (index < 0) return bars[0]!.timestamp + index * barMs
    return bars[index]?.timestamp ?? bars.at(-1)!.timestamp + (index - bars.length + 1) * barMs
  }
  return {
    timeframe,
    from: timeAt(first - screen),
    to: atEdge && last + screen >= bars.length - 1 ? null : timeAt(last + screen),
  }
}
