import type { Chart } from 'klinecharts'
import { barFeeds } from './barFeed'
import type { ChartId } from './drawings'

/** Live chart instances, for cross-chart crosshair sync and view commands. */
export const charts = new Map<ChartId, Chart>()

/** Bring a chart back to its most recent bar. */
export function resetChartView(chartId: ChartId): void {
  barFeeds.get(chartId)?.follow()
}

/** Bars kept to the right of a located moment, so what follows it is visible too. */
export const LOCATED_BARS_AFTER = 14

/** Bring a moment of history into view on every chart, however far back it is. */
export function locateOnCharts(utcMs: number): void {
  for (const feed of barFeeds.values()) feed.locate(utcMs)
}

// Development builds expose the chart instances so end-to-end tests can compare what is
// drawn with what the API serves. Production builds do not include this.
if (import.meta.env.DEV) {
  ;(window as unknown as { __tactovynCharts?: typeof charts }).__tactovynCharts = charts
}
