/**
 * Delivers bars revealed by a replay step to the charts that are on screen.
 *
 * Each chart registers the timeframe it shows and the replay position its data was loaded
 * at. A step result is applied only when it continues exactly from that position;
 * otherwise the chart reloads, so a chart can never end up with a gap or a stale bar.
 */
import type { AdvanceResult, Bar } from '@/shared/api/client'
import type { ChartId } from './drawings'
import type { Timeframe } from './timeframes'

export interface BarFeed {
  timeframe: Timeframe
  /** Replay position the chart's data is complete up to; null while it is loading. */
  syncedTo: number | null
  /**
   * False while the chart holds a stretch of history that ends before the replay position,
   * after going to an old moment. Newer bars are then loaded as the user scrolls to them.
   */
  atEdge: boolean
  push: (bar: Bar) => void
  /** Load the newest bars again. */
  reload: () => void
  /** Go to the newest bar, loading it when the chart does not have it. */
  follow: () => void
  /** Bring a moment into view, loading the bars around it when the chart does not have them. */
  locate: (utcMs: number) => void
}

export const barFeeds = new Map<ChartId, BarFeed>()

export function applyAdvance(result: AdvanceResult): void {
  for (const feed of barFeeds.values()) {
    if (!feed.atEdge || feed.syncedTo === null || feed.syncedTo >= result.to_cursor_utc_ms) continue
    const delta = result.bars[feed.timeframe]
    if (!delta || feed.syncedTo !== result.from_cursor_utc_ms) {
      feed.syncedTo = null
      feed.reload()
      continue
    }
    for (const bar of delta.closed) feed.push(bar)
    if (delta.partial) feed.push(delta.partial)
    feed.syncedTo = result.to_cursor_utc_ms
  }
}
