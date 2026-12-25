/**
 * The moment a chart is looking at, so that the same moment can be shown with the bars of
 * another timeframe.
 */
import { TIMEFRAME_MS, type Timeframe } from './timeframes'

export interface View {
  utcMs: number
  /** Bars to the right of the moment. Null: as many as put it in the middle of the screen. */
  barsAfter: number | null
}

/** A view the chart was brought to, and the bars that were then to the right of its moment. */
export interface HeldView extends View {
  shownAfter: number
}

interface Visible {
  /** Bar indices at the edges of the screen, also where there are no bars; `realTo` exclusive. */
  realFrom: number
  realTo: number
  /** The same, among the bars there are. */
  to: number
}

type Bars = readonly { timestamp: number }[]

/** Index of the bar with a moment in it: the last one opening at or before it. */
export function barAt(bars: Bars, utcMs: number): number {
  let [low, high] = [0, bars.length]
  while (low < high) {
    const middle = (low + high) >> 1
    if (bars[middle]!.timestamp <= utcMs) low = middle + 1
    else high = middle
  }
  return Math.max(0, low - 1)
}

/** The chart rounds the bar at its right edge to one of two; this is between them. */
const rightEdge = (visible: Visible) => visible.realTo - 1.5

/**
 * What to keep in view when the timeframe changes: the middle of the screen. Null when the
 * newest bar is on screen, which then stays there.
 *
 * As long as the user has not moved the chart away from `held`, that view is kept as it is.
 * So going to a large timeframe and back returns to the same moment, though the newest bar
 * was on screen in between, and a moment picked from a list is not lost.
 */
export function viewOnScreen(bars: Bars, visible: Visible, atEdge: boolean, timeframe: Timeframe, held: HeldView | null): View | null {
  if (!bars.length) return null
  if (held && Math.abs(rightEdge(visible) - barAt(bars, held.utcMs) - held.shownAfter) <= 1) {
    return { utcMs: held.utcMs, barsAfter: held.barsAfter }
  }
  if (atEdge && visible.to >= bars.length) return null
  const middle = Math.floor((visible.realFrom + rightEdge(visible)) / 2)
  const bar = bars[Math.max(0, Math.min(middle, bars.length - 1))]!
  return { utcMs: bar.timestamp + TIMEFRAME_MS[timeframe] / 2, barsAfter: null }
}
