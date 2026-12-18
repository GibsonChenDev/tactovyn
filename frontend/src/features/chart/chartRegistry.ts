import type { Chart } from 'klinecharts'
import type { ChartId } from './drawings'

/** Live chart instances, for cross-chart crosshair sync and view commands. */
export const charts = new Map<ChartId, Chart>()

/** Scroll a chart back to its most recent bar. */
export function resetChartView(chartId: ChartId): void {
  charts.get(chartId)?.scrollToRealTime(160)
}

/** Bring a moment of history into view on every chart. */
export function scrollChartsTo(utcMs: number): void {
  for (const chart of charts.values()) chart.scrollToTimestamp(utcMs, 200)
}

// Development builds expose the chart instances so end-to-end tests can compare what is
// drawn with what the API serves. Production builds do not include this.
if (import.meta.env.DEV) {
  ;(window as unknown as { __tactovynCharts?: typeof charts }).__tactovynCharts = charts
}
