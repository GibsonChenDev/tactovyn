import type { Chart } from 'klinecharts'
import { barFeeds } from './barFeed'
import type { ChartId } from './drawings'
import { TIMEFRAME_MS, type Timeframe } from './timeframes'

/** Live chart instances, for cross-chart crosshair sync and view commands. */
export const charts = new Map<ChartId, Chart>()

/** Bring a chart back to its most recent bar. */
export function resetChartView(chartId: ChartId): void {
  const feed = barFeeds.get(chartId)
  if (feed && !feed.atEdge) feed.reload()
  else charts.get(chartId)?.scrollToRealTime(160)
}

/** Bars kept to the right of a located moment, so what follows it is visible too. */
const BARS_AFTER = 14

/** Scroll to a moment among the bars a chart has, with some of what came after it. */
export function scrollChartTo(chart: Chart, timeframe: Timeframe, utcMs: number, animationMs: number): void {
  chart.scrollToTimestamp(utcMs + BARS_AFTER * TIMEFRAME_MS[timeframe], animationMs)
}

/** Bring a moment of history into view on every chart, however far back it is. */
export function locateOnCharts(utcMs: number): void {
  for (const feed of barFeeds.values()) feed.locate(utcMs)
}

// Development builds expose the chart instances so end-to-end tests can compare what is
// drawn with what the API serves. Production builds do not include this.
if (import.meta.env.DEV) {
  ;(window as unknown as { __tactovynCharts?: typeof charts }).__tactovynCharts = charts
}
